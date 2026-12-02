# IAM Identity Center access from the configuration: every user of
# aws.access.users, the administrator and read_only permission sets, and one
# account assignment per user, set and granted account.
#
# Planned and applied only by `jaws identity plan|apply`, from the owner's
# shell, with the management account's admin credentials. Never by CI: no CI
# role reaches Identity Center, AWS Organizations or this stack's state.

# The organization instance, enabled once in the console (docs/identity.md).
data "aws_ssoadmin_instances" "this" {
  lifecycle {
    postcondition {
      condition     = length(self.arns) == 1
      error_message = "IAM Identity Center must have exactly one instance in ${var.region}, the organization's, and has ${length(self.arns)}. Enable the organization instance in the management account's console first (docs/identity.md); never `aws sso-admin create-instance`."
    }
  }
}

data "aws_caller_identity" "this" {}

# Only the organization's management account can grant access to the other
# accounts, so the stack runs there and nowhere else.
data "aws_organizations_organization" "this" {
  lifecycle {
    postcondition {
      condition     = self.master_account_id == var.management_account_id
      error_message = "The organization's management account is ${self.master_account_id}, not the registry's management account ${var.management_account_id} (aws.accounts): Identity Center grants account access only from the organization's management account."
    }

    postcondition {
      condition     = data.aws_caller_identity.this.account_id == self.master_account_id
      error_message = "These credentials are account ${data.aws_caller_identity.this.account_id}'s, not the organization's management account's (${self.master_account_id}): run `jaws identity` with the management account's admin profile."
    }
  }
}

locals {
  instance_arn      = one(data.aws_ssoadmin_instances.this.arns)
  identity_store_id = one(data.aws_ssoadmin_instances.this.identity_store_ids)
}

module "access" {
  source  = "Jaws-Platform/jaws-foundation/aws//modules/identity-center-access"
  version = "0.6.0"

  instance_arn      = local.instance_arn
  identity_store_id = local.identity_store_id

  users           = var.users
  permission_sets = var.permission_sets
  assignments     = var.assignments
}
