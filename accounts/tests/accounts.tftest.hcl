# Plans the accounts stack against a mocked AWS provider: no credentials, no
# AWS calls. Run from accounts/: terraform init -backend=false && terraform test.
# Never planned against real state by an agent or by CI (AGENTS.md).
#
# The variables are the shape `jaws accounts` renders into
# terraform.tfvars.json, for the neutral accounts: management 111111111111 and
# production 222222222222, with placeholder contacts on the reserved
# example.com domain. The provider checks the email's shape at plan.

test {
  parallel = true
}

variables {
  region                = "us-east-1"
  management_account_id = "111111111111"

  contacts = {
    "111111111111/billing" = {
      account_id = "111111111111"
      type       = "billing"
      name       = "Finance Team"
      title      = "Billing"
      email      = "billing@example.com"
      phone      = "+1-555-0100"
    }
    "222222222222/security" = {
      account_id = "222222222222"
      type       = "security"
      name       = "Security Team"
      title      = "Security"
      email      = "security@example.com"
      phone      = "+1-555-0101"
    }
  }
}

mock_provider "aws" {
  override_during = plan

  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "111111111111"
    }
  }

  mock_data "aws_organizations_organization" {
    defaults = {
      master_account_id             = "111111111111"
      feature_set                   = "ALL"
      aws_service_access_principals = ["account.amazonaws.com", "sso.amazonaws.com"]
    }
  }
}

run "a_member_account_is_set_by_its_id_and_the_management_account_without_one" {
  state_key = "a_member_account_is_set_by_its_id_and_the_management_account_without_one"
  command   = plan

  assert {
    condition     = aws_account_alternate_contact.this["222222222222/security"].account_id == "222222222222"
    error_message = "a member account's contact must name its account"
  }

  assert {
    condition     = aws_account_alternate_contact.this["111111111111/billing"].account_id == null
    error_message = "the management account's own contact must be set without an account ID, which AWS refuses"
  }

  assert {
    condition     = aws_account_alternate_contact.this["111111111111/billing"].alternate_contact_type == "BILLING" && aws_account_alternate_contact.this["222222222222/security"].alternate_contact_type == "SECURITY"
    error_message = "the type must be AWS's, in capitals"
  }

  assert {
    condition = (
      aws_account_alternate_contact.this["222222222222/security"].name == "Security Team"
      && aws_account_alternate_contact.this["222222222222/security"].title == "Security"
      && aws_account_alternate_contact.this["222222222222/security"].email_address == "security@example.com"
      && aws_account_alternate_contact.this["222222222222/security"].phone_number == "+1-555-0101"
    )
    error_message = "the four fields must be passed through as rendered"
  }

  assert {
    condition     = jsonencode(output.managed) == jsonencode(["111111111111/billing", "222222222222/security"])
    error_message = "managed must list the keys, and nothing of the values"
  }
}

run "no_contacts_manage_nothing" {
  state_key = "no_contacts_manage_nothing"
  command   = plan

  variables {
    contacts = {}
  }

  assert {
    condition     = length(aws_account_alternate_contact.this) == 0
    error_message = "with no contacts nothing is managed"
  }
}

run "it_refuses_another_account_than_the_organization_s_management_account" {
  state_key = "it_refuses_another_account_than_the_organization_s_management_account"
  command   = plan

  override_data {
    target = data.aws_caller_identity.this
    values = {
      account_id = "222222222222"
    }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "it_refuses_a_registry_whose_management_account_is_not_the_organization_s" {
  state_key = "it_refuses_a_registry_whose_management_account_is_not_the_organization_s"
  command   = plan

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "999999999999"
      feature_set                   = "ALL"
      aws_service_access_principals = ["account.amazonaws.com"]
    }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "a_member_account_needs_trusted_access_for_account_management" {
  state_key = "a_member_account_needs_trusted_access_for_account_management"
  command   = plan

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "111111111111"
      feature_set                   = "ALL"
      aws_service_access_principals = ["sso.amazonaws.com"]
    }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "the_management_account_alone_needs_no_trusted_access" {
  state_key = "the_management_account_alone_needs_no_trusted_access"
  command   = plan

  variables {
    contacts = {
      "111111111111/operations" = {
        account_id = "111111111111"
        type       = "operations"
        name       = "On-call"
        title      = "Operations"
        email      = "operations@example.com"
        phone      = "+1-555-0102"
      }
    }
  }

  override_data {
    target = data.aws_organizations_organization.this
    values = {
      master_account_id             = "111111111111"
      feature_set                   = "CONSOLIDATED_BILLING"
      aws_service_access_principals = []
    }
  }

  assert {
    condition     = aws_account_alternate_contact.this["111111111111/operations"].account_id == null
    error_message = "the management account's own contact needs no trusted access"
  }
}

run "it_refuses_an_unknown_type" {
  state_key = "it_refuses_an_unknown_type"
  command   = plan

  variables {
    contacts = {
      "222222222222/legal" = {
        account_id = "222222222222"
        type       = "legal"
        name       = "Legal"
        title      = "Legal"
        email      = "legal@example.com"
        phone      = "+1-555-0103"
      }
    }
  }

  expect_failures = [var.contacts]
}

run "it_refuses_a_key_that_is_not_the_account_and_type" {
  state_key = "it_refuses_a_key_that_is_not_the_account_and_type"
  command   = plan

  variables {
    contacts = {
      "production/security" = {
        account_id = "222222222222"
        type       = "security"
        name       = "Security Team"
        title      = "Security"
        email      = "security@example.com"
        phone      = "+1-555-0101"
      }
    }
  }

  expect_failures = [var.contacts]
}
