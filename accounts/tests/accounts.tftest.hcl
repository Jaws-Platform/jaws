# Plans the accounts stack against a mocked AWS provider: no credentials, no
# AWS calls. Run from accounts/:
#   terraform init -backend=false && terraform test
#
# The variables are the shape `jaws accounts` renders into
# terraform.tfvars.json from the neutral fixture (tests/fixtures/platform):
# billing and security on every account from the platform's default, and
# production's own operations contact. The accounts are management
# 111111111111, production 222222222222 and development 333333333333.

# Every run is a plan in a state of its own, so they run side by side
# (tests/test_parallel_terraform_tests.py).
test {
  parallel = true
}

mock_provider "aws" {
  override_data {
    target = data.aws_caller_identity.this
    values = { account_id = "111111111111" }
  }

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "111111111111"
      aws_service_access_principals = ["account.amazonaws.com", "sso.amazonaws.com"]
    }
  }
}

variables {
  region                = "us-east-1"
  management_account_id = "111111111111"

  contacts = {
    "management/billing"  = { account_id = "111111111111", type = "BILLING", name = "Finance Team", title = "Billing", email = "billing@example.com", phone = "+1-555-0100" }
    "management/security" = { account_id = "111111111111", type = "SECURITY", name = "Security Team", title = "Security", email = "security@example.com", phone = "+1-555-0101" }
    "production/billing"  = { account_id = "222222222222", type = "BILLING", name = "Finance Team", title = "Billing", email = "billing@example.com", phone = "+1-555-0100" }
    "production/security" = { account_id = "222222222222", type = "SECURITY", name = "Security Team", title = "Security", email = "security@example.com", phone = "+1-555-0101" }
    "production/operations" = {
      account_id = "222222222222", type = "OPERATIONS", name = "On-call", title = "Operations", email = "ops@example.com", phone = "+1-555-0102"
    }
    "development/billing"  = { account_id = "333333333333", type = "BILLING", name = "Finance Team", title = "Billing", email = "billing@example.com", phone = "+1-555-0100" }
    "development/security" = { account_id = "333333333333", type = "SECURITY", name = "Security Team", title = "Security", email = "security@example.com", phone = "+1-555-0101" }
  }
}

run "no_contacts_no_resources" {
  command   = plan
  state_key = "no_contacts_no_resources"

  variables {
    contacts = {}
  }

  assert {
    condition     = length(aws_account_alternate_contact.this) == 0
    error_message = "with no contacts configured the stack must manage none"
  }

  assert {
    condition     = output.managed == {}
    error_message = "with no contacts configured nothing is managed"
  }
}

run "one_resource_per_account_and_type" {
  command   = plan
  state_key = "one_resource_per_account_and_type"

  assert {
    condition     = toset(keys(aws_account_alternate_contact.this)) == toset(keys(var.contacts))
    error_message = "every configured contact must be one resource, and nothing else"
  }

  assert {
    condition     = aws_account_alternate_contact.this["production/operations"].alternate_contact_type == "OPERATIONS" && aws_account_alternate_contact.this["production/operations"].email_address == "ops@example.com" && aws_account_alternate_contact.this["production/operations"].phone_number == "+1-555-0102"
    error_message = "a contact must carry its type and its four fields"
  }
}

run "member_accounts_are_named_and_the_management_account_is_not" {
  command   = plan
  state_key = "member_accounts_are_named_and_the_management_account_is_not"

  assert {
    condition     = aws_account_alternate_contact.this["production/security"].account_id == "222222222222" && aws_account_alternate_contact.this["development/billing"].account_id == "333333333333"
    error_message = "a member account's contact must name its account"
  }

  assert {
    condition     = aws_account_alternate_contact.this["management/security"].account_id == null
    error_message = "the management account's own contact is written without account_id"
  }
}

run "refuses_another_management_account" {
  command   = plan
  state_key = "refuses_another_management_account"

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "999999999999"
      aws_service_access_principals = ["account.amazonaws.com"]
    }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "refuses_credentials_of_another_account" {
  command   = plan
  state_key = "refuses_credentials_of_another_account"

  override_data {
    target = data.aws_caller_identity.this
    values = { account_id = "222222222222" }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "member_accounts_need_trusted_access" {
  command   = plan
  state_key = "member_accounts_need_trusted_access"

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "111111111111"
      aws_service_access_principals = ["sso.amazonaws.com"]
    }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "the_management_account_alone_needs_no_trusted_access" {
  command   = plan
  state_key = "the_management_account_alone_needs_no_trusted_access"

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "111111111111"
      aws_service_access_principals = []
    }
  }

  variables {
    contacts = {
      "management/security" = { account_id = "111111111111", type = "SECURITY", name = "Security Team", title = "Security", email = "security@example.com", phone = "+1-555-0101" }
    }
  }

  assert {
    condition     = length(aws_account_alternate_contact.this) == 1
    error_message = "the management account's own contacts need no trusted access"
  }
}

run "refuses_an_unknown_type" {
  command   = plan
  state_key = "refuses_an_unknown_type"

  variables {
    contacts = {
      "production/securty" = { account_id = "222222222222", type = "SECURTY", name = "Security Team", title = "Security", email = "security@example.com", phone = "+1-555-0101" }
    }
  }

  expect_failures = [var.contacts]
}
