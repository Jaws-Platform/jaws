# Plans and applies the identity stack against a mocked AWS provider: no
# credentials, no AWS calls. Run from identity/:
#   terraform init -backend=false && terraform test
#
# The variables are the shape `jaws identity` renders into terraform.tfvars.json:
# two users, both permission sets, and the owner's six grants across the three
# neutral accounts (management 111111111111, production 222222222222,
# development 333333333333) plus one read_only grant for the second user.
#
# A run block cannot address resources inside a child module, so these assert
# the stack's own values (local.*), the modules' outputs (the state bucket's
# policy among them) and the stack's outputs.
#
# The runs share one state, in order. A mock provider imports an overridden
# resource from its configuration, and with nothing adopted the bucket policy's
# is unknown at plan while module.access's role lookup waits for grants being
# created, so the first run adopts the state bucket alone (module.access
# overridden), as the backend's bucket exists before anything else. The plan
# runs then start from a state with the bucket and nothing of Identity Center;
# the apply runs fill it, and the runs after them plan and apply against it.
#
# The administrator role the policy names comes from the stack's own lookup,
# read at plan, once var.adopt lists the administrator set, and from
# module.access's otherwise (a new platform). Both lookups default to the same
# mocked role; a run that tells them apart overrides one.

variables {
  region                = "us-east-1"
  management_account_id = "111111111111"
  state_bucket          = "jaws-owner-access-state-111111111111"

  context = {
    name_root    = "jaws"
    organization = "Example-Platform"
    owner        = "example-owner"
    repository   = "Example-Platform/platform"
    managed_by   = "Example-Tool"
    tags         = { CostCenter = "platform" }
  }

  users = {
    owner-one = {
      given_name  = "Owner"
      family_name = "One"
      email       = "owner@example.com"
    }
    person-two = {
      given_name   = "Person"
      family_name  = "Two"
      email        = "person-two@example.com"
      display_name = "P. Two"
    }
  }

  permission_sets = {
    administrator = {
      name                = "AdministratorAccess"
      description         = "Full access to the account, for its administrators."
      session_duration    = "PT1H"
      managed_policy_arns = ["arn:aws:iam::aws:policy/AdministratorAccess"]
    }
    read_only = {
      name                = "ReadOnlyAccess"
      description         = "Read-only access to the account, without secret values."
      session_duration    = "PT8H"
      managed_policy_arns = ["arn:aws:iam::aws:policy/ReadOnlyAccess"]
      inline_policy = jsonencode({
        Version = "2012-10-17"
        Statement = [
          {
            Sid      = "DenySecretValues"
            Effect   = "Deny"
            Action   = ["secretsmanager:GetSecretValue", "kms:Decrypt"]
            Resource = "*"
          },
        ]
      })
    }
  }

  assignments = [
    { user = "owner-one", permission_set = "administrator", account_id = "111111111111" },
    { user = "owner-one", permission_set = "read_only", account_id = "111111111111" },
    { user = "owner-one", permission_set = "administrator", account_id = "222222222222" },
    { user = "owner-one", permission_set = "read_only", account_id = "222222222222" },
    { user = "owner-one", permission_set = "administrator", account_id = "333333333333" },
    { user = "owner-one", permission_set = "read_only", account_id = "333333333333" },
    { user = "person-two", permission_set = "read_only", account_id = "333333333333" },
  ]

  owners = ["owner-one"]

  adopt = {
    users            = {}
    permission_sets  = {}
    managed_policies = []
    inline_policies  = []
    assignments      = []
  }
}

mock_provider "aws" {
  mock_data "aws_ssoadmin_instances" {
    defaults = {
      arns               = ["arn:aws:sso:::instance/ssoins-0123456789abcdef"]
      identity_store_ids = ["d-0123456789"]
    }
  }

  mock_data "aws_organizations_organization" {
    defaults = {
      master_account_id = "111111111111"
    }
  }

  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "111111111111"
    }
  }

  # The provider checks a user's ID and a permission set's ARN when they are
  # used; person-two's and read_only's are overridden below, so they differ.
  mock_resource "aws_identitystore_user" {
    defaults = {
      user_id = "aaaaaaaa-1111-2222-3333-444444444444"
    }
  }

  mock_resource "aws_ssoadmin_permission_set" {
    defaults = {
      arn = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef"
    }
  }

  # The role Identity Center provisions for a permission set in the management
  # account; read_only's is overridden below, so the two differ.
  mock_data "aws_iam_roles" {
    defaults = {
      arns = ["arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"]
    }
  }
}

override_data {
  target = module.access.data.aws_iam_roles.provisioned["read_only"]
  values = {
    arns = ["arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_ReadOnlyAccess_fedcba9876543210"]
  }
}

override_resource {
  target = module.access.aws_identitystore_user.this["person-two"]
  values = {
    user_id = "bbbbbbbb-1111-2222-3333-444444444444"
  }
}

override_resource {
  target = module.access.aws_ssoadmin_permission_set.this["read_only"]
  values = {
    arn = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-fedcba9876543210"
  }
}

# The state bucket and its configuration are always adopted (imports.tf), and
# a mock provider cannot import, so each is overridden by address.
override_resource {
  target = module.state_bucket.aws_s3_bucket.this
  values = {
    id  = "jaws-owner-access-state-111111111111"
    arn = "arn:aws:s3:::jaws-owner-access-state-111111111111"
  }
}

override_resource {
  target = module.state_bucket.aws_s3_bucket_versioning.this
}

override_resource {
  target = module.state_bucket.aws_s3_bucket_server_side_encryption_configuration.this
}

override_resource {
  target = module.state_bucket.aws_s3_bucket_public_access_block.this
}

override_resource {
  target = module.state_bucket.aws_s3_bucket_ownership_controls.this
}

override_resource {
  target = module.state_bucket.aws_s3_bucket_policy.this
}

# The backend's bucket exists before anything else, so it is adopted even
# with nothing of Identity Center yet (module.access overridden, see above).
run "adopts_the_state_bucket_first" {
  command = apply

  override_module {
    target = module.access
    outputs = {
      user_ids        = {}
      permission_sets = {}
      role_arns = {
        administrator = "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"
        read_only     = null
      }
    }
  }

  assert {
    condition     = module.state_bucket.name == "jaws-owner-access-state-111111111111"
    error_message = "the state bucket is var.state_bucket, the backend's bucket, adopted by its name"
  }
}

# The plan passing is what shows the stack accepts read_only's inline deny as
# `jaws identity` renders it (secretsmanager:GetSecretValue and kms:Decrypt on
# *); the refuses_* runs below show what it refuses.
run "plans_both_sets" {
  command = plan

  assert {
    condition     = module.context.tags.ManagedBy == "Example-Tool" && module.context.tags.Project == "jaws" && module.context.tags.Repository == "Example-Platform/platform"
    error_message = "the tags follow the configuration's context, ManagedBy included (white-labelling)"
  }

  assert {
    condition     = module.context.tags.CostCenter == "platform"
    error_message = "the platform's own context.tags are in the provider's default tags, as on every jaws stack (docs/tagging.md)"
  }

  assert {
    condition = {
      for k, s in module.access.permission_sets : k => { name = s.name, session_duration = s.session_duration }
      } == {
      administrator = { name = "AdministratorAccess", session_duration = "PT1H" }
      read_only     = { name = "ReadOnlyAccess", session_duration = "PT8H" }
    }
    error_message = "both permission sets are planned, administrator for an hour and read_only for eight"
  }

  assert {
    condition     = local.import_ids == { users = {}, permission_sets = {}, managed_policies = {}, inline_policies = {}, assignments = {} }
    error_message = "with nothing to adopt, nothing of Identity Center is imported"
  }

  assert {
    condition     = length(data.aws_iam_roles.administrator) == 0
    error_message = "without an adopted administrator set there is no role to look up at plan: the policy waits for module.access's lookup"
  }
}

# The stack refuses a read_only set whose inline policy would let it read a
# secret value or decrypt a SecureString, whatever renders the variables.
run "refuses_a_read_only_set_that_reads_secrets" {
  command = plan

  variables {
    permission_sets = {
      administrator = var.permission_sets["administrator"]
      read_only = merge(var.permission_sets["read_only"], {
        inline_policy = jsonencode({
          Version   = "2012-10-17"
          Statement = [{ Effect = "Deny", Action = "kms:Decrypt", Resource = "*" }]
        })
      })
    }
  }

  expect_failures = [var.permission_sets]
}

run "refuses_a_conditional_deny" {
  command = plan

  variables {
    permission_sets = {
      administrator = var.permission_sets["administrator"]
      read_only = merge(var.permission_sets["read_only"], {
        inline_policy = jsonencode({
          Version = "2012-10-17"
          Statement = [{
            Effect    = "Deny"
            Action    = ["secretsmanager:GetSecretValue", "kms:Decrypt"]
            Resource  = "*"
            Condition = { StringEquals = { "aws:RequestedRegion" = "eu-west-1" } }
          }]
        })
      })
    }
  }

  expect_failures = [var.permission_sets]
}

run "refuses_a_read_only_set_without_its_inline_policy" {
  command = plan

  variables {
    permission_sets = {
      administrator = var.permission_sets["administrator"]
      read_only     = merge(var.permission_sets["read_only"], { inline_policy = null })
    }
  }

  expect_failures = [var.permission_sets]
}

# AWS rejects an empty description, which the module would send as null.
run "refuses_an_empty_description" {
  command = plan

  variables {
    permission_sets = {
      administrator = merge(var.permission_sets["administrator"], { description = " " })
      read_only     = var.permission_sets["read_only"]
    }
  }

  expect_failures = [var.permission_sets]
}

run "refuses_an_owner_who_is_not_a_user" {
  command = plan

  variables {
    owners = ["owner-one", "nobody"]
  }

  expect_failures = [var.owners]
}

run "refuses_a_non_management_account" {
  command = plan

  variables {
    management_account_id = "333333333333"
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "refuses_another_account_s_credentials" {
  command = plan

  override_data {
    target = data.aws_caller_identity.this
    values = {
      account_id = "222222222222"
    }
  }

  expect_failures = [data.aws_organizations_organization.this]
}

run "refuses_no_identity_center" {
  command = plan

  override_data {
    target = data.aws_ssoadmin_instances.this
    values = {
      arns               = []
      identity_store_ids = []
    }
  }

  expect_failures = [data.aws_ssoadmin_instances.this]
}

# The owner's user, both sets with their policies and the owner's three admin
# grants already exist; the read_only grants and the second user do not. A mock
# provider cannot import, so every imported address is overridden: an import
# planned at any other address would fail the run.
run "adopts_what_identity_center_has" {
  command = plan

  variables {
    adopt = {
      users = { owner-one = "11111111-2222-3333-4444-555555555555" }
      permission_sets = {
        administrator = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef"
        read_only     = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-fedcba9876543210"
      }
      managed_policies = [
        { permission_set = "administrator", policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess" },
        { permission_set = "read_only", policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess" },
      ]
      inline_policies = ["read_only"]
      assignments = [
        { user = "owner-one", permission_set = "administrator", account_id = "111111111111" },
        { user = "owner-one", permission_set = "administrator", account_id = "222222222222" },
        { user = "owner-one", permission_set = "administrator", account_id = "333333333333" },
      ]
    }
  }

  override_resource {
    target = module.access.aws_identitystore_user.this["owner-one"]
    values = {
      user_id = "11111111-2222-3333-4444-555555555555"
    }
  }

  override_resource {
    target = module.access.aws_ssoadmin_permission_set.this["administrator"]
    values = {
      arn = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef"
    }
  }

  override_resource {
    target = module.access.aws_ssoadmin_permission_set.this["read_only"]
    values = {
      arn = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-fedcba9876543210"
    }
  }

  override_resource {
    target = module.access.aws_ssoadmin_managed_policy_attachment.this["administrator|arn:aws:iam::aws:policy/AdministratorAccess"]
  }

  override_resource {
    target = module.access.aws_ssoadmin_managed_policy_attachment.this["read_only|arn:aws:iam::aws:policy/ReadOnlyAccess"]
  }

  override_resource {
    target = module.access.aws_ssoadmin_permission_set_inline_policy.this["read_only"]
  }

  override_resource {
    target = module.access.aws_ssoadmin_account_assignment.this["owner-one|administrator|111111111111"]
  }

  override_resource {
    target = module.access.aws_ssoadmin_account_assignment.this["owner-one|administrator|222222222222"]
  }

  override_resource {
    target = module.access.aws_ssoadmin_account_assignment.this["owner-one|administrator|333333333333"]
  }

  # The administrator role IAM lists today, distinct from module.access's
  # mocked one so the policy shows which lookup it names.
  override_data {
    target = data.aws_iam_roles.administrator
    values = {
      arns = ["arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_00aa11bb22cc33dd"]
    }
  }

  # Each map's keys are its import blocks' target keys in module.access, and
  # its values the import IDs in the provider's formats (imports.tf).
  assert {
    condition = local.import_ids == {
      users = {
        owner-one = "d-0123456789/11111111-2222-3333-4444-555555555555"
      }
      permission_sets = {
        administrator = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef,arn:aws:sso:::instance/ssoins-0123456789abcdef"
        read_only     = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-fedcba9876543210,arn:aws:sso:::instance/ssoins-0123456789abcdef"
      }
      managed_policies = {
        "administrator|arn:aws:iam::aws:policy/AdministratorAccess" = "arn:aws:iam::aws:policy/AdministratorAccess,arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef,arn:aws:sso:::instance/ssoins-0123456789abcdef"
        "read_only|arn:aws:iam::aws:policy/ReadOnlyAccess"          = "arn:aws:iam::aws:policy/ReadOnlyAccess,arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-fedcba9876543210,arn:aws:sso:::instance/ssoins-0123456789abcdef"
      }
      inline_policies = {
        read_only = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-fedcba9876543210,arn:aws:sso:::instance/ssoins-0123456789abcdef"
      }
      assignments = {
        "owner-one|administrator|111111111111" = "11111111-2222-3333-4444-555555555555,USER,111111111111,AWS_ACCOUNT,arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef,arn:aws:sso:::instance/ssoins-0123456789abcdef"
        "owner-one|administrator|222222222222" = "11111111-2222-3333-4444-555555555555,USER,222222222222,AWS_ACCOUNT,arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef,arn:aws:sso:::instance/ssoins-0123456789abcdef"
        "owner-one|administrator|333333333333" = "11111111-2222-3333-4444-555555555555,USER,333333333333,AWS_ACCOUNT,arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef,arn:aws:sso:::instance/ssoins-0123456789abcdef"
      }
    }
    error_message = "the import blocks adopt exactly the listed user, sets, policies and grants, at their module.access addresses, with the provider's import IDs"
  }

  # Imported objects plan with the values Identity Center has (here the
  # overrides), known at plan; a created one's would be unknown until apply.
  assert {
    condition     = module.access.user_ids["owner-one"] == "11111111-2222-3333-4444-555555555555" && module.access.permission_sets["administrator"].arn == "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef"
    error_message = "the owner's user and the administrator set are the adopted ones"
  }

  # Grants are being created, so module.access's lookup is unknown at plan; the
  # stack's is read at plan, so the plan shows the exact policy. An unknown
  # policy would fail these assertions rather than pass them.
  assert {
    condition = jsondecode(module.state_bucket.policy).Statement[1].Condition == {
      ArnNotEquals = {
        "aws:PrincipalArn" = [
          "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_00aa11bb22cc33dd",
          "arn:aws:iam::111111111111:root",
        ]
      }
    }
    error_message = "with the administrator set adopted, the policy names the role IAM lists at plan, by its exact ARN, beside root"
  }

  assert {
    condition = jsondecode(module.state_bucket.policy).Statement[2].Condition == {
      ArnEquals = {
        "aws:PrincipalArn" = "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_00aa11bb22cc33dd"
      }
      StringNotLike = {
        "aws:userid" = ["*:owner-one"]
      }
    }
    error_message = "the person check is on the role IAM lists at plan, for the owners' sessions"
  }
}

# An adopted grant needs its user's ID and its set's ARN for the import ID.
run "refuses_an_adopted_grant_of_an_unadopted_set" {
  command = plan

  variables {
    adopt = {
      users            = { owner-one = "11111111-2222-3333-4444-555555555555" }
      permission_sets  = {}
      managed_policies = []
      inline_policies  = []
      assignments = [
        { user = "owner-one", permission_set = "administrator", account_id = "111111111111" },
      ]
    }
  }

  expect_failures = [var.adopt]
}

# The first apply of the grants: the role lookup waits for them, so it is
# unknown at plan and read during apply. If IAM does not list the role by
# then, the apply stops at the gate and the bucket policy is never written.
run "refuses_an_apply_before_iam_lists_the_admin_role" {
  command = apply

  override_data {
    target = module.access.data.aws_iam_roles.provisioned["administrator"]
    values = {
      arns = []
    }
  }

  expect_failures = [terraform_data.admin_role]
}

run "state_bucket_is_owners_only" {
  command = apply

  assert {
    condition     = module.state_bucket.name == "jaws-owner-access-state-111111111111"
    error_message = "the state bucket is var.state_bucket, the backend's bucket"
  }

  assert {
    condition     = length(data.aws_iam_roles.administrator) == 0
    error_message = "with nothing adopted (a new platform) the policy names module.access's role, looked up after the grants"
  }

  assert {
    condition     = [for st in jsondecode(module.state_bucket.policy).Statement : st.Sid] == ["DenyInsecureTransport", "DenyAllButTheAdmins", "DenyOtherSessionsOf0"]
    error_message = "the policy is TLS only, owners-only and the person check, in that order"
  }

  assert {
    condition     = alltrue([for st in jsondecode(module.state_bucket.policy).Statement : st.Effect == "Deny" && st.Principal == "*"])
    error_message = "every statement is a deny for every principal: the policy bounds IAM and grants nothing"
  }

  assert {
    condition = jsondecode(module.state_bucket.policy).Statement[1].Condition == {
      ArnNotEquals = {
        "aws:PrincipalArn" = [
          "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef",
          "arn:aws:iam::111111111111:root",
        ]
      }
    }
    error_message = "only the management account's administrator role, by its exact ARN, and its root may use the bucket"
  }

  assert {
    condition = jsondecode(module.state_bucket.policy).Statement[2].Condition == {
      ArnEquals = {
        "aws:PrincipalArn" = "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"
      }
      StringNotLike = {
        "aws:userid" = ["*:owner-one"]
      }
    }
    error_message = "of the administrator role's sessions only the owners' (var.owners) may use the bucket"
  }
}

run "outputs" {
  command = apply

  assert {
    condition     = output.access_portal_url == "https://d-0123456789.awsapps.com/start"
    error_message = "the access portal is the identity store's"
  }

  assert {
    condition     = output.identity_store_id == "d-0123456789"
    error_message = "identity_store_id is the instance's identity store"
  }

  assert {
    condition = output.role_arns == {
      administrator = "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"
      read_only     = "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_ReadOnlyAccess_fedcba9876543210"
    }
    error_message = "role_arns is each set's role in the management account"
  }

  assert {
    condition     = { for k, s in output.permission_sets : k => s.name } == { administrator = "AdministratorAccess", read_only = "ReadOnlyAccess" }
    error_message = "permission_sets names each set, the sso_role_name of a profile"
  }

  assert {
    condition = output.user_ids == {
      owner-one  = "aaaaaaaa-1111-2222-3333-444444444444"
      person-two = "bbbbbbbb-1111-2222-3333-444444444444"
    }
    error_message = "user_ids is each user's identity store ID, by user name"
  }
}

# After the applies above no grant changes, so the role lookup runs at plan. If
# IAM does not list the administrator role, the plan stops at the gate before
# the state bucket's policy is evaluated, rather than writing one without it.
run "refuses_before_iam_lists_the_admin_role" {
  command = plan

  override_data {
    target = module.access.data.aws_iam_roles.provisioned["administrator"]
    values = {
      arns = []
    }
  }

  expect_failures = [terraform_data.admin_role]
}

# The runs below adopt the administrator set, which the applies above created.

# Adopted, but IAM lists no role for it here at plan (the set is not
# provisioned in this account yet): the policy names module.access's role.
run "falls_back_when_iam_lists_no_role_at_plan" {
  command = plan

  variables {
    adopt = {
      users            = {}
      permission_sets  = { administrator = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef" }
      managed_policies = []
      inline_policies  = []
      assignments      = []
    }
  }

  override_data {
    target = data.aws_iam_roles.administrator
    values = {
      arns = []
    }
  }

  assert {
    condition     = length(data.aws_iam_roles.administrator) == 1
    error_message = "with the administrator set adopted, the stack looks its role up at plan"
  }

  assert {
    condition     = local.admin_role_arn == "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"
    error_message = "when the stack's lookup finds nothing, the policy names module.access's role"
  }

  assert {
    condition     = jsondecode(module.state_bucket.policy).Statement[2].Condition.ArnEquals["aws:PrincipalArn"] == local.admin_role_arn
    error_message = "the person check is on that role"
  }
}

# Adopted, and neither lookup finds the role: the plan stops at the gate, as
# without adoption, rather than write a policy without the administrator role.
run "refuses_an_adopted_set_whose_role_iam_does_not_list" {
  command = plan

  variables {
    adopt = {
      users            = {}
      permission_sets  = { administrator = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef" }
      managed_policies = []
      inline_policies  = []
      assignments      = []
    }
  }

  override_data {
    target = data.aws_iam_roles.administrator
    values = {
      arns = []
    }
  }

  override_data {
    target = module.access.data.aws_iam_roles.provisioned["administrator"]
    values = {
      arns = []
    }
  }

  expect_failures = [terraform_data.admin_role]
}

# The role the plan read is the one the apply writes, or none: if IAM lists
# another administrator role once the grants are applied, the apply stops at
# the gate before the policy is written. The gate is a no-op here (the plan
# reads the role already in its input), and its conditions are checked again
# during apply all the same.
run "refuses_an_apply_whose_grants_change_the_admin_role" {
  command = apply

  variables {
    adopt = {
      users            = {}
      permission_sets  = { administrator = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-0123456789abcdef" }
      managed_policies = []
      inline_policies  = []
      assignments      = []
    }
    assignments = concat(var.assignments, [
      { user = "person-two", permission_set = "read_only", account_id = "222222222222" },
    ])
  }

  override_data {
    target = module.access.data.aws_iam_roles.provisioned["administrator"]
    values = {
      arns = ["arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_ffeeddccbbaa9988"]
    }
  }

  expect_failures = [terraform_data.admin_role]
}
