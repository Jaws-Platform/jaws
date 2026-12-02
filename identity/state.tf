# This stack's own state bucket, in the management account beside the
# organization and Identity Center it manages. Its state names every user,
# their emails and every account they can reach, so the bucket is owners only:
# TLS only, every statement a deny, and every S3 action denied to every
# principal but root and the administrator role, of whose sessions only the
# owners' pass (the person check). The read-only role, any other admin and
# every other principal in the account are denied.
#
# The bucket was created before the first `terraform init` that uses it (a
# backend cannot create its own bucket), so imports.tf always adopts it.

# The administrator role the policy names, by its exact ARN. Once the
# administrator permission set exists (var.adopt lists it) and a grant in this
# account has provisioned its role, this lookup reads the role at plan: it has
# no depends_on, so a grant change does not defer it, and the plan shows the
# exact policy. Only an adopted set's role is looked up here, never a role
# left over from a set that is gone. The lookup in module.access waits for the
# grants instead, so it is unknown at plan while any grant changes; it is used
# only when this one finds nothing, on a new platform whose role Identity
# Center provisions during the apply.
data "aws_iam_roles" "administrator" {
  count = contains(keys(var.adopt.permission_sets), "administrator") ? 1 : 0

  path_prefix = module.access.role_path_prefix
  name_regex  = module.access.role_name_patterns["administrator"]
}

locals {
  # Null when the set is new, its role is not provisioned here, or more than
  # one role matches; then module.access's role, null until IAM lists it.
  listed_admin_role = try(one(data.aws_iam_roles.administrator[0].arns), null)
  admin_role_arn    = local.listed_admin_role != null ? local.listed_admin_role : module.access.role_arns["administrator"]
}

# The gate. Without the administrator role only root could reach this state,
# so the policy is never written without it.
#
# The bucket's admin inputs read the ARN through this resource's `input`, not
# from the local, so they depend on the gate: a null ARN fails the
# precondition and Terraform evaluates nothing downstream, neither the
# module's validations (a null in admin_principal_arns) nor its policy (a
# null map key). A known null fails the plan; an ARN unknown at plan is
# checked again during apply, before the policy is written. The second check
# runs once the grants are applied (during apply when any grant changes, as
# a no-op resource's conditions are checked again too): the role IAM lists
# then must be the one the plan read, so a role replaced during the apply is
# never written into the policy.
resource "terraform_data" "admin_role" {
  input = local.admin_role_arn

  lifecycle {
    precondition {
      condition     = local.admin_role_arn != null
      error_message = "the administrator role is not listed by IAM yet: run `jaws identity apply` again in a minute"
    }

    precondition {
      condition     = module.access.role_arns["administrator"] == null || module.access.role_arns["administrator"] == local.admin_role_arn
      error_message = "after the grants IAM lists another administrator role than the one the plan read, so the state bucket's policy was not written: run `jaws identity apply` again"
    }
  }
}

module "state_bucket" {
  source  = "Jaws-Platform/jaws-foundation/aws//modules/tfstate-bucket"
  version = "0.6.0"

  name        = var.state_bucket
  owners_only = true

  # Root is the emergency path when Identity Center is down (docs/identity.md).
  # The account is the organization's management account as main.tf checked
  # it, so the policy also waits for that check.
  admin_principal_arns = [
    terraform_data.admin_role.input,
    "arn:aws:iam::${data.aws_organizations_organization.this.master_account_id}:root",
  ]

  admin_sessions = {
    (terraform_data.admin_role.input) = var.owners
  }
}
