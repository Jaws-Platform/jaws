# The registry's alternate contacts (aws.contacts and each account's
# contacts): one aws_account_alternate_contact per account and managed type.
#
# A plain resource, not a module of a Jaws family: no family has one, and the
# owner allowed it here as release-infra/'s repository is (AGENTS.md).
#
# Planned and applied only by `jaws accounts plan|apply`, from the owner's
# shell, with the management account's admin credentials. Never by CI: no CI
# role reaches AWS Organizations, the Account Management API or this stack's
# state.

data "aws_caller_identity" "this" {}

# Only the organization's management account can set another account's
# alternate contacts, so the stack runs there and nowhere else. Setting a
# member account's contacts also needs trusted access for AWS Account
# Management, enabled once by the owner (docs/accounts.md).
data "aws_organizations_organization" "this" {
  lifecycle {
    postcondition {
      condition     = self.master_account_id == var.management_account_id
      error_message = "The organization's management account is ${self.master_account_id}, not the registry's management account ${var.management_account_id} (aws.accounts): only the organization's management account can set the other accounts' alternate contacts."
    }

    postcondition {
      condition     = data.aws_caller_identity.this.account_id == self.master_account_id
      error_message = "These credentials are account ${data.aws_caller_identity.this.account_id}'s, not the organization's management account's (${self.master_account_id}): run `jaws accounts` with the management account's admin profile."
    }

    postcondition {
      condition     = length(local.member_contacts) == 0 || (self.feature_set == "ALL" && contains(self.aws_service_access_principals, "account.amazonaws.com"))
      error_message = "Setting a member account's alternate contacts needs all features and trusted access for AWS Account Management (account.amazonaws.com) in the organization: enable it once from the management account (docs/accounts.md)."
    }
  }
}

locals {
  # The contacts of the accounts other than the management account, which are
  # set through the organization's trusted access.
  member_contacts = [for key, c in var.contacts : key if c.account_id != var.management_account_id]
}

resource "aws_account_alternate_contact" "this" {
  for_each = var.contacts

  # AWS refuses the management account's own ID here: its contacts are set
  # without one, as the caller's own. The organization's management account is
  # the registry's (checked above), and reading it here makes every contact
  # wait for those checks.
  account_id             = each.value.account_id == data.aws_organizations_organization.this.master_account_id ? null : each.value.account_id
  alternate_contact_type = upper(each.value.type)

  name          = each.value.name
  title         = each.value.title
  email_address = each.value.email
  phone_number  = each.value.phone
}
