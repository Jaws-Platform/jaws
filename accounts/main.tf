# The contacts of the registry's accounts: the alternate contacts (billing,
# security, operations) from aws.contacts and each account's contacts, and the
# primary contact from aws.primary_contact and each account's primary_contact.
# Opt-in: with neither configured there is nothing here, and `jaws accounts`
# refuses to run.
#
# Planned and applied only by `jaws accounts plan|apply`, from the owner's
# shell, with the management account's admin credentials. Never by CI: no CI
# role reaches AWS Organizations, the management account or this state.
#
# A plain resource, since no Jaws module family has one (AGENTS.md).

data "aws_caller_identity" "this" {}

# Only the organization's management account can write a member account's
# contacts, and only once trusted access for AWS Account Management
# is on (docs/accounts.md), so the stack runs there and nowhere else.
data "aws_organizations_organization" "this" {
  lifecycle {
    postcondition {
      condition     = self.master_account_id == var.management_account_id
      error_message = "The organization's management account is ${self.master_account_id}, not the registry's management account ${var.management_account_id} (aws.accounts): only the organization's management account writes the member accounts' contacts."
    }

    postcondition {
      condition     = data.aws_caller_identity.this.account_id == self.master_account_id
      error_message = "These credentials are account ${data.aws_caller_identity.this.account_id}'s, not the organization's management account's (${self.master_account_id}): run `jaws accounts` with the management account's admin profile."
    }

    postcondition {
      condition     = !local.reaches_members || contains(self.aws_service_access_principals, "account.amazonaws.com")
      error_message = "Trusted access for AWS Account Management is off, so the management account cannot write a member account's contacts. Turn it on once (docs/accounts.md): aws organizations enable-aws-service-access --service-principal account.amazonaws.com"
    }
  }
}

locals {
  # Whether any contact is a member account's, which needs trusted access.
  reaches_members = anytrue([
    for c in concat(values(var.contacts), values(var.primary_contacts)) : c.account_id != var.management_account_id
  ])
}

resource "aws_account_alternate_contact" "this" {
  for_each = var.contacts

  # The management account's own contacts are written without account_id; a
  # member account's name it. The organization's check above gates both.
  account_id             = each.value.account_id == data.aws_organizations_organization.this.master_account_id ? null : each.value.account_id
  alternate_contact_type = each.value.type
  name                   = each.value.name
  title                  = each.value.title
  email_address          = each.value.email
  phone_number           = each.value.phone
}

# The primary contact is one whole record that AWS cannot clear: every field is
# written each time, so an optional field left out of the configuration is
# cleared in AWS. Destroying the resource only drops it from the state, and
# `jaws accounts` never plans that for a contact removed from the configuration.
resource "aws_account_primary_contact" "this" {
  for_each = var.primary_contacts

  account_id         = each.value.account_id == data.aws_organizations_organization.this.master_account_id ? null : each.value.account_id
  full_name          = each.value.full_name
  company_name       = each.value.company_name
  website_url        = each.value.website_url
  address_line_1     = each.value.address_line_1
  address_line_2     = each.value.address_line_2
  address_line_3     = each.value.address_line_3
  city               = each.value.city
  district_or_county = each.value.district_or_county
  state_or_region    = each.value.state_or_region
  postal_code        = each.value.postal_code
  country_code       = each.value.country_code
  phone_number       = each.value.phone
}
