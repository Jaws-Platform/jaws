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

# The gate. The policy names the administrator role by its exact ARN, which
# the role lookup in module.access finds, and without it only root could reach
# this state, so the policy is never written without it. The lookup waits for
# the grants: it is unknown at plan while any grant changes, and null if IAM
# does not list the role yet.
#
# The bucket's admin inputs read the ARN through this resource's `input`, not
# from module.access, so they depend on the gate: a null ARN fails the
# precondition and Terraform evaluates nothing downstream, neither the
# module's validations (a null in admin_principal_arns) nor its policy (a
# null map key). A known null fails the plan; an ARN unknown at plan is
# checked again during apply, before the policy is written.
resource "terraform_data" "admin_role" {
  input = module.access.role_arns["administrator"]

  lifecycle {
    precondition {
      condition     = module.access.role_arns["administrator"] != null
      error_message = "the administrator role is not listed by IAM yet: run `jaws identity apply` again in a minute"
    }
  }
}

module "state_bucket" {
  source  = "Jaws-Platform/jaws-foundation/aws//modules/tfstate-bucket"
  version = "0.3.0"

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
