# The foundation of the account the platform configuration describes. The default runs plan the
# product's neutral platform configuration (../tests/fixtures/platform) as written; the others plan
# fixtures (tests/fixtures/*.yaml, kept equal to it plus a few values by
# tests/test_foundation_fixtures.py).
# Mock providers: nothing is called.

test {
  parallel = true
}

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "222222222222"
    }
  }

  mock_data "aws_iam_openid_connect_provider" {
    defaults = {
      arn = "arn:aws:iam::222222222222:oidc-provider/token.actions.githubusercontent.com"
    }
  }

  # The sign-in pool (sign-in.tf) checks that it is built in us-east-1.
  mock_data "aws_region" {
    defaults = {
      region = "us-east-1"
    }
  }

  # The sign-in domain's certificate: its validation records are keyed by
  # these, which a plan otherwise leaves unknown.
  mock_resource "aws_acm_certificate" {
    override_during = plan
    defaults = {
      arn = "arn:aws:acm:us-east-1:222222222222:certificate/00000000-0000-0000-0000-000000000000"
      domain_validation_options = [{
        domain_name           = "sign-in.example.com"
        resource_record_name  = "_validation.sign-in.example.com."
        resource_record_type  = "CNAME"
        resource_record_value = "_validation.acm-validations.aws."
      }]
    }
  }
}

mock_provider "databricks" {
  alias = "account"
}

mock_provider "databricks" {
  alias = "shared"
}

mock_provider "time" {}

# A private site's sign-in function is packaged by archive_file, which would
# otherwise write its zip under foundation/.terraform at plan time.
mock_provider "archive" {}

# A private site's certificate (private-sites.tf): its validation records are
# its own domain's, not the sign-in domain's that the aws mock gives every
# certificate.
override_resource {
  target          = module.private_site["internal"].module.distribution.aws_acm_certificate.this
  override_during = plan
  values = {
    arn = "arn:aws:acm:us-east-1:222222222222:certificate/11111111-1111-1111-1111-111111111111"
    domain_validation_options = [{
      domain_name           = "internal.example.com"
      resource_record_name  = "_validation.internal.example.com."
      resource_record_type  = "CNAME"
      resource_record_value = "_validation.acm-validations.aws."
    }]
  }
}

# A private site's bucket names its sync role by the ARN its name gives, and a
# check compares that with the role's (private-sites.tf).
override_resource {
  target          = module.private_site_ci_sync["internal"].module.role.aws_iam_role.this
  override_during = plan
  values = {
    arn = "arn:aws:iam::222222222222:role/jaws-internal-ci-sync"
  }
}

# Check blocks compare module outputs with ARNs and URLs the stack derives;
# mocked, those outputs are unknown at plan, so they are given the derived values.
override_module {
  target = module.sites_image
  outputs = {
    arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-cli"
  }
}

override_module {
  target = module.databricks_shared_host
  outputs = {
    workspace_id  = 1111111111111111
    workspace_url = "https://dbc-00000000-0000.cloud.databricks.com"
  }
}

override_module {
  target = module.site_bucket["main-site"]
  outputs = {
    arn = "arn:aws:s3:::jaws-main-site"
  }
}

override_module {
  target = module.site_bucket["cs-survival-guide"]
  outputs = {
    arn = "arn:aws:s3:::jaws-cs-survival-guide"
  }
}

override_module {
  target = module.site_bucket["guitar-knowledge-base"]
  outputs = {
    arn = "arn:aws:s3:::jaws-guitar-knowledge-base"
  }
}

# The catalogs' storage builds IAM policies from data sources a mock provider
# fills with random strings; its own module test covers it.
override_module {
  target = module.dataset_catalog_storage
  outputs = {
    url                     = "s3://jaws-dataset-catalogs/managed"
    external_location_name  = "jaws-dataset-catalogs"
    storage_credential_name = "jaws-dataset-catalogs"
    bucket_name             = "jaws-dataset-catalogs"
    uc_role_arn             = "arn:aws:iam::222222222222:role/jaws-dataset-catalogs"
  }
}

# The fixtures are single files under tests/fixtures/, which has no datasets/:
# every run reads the product's datasets fixture unless it says otherwise.
variables {
  config_path   = "../tests/fixtures/platform"
  datasets_path = "../tests/fixtures/datasets"
}

run "stamps_the_platform_s_own_tags" {
  state_key = "stamps_the_platform_s_own_tags"
  command   = plan

  variables {
    config_path = "tests/fixtures/platform-tags.yaml"
  }

  assert {
    condition     = module.context.tags["Department"] == "platform"
    error_message = "a tag in context.tags is stamped on the foundation's resources"
  }
}

run "the_account_is_config_yamls" {
  state_key = "the_account_is_config_yamls"
  command   = plan

  assert {
    condition     = local.account_id == "222222222222" && local.state_bucket_name == "jaws-terraform-state-222222222222"
    error_message = "the account is 222222222222, with the state bucket jaws-terraform-state-222222222222"
  }

  assert {
    condition     = module.infra_ci_plan.role_name == "jaws-infra-ci-plan" && module.infra_ci_apply.role_name == "jaws-infra-ci-apply"
    error_message = "the foundation's own roles are jaws-infra-ci-plan and jaws-infra-ci-apply"
  }

  assert {
    condition     = local.sites_image_repository_arn == "arn:aws:ecr:us-east-1:222222222222:repository/jaws-cli"
    error_message = "the tool's image repository is jaws-cli"
  }

  assert {
    condition = jsonencode(module.context.tags) == jsonencode({
      Organization = "Example-Platform"
      Project      = "jaws"
      Environment  = "prod"
      Repository   = "Jaws-Platform/jaws"
      ManagedBy    = "JAWS"
      Owner        = "example-owner"
    })
    error_message = "the foundation's tags are Organization=Example-Platform (context.organization), Project=jaws, ManagedBy=JAWS"
  }

  assert {
    condition     = local.context.name_root == "jaws" && module.context.name_prefix == "jaws-jaws-prod"
    error_message = "names keep the name root (context.name_root), whatever the Organization tag says"
  }

  assert {
    condition = length(local.bucket_admin_principal_arns) == 3 && slice(local.bucket_admin_principal_arns, 0, 2) == [
      "arn:aws:iam::222222222222:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef",
      "arn:aws:iam::222222222222:root",
    ]
    error_message = "the break-glass principals are the owner's admin role and the account's root, then the apply role"
  }
}

run "every_registered_project_is_served" {
  state_key = "every_registered_project_is_served"
  command   = plan

  assert {
    condition     = length(data.aws_iam_role.site_core_publisher) == 0
    error_message = "sites default to their own apply role as production writer"
  }

  assert {
    condition     = toset(keys(module.site_bucket)) == toset(keys(local.projects)) && toset(keys(module.site_ci_apply)) == toset(keys(local.projects))
    error_message = "every registered site has its bucket and roles"
  }

  assert {
    condition     = toset(keys(module.bot_ci_plan)) == toset(keys(local.bots)) && toset(keys(module.bot_ci_apply)) == toset(keys(local.bots))
    error_message = "every registered bot and research project has its roles"
  }

  assert {
    condition     = toset(keys(module.databricks_ci_plan)) == toset(keys(local.databricks_projects))
    error_message = "every registered Databricks project has its roles"
  }

  assert {
    condition     = module.bot_ci_plan["braveheart-trainer"].role_name == "jaws-braveheart-trainer-ci-plan" && local.bot_datasets["braveheart-trainer"] == ["jaws-braveheart-trainer-nets"]
    error_message = "a project's roles carry the jaws prefix and manage its jaws- buckets"
  }

  assert {
    condition     = local.hosts_task_runners && length(module.spot_service_linked_role) == 1 && jsonencode(local.infra_ci.foundation.service_linked_role_services) == jsonencode(["spot.amazonaws.com", "replicator.lambda.amazonaws.com", "logger.cloudfront.amazonaws.com"])
    error_message = "projects run tasks here, so the foundation owns the EC2 Spot service-linked role and the infra roles may manage it, before Lambda@Edge's two"
  }
}

run "switches_only_the_selected_site_production_writer" {
  state_key = "switches_only_the_selected_site_production_writer"
  command   = plan

  variables {
    config_path = "tests/fixtures/relabelled.yaml"
  }

  override_module {
    target          = module.site_ci_apply
    override_during = plan
    outputs         = { role_arn = "arn:aws:iam::222222222222:role/fixture-ci-apply" }
  }

  override_module {
    target          = module.site_ci_preview
    override_during = plan
    outputs         = { role_arn = "arn:aws:iam::222222222222:role/fixture-ci-preview" }
  }

  override_data {
    target = data.aws_iam_role.site_core_publisher["main-site"]
    values = { arn = "arn:aws:iam::222222222222:role/jaws-main-site-core-publisher" }
  }

  assert {
    condition = keys(data.aws_iam_role.site_core_publisher) == ["main-site"] && alltrue([
      for key, writers in local.site_prefix_writers :
      writers["prod/"] == [key == "main-site" ? "arn:aws:iam::222222222222:role/jaws-main-site-core-publisher" : module.site_ci_apply[key].role_arn] &&
      writers["dev/"] == [module.site_ci_apply[key].role_arn] &&
      writers["previews/"] == [module.site_ci_preview[key].role_arn]
    ])
    error_message = "only an opted-in site's prod/ switches to the Core publisher"
  }

  assert {
    condition = (
      module.mirror_bucket["handbook"].name == "jaws-handbook-mirror" &&
      length(local.mirror_cloudfront_readers["handbook"]) == 1 &&
      contains(keys(module.mirror_ci_plan), "handbook") &&
      keys(module.mirror_ci_sync) == ["field-notes"]
    )
    error_message = "the opted-in mirror retains its original bucket, reader and plan role, and retires only its legacy sync role"
  }
}

# The state bucket's policy is hardened: it denies every state prefix it does
# not list, whatever a role's IAM allows (state.tf). So each CI role's state
# must be listed there with that role, or the role fails at `terraform init`.
run "the_reconcile_reaches_its_state" {
  state_key = "the_reconcile_reaches_its_state"
  command   = plan

  override_module {
    target = module.data_access_ci_plan
    outputs = {
      role_arn = "arn:aws:iam::222222222222:role/jaws-data-access-ci-plan"
    }
  }

  override_module {
    target = module.data_access_ci_apply
    outputs = {
      role_arn = "arn:aws:iam::222222222222:role/jaws-data-access-ci-apply"
    }
  }

  assert {
    condition = jsonencode(try(local.state_prefix_access[local.data_access_ci.tfstate.key], null)) == jsonencode({
      read  = ["arn:aws:iam::222222222222:role/jaws-data-access-ci-plan"]
      write = ["arn:aws:iam::222222222222:role/jaws-data-access-ci-apply"]
    })
    error_message = "the state bucket policy must list data-access's key, readable by its plan role and writable by its apply role, or both roles are denied their own state"
  }
}

run "the_databricks_names_follow_the_name_root" {
  state_key = "the_databricks_names_follow_the_name_root"
  command   = plan

  variables {
    config_path = "tests/fixtures/databricks-defaults.yaml"
  }

  # The file-level overrides spell the jaws root's bucket ARNs; this run's root is acme.
  override_module {
    target = module.site_bucket["main-site"]
    outputs = {
      arn = "arn:aws:s3:::acme-main-site"
    }
  }

  override_module {
    target = module.site_bucket["cs-survival-guide"]
    outputs = {
      arn = "arn:aws:s3:::acme-cs-survival-guide"
    }
  }

  override_module {
    target = module.site_bucket["guitar-knowledge-base"]
    outputs = {
      arn = "arn:aws:s3:::acme-guitar-knowledge-base"
    }
  }

  override_resource {
    target          = module.private_site_ci_sync["internal"].module.role.aws_iam_role.this
    override_during = plan
    values = {
      arn = "arn:aws:iam::222222222222:role/acme-internal-ci-sync"
    }
  }

  assert {
    condition     = local.databricks.secret_parameter == "/acme/databricks/client-secret" && local.databricks.metastore_name == "acme-us-east-1" && local.databricks.audit_bucket == "acme-audit"
    error_message = "the Databricks names a platform leaves out follow its name root, and one it states wins"
  }

  # name_prefix is <name_root>-<project>-<environment>: with the project the name root, acme-acme-prod.
  assert {
    condition     = module.context.tags["Project"] == "acme" && module.context.name_prefix == "acme-acme-prod"
    error_message = "the platform's own Project tag, and the name prefix derived from it, are the name root's"
  }

  # The stack's own name_prefix (foundation/context.tf), which the zone's Name tag uses (dns.tf).
  assert {
    condition     = local.name_prefix == "acme"
    error_message = "the name prefix the foundation's stacks use is the name root"
  }
}

run "databricks_is_built_and_onboards_the_registry" {
  state_key = "databricks_is_built_and_onboards_the_registry"
  command   = plan

  assert {
    condition     = length(module.databricks_metastore) == 1 && length(module.databricks_audit_logs) == 1 && length(module.databricks_shared_host) == 1
    error_message = "the metastore, the audit log delivery and the shared host are the foundation's"
  }

  assert {
    condition     = local.databricks.metastore_name == "jaws-us-east-1" && local.databricks.audit_bucket == "jaws-databricks-audit-logs" && local.databricks_host_name == "jaws-shared" && local.databricks_log_delivery_role_name == "jaws-databricks-log-delivery"
    error_message = "the metastore, audit bucket, shared host and log delivery role carry the jaws names"
  }

  assert {
    condition     = module.databricks_metastore[0].admin_group_name == "jaws-metastore-admins"
    error_message = "the metastore admin group is jaws-metastore-admins, the name the CLI gives the data-access stack (access.py metastore_admin_group)"
  }

  assert {
    condition     = local.databricks_secret_parameter_arn == "arn:aws:ssm:us-east-1:222222222222:parameter/jaws/databricks/client-secret" && local.databricks_events_arn_prefix == "arn:aws:s3:::jaws-databricks-audit-logs/events/"
    error_message = "the roles name the account's Databricks secret and audit bucket"
  }

  assert {
    condition     = contains(keys(local.onboarded_datasets), "braveheart-selfplay-positions") && contains(keys(module.producer_catalog), "braveheart_selfplay")
    error_message = "with the host recorded, the registry's datasets are onboarded under their producers' catalogs"
  }

  assert {
    condition     = local.onboarded_datasets["braveheart-selfplay-positions"].platform_name == "jaws-ds-braveheart-selfplay-positions" && local.onboarded_datasets["braveheart-selfplay-positions"].bucket == "jaws-braveheart-selfplay-positions"
    error_message = "a dataset's platform role and the bucket it reads carry the jaws names"
  }
}

# The platform's repositories are Jaws-Platform/jaws alone, with no hub. Its own
# workflows' tokens name it, and only it. (Which roles trust them:
# tests/test_repository_trust.py.)
run "the_platform_repository_is_trusted_as_before" {
  state_key = "the_platform_repository_is_trusted_as_before"
  command   = plan

  assert {
    condition     = local.platform_trust.repository == "Jaws-Platform/jaws" && length(local.platform_trust.additional_repositories) == 0 && length(local.hub_trust) == 0
    error_message = "config/platform.yaml lists Jaws-Platform/jaws alone, and names no hub"
  }

  assert {
    condition     = module.context.tags["Repository"] == "Jaws-Platform/jaws"
    error_message = "the Repository tag is Jaws-Platform/jaws"
  }

  assert {
    condition = jsondecode(module.infra_ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:pull_request",
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:ref:refs/heads/main",
    ]
    error_message = "with one repository the plan role trusts its pull requests and its main branch in the immutable subject form and nothing else"
  }

  assert {
    condition     = alltrue([for key, role in module.site_ci_plan : length(jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]) == 1])
    error_message = "without a hub a site's plan role trusts only its own repository, in the immutable form"
  }
}

# A hub release's jobs after its one reviewed apply run in prod-rollout, a
# main-only environment without a reviewer: image and current as the infra apply
# role, monitoring-apply and email-apply as theirs. Exactly those three apply
# roles trust it, in the immutable subject form; every other role trusts prod alone.
run "only_the_release_s_rollout_roles_trust_prod_rollout" {
  state_key = "only_the_release_s_rollout_roles_trust_prod_rollout"
  command   = plan

  variables {
    config_path = "tests/fixtures/two-repositories.yaml"
  }

  assert {
    condition = alltrue([
      for policy in concat(
        [module.infra_ci_apply.assume_role_policy],
        [for role in module.monitoring_ci_apply : role.assume_role_policy],
        [for role in module.email_ci_apply : role.assume_role_policy],
        ) : alltrue([
          for subject in [
            "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:environment:prod-rollout",
            "repo:Example-Hub@10000099/platform@20000099:environment:prod-rollout",
            "repo:Example-Hub@10000099/platform@20000099:environment:prod",
          ] : contains(jsondecode(policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], subject)
      ])
    ])
    error_message = "the infra, monitoring and email apply roles trust prod and prod-rollout, for each repository in the immutable subject form"
  }

  assert {
    condition     = length(module.monitoring_ci_apply) == 1 && length(module.email_ci_apply) == 1
    error_message = "the fixture has monitoring and email, so their apply roles exist to be checked"
  }

  assert {
    condition = alltrue([
      for policy in concat(
        [module.data_access_ci_apply.assume_role_policy],
        [for key, role in module.bot_ci_apply : role.assume_role_policy],
        [for key, role in module.databricks_ci_apply : role.assume_role_policy],
        [for key, role in module.site_ci_apply : role.assume_role_policy],
        ) : length([
          for subject in jsondecode(policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] : subject if endswith(subject, ":environment:prod-rollout")
      ]) == 0
    ])
    error_message = "no other apply role trusts prod-rollout: data-access, bot, Databricks and site apply roles stay prod only"
  }
}

run "a_second_repository_is_trusted_alongside_the_first" {
  state_key = "a_second_repository_is_trusted_alongside_the_first"
  command   = plan

  variables {
    config_path = "tests/fixtures/two-repositories.yaml"
  }

  assert {
    condition = jsondecode(module.infra_ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:pull_request",
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:ref:refs/heads/main",
      "repo:Example-Hub@10000099/platform@20000099:pull_request",
      "repo:Example-Hub@10000099/platform@20000099:ref:refs/heads/main",
    ]
    error_message = "the plan role trusts both repositories' pull requests, in the immutable form only (first, second)"
  }

  assert {
    condition = alltrue([
      for policy in concat(
        [module.data_access_ci_plan.assume_role_policy],
        [for role in module.monitoring_ci_plan : role.assume_role_policy],
        [for key, role in module.bot_ci_plan : role.assume_role_policy],
        [for key, role in module.databricks_ci_plan : role.assume_role_policy],
      ) : contains(jsondecode(policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], "repo:Example-Hub@10000099/platform@20000099:pull_request")
    ])
    error_message = "every plan role of the platform's own trusts the second repository's pull requests"
  }

  assert {
    condition = alltrue([
      for policy in concat(
        [module.infra_ci_apply.assume_role_policy],
        [module.data_access_ci_apply.assume_role_policy],
        [for role in module.monitoring_ci_apply : role.assume_role_policy],
        [for key, role in module.bot_ci_apply : role.assume_role_policy],
        [for key, role in module.databricks_ci_apply : role.assume_role_policy],
      ) : contains(jsondecode(policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], "repo:Example-Hub@10000099/platform@20000099:environment:prod")
    ])
    error_message = "every apply role of the platform's own trusts the second repository's prod environment"
  }

  assert {
    condition     = module.context.tags["Repository"] == local.platform_repository.repository && module.context.tags["Repository"] == "Jaws-Platform/jaws"
    error_message = "the Repository tag names the first repository"
  }

  assert {
    condition     = alltrue([for key, role in module.site_ci_plan : length(jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]) == 1])
    error_message = "without a hub a site's plan role still trusts only its own repository"
  }
}

run "the_hub_plans_every_site" {
  state_key = "the_hub_plans_every_site"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition = alltrue([
      for key, role in module.site_ci_plan :
      length(jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]) == 2 && contains(jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], "repo:Example-Hub@10000099/platform@20000099:pull_request")
    ])
    error_message = "with a hub each site's plan role trusts the hub's pull requests too"
  }

  assert {
    condition     = alltrue([for key, role in module.site_ci_apply : length(jsondecode(role.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]) == 1])
    error_message = "a site's apply role still trusts only its own repository"
  }
}

run "refuses_a_hub_it_does_not_trust" {
  state_key = "refuses_a_hub_it_does_not_trust"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub-not-trusted.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  expect_failures = [data.aws_iam_openid_connect_provider.github]
}

run "no_hub_image_without_a_hub" {
  state_key = "no_hub_image_without_a_hub"
  command   = plan

  assert {
    condition     = length(module.hub_image) == 0 && local.hub_image_repository_arn == null
    error_message = "without a hub nothing creates the hub image's repository"
  }

  assert {
    condition     = !contains(keys(module.infra_ci_plan.policy_arns), "ecr/pull")
    error_message = "without a hub the infra plan role pulls nothing"
  }

  assert {
    condition     = toset(keys(module.infra_ci_apply.policy_arns)) == toset(["tfstate/write", "foundation/read", "foundation/manage", "ecr/push", "databricks/read", "ecr-public/pull", "private-site/read", "private-site/manage"])
    error_message = "without a hub the infra apply role's policies are its six and the two private-site grants"
  }

  assert {
    condition     = alltrue([for key, role in module.site_ci_plan : toset(keys(role.policy_arns)) == toset(["tfstate/read", "static-site/read", "ecr/pull"])])
    error_message = "without a hub a site's plan role keeps today's three policies"
  }
}

run "a_hub_gets_its_image_repository" {
  state_key = "a_hub_gets_its_image_repository"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition     = length(module.hub_image) == 1 && local.hub_image_repository_arn == "arn:aws:ecr:us-east-1:${local.account_id}:repository/jaws-platform"
    error_message = "the hub's image repository is created in the platform account, never the management account"
  }

  assert {
    condition = alltrue([
      for keys in concat(
        [keys(module.infra_ci_plan.policy_arns), keys(module.infra_ci_apply.policy_arns)],
        [keys(module.data_access_ci_plan.policy_arns), keys(module.data_access_ci_apply.policy_arns)],
        [for r in module.monitoring_ci_plan : keys(r.policy_arns)],
        [for r in module.monitoring_ci_apply : keys(r.policy_arns)],
        [for r in module.email_ci_plan : keys(r.policy_arns)],
        [for r in module.email_ci_apply : keys(r.policy_arns)],
        [for k, r in module.bot_ci_plan : keys(r.policy_arns)],
        [for k, r in module.bot_ci_apply : keys(r.policy_arns)],
        [for k, r in module.bot_ci_release : keys(r.policy_arns)],
        [for k, r in module.bot_ci_task : keys(r.policy_arns)],
        [for k, r in module.databricks_ci_plan : keys(r.policy_arns)],
        [for k, r in module.databricks_ci_apply : keys(r.policy_arns)],
        [for k, r in module.site_ci_plan : keys(r.policy_arns)],
        [for k, r in module.site_ci_preview : keys(r.policy_arns)],
        [for k, r in module.site_ci_apply : keys(r.policy_arns)],
      ) : contains(keys, "ecr/pull")
    ])
    error_message = "every CI role pulls the hub image"
  }

  assert {
    condition     = alltrue([for k, r in module.site_ci_plan : contains(keys(r.policy_arns), "ecr/pull-2")]) && alltrue([for k, r in module.site_ci_preview : contains(keys(r.policy_arns), "ecr/pull-2")]) && alltrue([for k, r in module.site_ci_apply : contains(keys(r.policy_arns), "ecr/pull-2")])
    error_message = "every site role pulls the hub image through its second ECR policy"
  }

  assert {
    condition     = contains(keys(module.infra_ci_apply.policy_arns), "ecr/push-2") && contains(keys(module.infra_ci_apply.policy_arns), "ecr/pull-2")
    error_message = "the infra apply role pushes and pulls the hub image"
  }
}

run "a_hub_keeps_every_role_within_ten_policies" {
  state_key = "a_hub_keeps_every_role_within_ten_policies"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  # IAM's default quota: 10 managed policies attached to a role. The infra apply
  # role goes from six to nine with a hub, so it takes no private-site policy
  # (no_private_site_no_pool_and_no_room); every other role gains exactly one (ecr/pull, or ecr/pull-2 on a site role).
  assert {
    condition = alltrue([
      for keys in concat(
        [keys(module.infra_ci_plan.policy_arns), keys(module.infra_ci_apply.policy_arns)],
        [keys(module.data_access_ci_plan.policy_arns), keys(module.data_access_ci_apply.policy_arns)],
        [for r in module.monitoring_ci_plan : keys(r.policy_arns)],
        [for r in module.monitoring_ci_apply : keys(r.policy_arns)],
        [for k, r in module.bot_ci_plan : keys(r.policy_arns)],
        [for k, r in module.bot_ci_apply : keys(r.policy_arns)],
        [for k, r in module.bot_ci_release : keys(r.policy_arns)],
        [for k, r in module.bot_ci_task : keys(r.policy_arns)],
        [for k, r in module.databricks_ci_plan : keys(r.policy_arns)],
        [for k, r in module.databricks_ci_apply : keys(r.policy_arns)],
        [for k, r in module.site_ci_plan : keys(r.policy_arns)],
        [for k, r in module.site_ci_preview : keys(r.policy_arns)],
        [for k, r in module.site_ci_apply : keys(r.policy_arns)],
        [for k, r in module.private_site_ci_sync : keys(r.policy_arns)],
      ) : length(keys) <= 10
    ])
    error_message = "a role may attach at most 10 managed policies (IAM's default quota)"
  }
}

run "the_release_role_may_log_in_to_ecr_public" {
  state_key = "the_release_role_may_log_in_to_ecr_public"
  command   = plan

  # A hub release's image job builds as the infra apply role, and logs in to ECR
  # Public with it first, so the build pulls its Jaws base logged in: ECR Public
  # limits anonymous pulls by the address GitHub's runners share (ruling 15). A
  # pull request's candidate builds with no credentials, so no other role needs it.
  assert {
    condition     = contains(keys(module.infra_ci_apply.policy_arns), "ecr-public/pull")
    error_message = "the infra apply role, which builds a hub's release image, may log in to ECR Public"
  }

  assert {
    condition = alltrue([
      for keys in concat(
        [keys(module.infra_ci_plan.policy_arns)],
        [keys(module.data_access_ci_plan.policy_arns), keys(module.data_access_ci_apply.policy_arns)],
        [for r in module.monitoring_ci_plan : keys(r.policy_arns)],
        [for r in module.monitoring_ci_apply : keys(r.policy_arns)],
        [for k, r in module.bot_ci_plan : keys(r.policy_arns)],
        [for k, r in module.bot_ci_apply : keys(r.policy_arns)],
        [for k, r in module.bot_ci_release : keys(r.policy_arns)],
        [for k, r in module.bot_ci_task : keys(r.policy_arns)],
        [for k, r in module.databricks_ci_plan : keys(r.policy_arns)],
        [for k, r in module.databricks_ci_apply : keys(r.policy_arns)],
        [for k, r in module.site_ci_plan : keys(r.policy_arns)],
        [for k, r in module.site_ci_preview : keys(r.policy_arns)],
        [for k, r in module.site_ci_apply : keys(r.policy_arns)],
      ) : !contains(keys, "ecr-public/pull")
    ])
    error_message = "no role but the infra apply role may log in to ECR Public"
  }
}

run "refuses_a_hub_image_outside_the_name_root" {
  state_key = "refuses_a_hub_image_outside_the_name_root"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub-image-outside-the-name-root.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/platform"
    }
  }

  expect_failures = [data.aws_iam_openid_connect_provider.github]
}

run "refuses_a_hub_image_named_like_the_cli_image" {
  state_key = "refuses_a_hub_image_named_like_the_cli_image"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub-image-is-the-cli-image.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-cli"
    }
  }

  expect_failures = [data.aws_iam_openid_connect_provider.github]
}

run "refuses_a_hub_image_named_like_a_project_repository" {
  state_key = "refuses_a_hub_image_named_like_a_project_repository"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub-image-is-a-project-repository.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-braveheart-bot"
    }
  }

  expect_failures = [data.aws_iam_openid_connect_provider.github]
}

run "takes_its_identity_from_the_configuration" {
  state_key = "takes_its_identity_from_the_configuration"
  command   = plan

  # context.managed_by is a value no code spells.
  variables {
    config_path = "tests/fixtures/relabelled.yaml"
  }

  assert {
    condition     = module.context.tags["ManagedBy"] == "jaws-relabelled" && module.context.tags["Organization"] == "Example-Platform"
    error_message = "the ManagedBy tag is config/tool.yaml's context.managed_by, as the CLI stamps it on every stack it renders"
  }

  assert {
    condition     = module.context.tags["Repository"] == "Example-Org/platform" && module.context.tags["Owner"] == "example-owner"
    error_message = "the Repository tag is the first of platform.repositories, and Owner is context.owner"
  }

  assert {
    condition     = local.zone_name == "example.com" && local.zone_comment == "jaws: zone owned by Example-Org/platform; records owned by project repos"
    error_message = "the zone is dns.zone, and its comment names the platform's own repository"
  }

  assert {
    condition     = jsonencode(local.txt_records) == jsonencode({ "_example-challenge" = ["example-token"] })
    error_message = "the zone's own TXT records are dns.txt_records"
  }
}

run "an_account_without_task_runners_has_no_spot_role" {
  state_key = "an_account_without_task_runners_has_no_spot_role"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-task-runners.yaml"
  }

  assert {
    condition     = !local.hosts_task_runners && length(module.spot_service_linked_role) == 0 && jsonencode(local.infra_ci.foundation.service_linked_role_services) == jsonencode(["replicator.lambda.amazonaws.com", "logger.cloudfront.amazonaws.com"])
    error_message = "with no task runner the foundation neither owns nor grants anything on the EC2 Spot service-linked role, and still grants Lambda@Edge's"
  }
}

# The person check (spec: identity center access): the state bucket's policy exempts only the owners'
# sessions of the admin role.
run "state_bucket_exempts_only_owner_sessions" {
  state_key = "state_bucket_exempts_only_owner_sessions"
  command   = plan

  # The policy names every CI role, whose ARNs a mocked plan leaves unknown.
  override_module {
    target  = module.infra_ci_plan
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-0" }
  }

  override_module {
    target  = module.infra_ci_apply
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-1" }
  }

  override_module {
    target  = module.data_access_ci_plan
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-2" }
  }

  override_module {
    target  = module.data_access_ci_apply
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-3" }
  }

  override_module {
    target  = module.monitoring_ci_plan[0]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-4" }
  }

  override_module {
    target  = module.monitoring_ci_apply[0]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-5" }
  }

  override_module {
    target  = module.site_ci_plan["main-site"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-6" }
  }

  override_module {
    target  = module.site_ci_apply["main-site"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-7" }
  }

  override_module {
    target  = module.site_ci_plan["cs-survival-guide"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-8" }
  }

  override_module {
    target  = module.site_ci_apply["cs-survival-guide"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-9" }
  }

  override_module {
    target  = module.site_ci_plan["guitar-knowledge-base"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-10" }
  }

  override_module {
    target  = module.site_ci_apply["guitar-knowledge-base"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-11" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-12" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-13" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart-bot"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-14" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart-bot"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-15" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart-selfplay"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-16" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart-selfplay"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-17" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart-trainer"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-18" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart-trainer"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-19" }
  }

  override_module {
    target  = module.bot_ci_plan["pi-benchmarks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-20" }
  }

  override_module {
    target  = module.bot_ci_apply["pi-benchmarks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-21" }
  }

  override_module {
    target  = module.bot_ci_plan["pi-prover"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-22" }
  }

  override_module {
    target  = module.bot_ci_apply["pi-prover"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-23" }
  }

  override_module {
    target  = module.bot_ci_plan["prog-strength-archive"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-24" }
  }

  override_module {
    target  = module.bot_ci_apply["prog-strength-archive"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-25" }
  }

  override_module {
    target  = module.databricks_ci_plan["braveheart-databricks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-26" }
  }

  override_module {
    target  = module.databricks_ci_apply["braveheart-databricks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-27" }
  }

  override_resource {
    target          = module.state_bucket.aws_s3_bucket.this
    override_during = plan
    values = {
      id  = "jaws-terraform-state-222222222222"
      arn = "arn:aws:s3:::jaws-terraform-state-222222222222"
    }
  }

  assert {
    condition = (
      jsonencode(local.owner_sessions) == jsonencode({ (local.account.aws.admin_role_arn) = ["owner-one"] })
      && local.account.aws.admin_role_arn == "arn:aws:iam::222222222222:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"
    )
    error_message = "the admin role's sessions are limited to the configured owners"
  }

  assert {
    condition = anytrue([
      for s in jsondecode(module.state_bucket.policy).Statement : s.Sid == "DenyOtherSessionsOf0"
      && s.Condition.ArnEquals["aws:PrincipalArn"] == local.account.aws.admin_role_arn
      && s.Condition.StringNotLike["aws:userid"] == ["*:owner-one"]
    ])
    error_message = "the state bucket denies every session of the admin role except the owner's"
  }
}

run "no_access_no_person_check" {
  state_key = "no_access_no_person_check"
  command   = plan

  # The policy names every CI role, whose ARNs a mocked plan leaves unknown.
  override_module {
    target  = module.infra_ci_plan
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-0" }
  }

  override_module {
    target  = module.infra_ci_apply
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-1" }
  }

  override_module {
    target  = module.data_access_ci_plan
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-2" }
  }

  override_module {
    target  = module.data_access_ci_apply
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-3" }
  }

  override_module {
    target  = module.monitoring_ci_plan[0]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-4" }
  }

  override_module {
    target  = module.monitoring_ci_apply[0]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-5" }
  }

  override_module {
    target  = module.site_ci_plan["main-site"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-6" }
  }

  override_module {
    target  = module.site_ci_apply["main-site"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-7" }
  }

  override_module {
    target  = module.site_ci_plan["cs-survival-guide"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-8" }
  }

  override_module {
    target  = module.site_ci_apply["cs-survival-guide"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-9" }
  }

  override_module {
    target  = module.site_ci_plan["guitar-knowledge-base"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-10" }
  }

  override_module {
    target  = module.site_ci_apply["guitar-knowledge-base"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-11" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-12" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-13" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart-bot"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-14" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart-bot"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-15" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart-selfplay"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-16" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart-selfplay"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-17" }
  }

  override_module {
    target  = module.bot_ci_plan["braveheart-trainer"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-18" }
  }

  override_module {
    target  = module.bot_ci_apply["braveheart-trainer"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-19" }
  }

  override_module {
    target  = module.bot_ci_plan["pi-benchmarks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-20" }
  }

  override_module {
    target  = module.bot_ci_apply["pi-benchmarks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-21" }
  }

  override_module {
    target  = module.bot_ci_plan["pi-prover"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-22" }
  }

  override_module {
    target  = module.bot_ci_apply["pi-prover"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-23" }
  }

  override_module {
    target  = module.bot_ci_plan["prog-strength-archive"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-24" }
  }

  override_module {
    target  = module.bot_ci_apply["prog-strength-archive"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-25" }
  }

  override_module {
    target  = module.databricks_ci_plan["braveheart-databricks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-26" }
  }

  override_module {
    target  = module.databricks_ci_apply["braveheart-databricks"]
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-ci-27" }
  }

  override_resource {
    target          = module.state_bucket.aws_s3_bucket.this
    override_during = plan
    values = {
      id  = "jaws-terraform-state-222222222222"
      arn = "arn:aws:s3:::jaws-terraform-state-222222222222"
    }
  }

  variables {
    config_path = "tests/fixtures/no-access.yaml"
  }

  assert {
    condition     = length(local.owner_sessions) == 0
    error_message = "without aws.access there are no owner sessions"
  }

  assert {
    condition     = !anytrue([for s in jsondecode(module.state_bucket.policy).Statement : startswith(s.Sid, "DenyOtherSessionsOf")])
    error_message = "without aws.access the state bucket has no person check"
  }
}

# The host is created by the first apply, and the tool configuration (config/) names its URL only
# afterwards: until then the check says so on every plan, and no dataset is
# onboarded, because their provider is configured from that URL.
run "databricks_starts_with_the_host" {
  state_key = "databricks_starts_with_the_host"
  command   = plan

  variables {
    config_path = "tests/fixtures/awaiting-host.yaml"
  }

  expect_failures = [check.shared_host_url]

  assert {
    condition     = length(module.databricks_shared_host) == 1 && length(local.onboarded_datasets) == 0 && length(module.producer_catalog) == 0 && length(module.databricks_dataset) == 0
    error_message = "before the host's URL is recorded, the host exists and no dataset is onboarded"
  }
}

run "rejects_another_accounts_credentials" {
  state_key = "rejects_another_accounts_credentials"
  command   = plan

  override_data {
    target = data.aws_caller_identity.current
    values = {
      account_id = "111111111111"
    }
  }

  expect_failures = [data.aws_caller_identity.current]
}

run "rejects_an_admin_role_of_another_account" {
  state_key = "rejects_an_admin_role_of_another_account"
  command   = plan

  variables {
    config_path = "tests/fixtures/foreign-admin.yaml"
  }

  expect_failures = [data.aws_caller_identity.current]
}

# --------------------------------------------------- the monitoring platform
# config/monitoring.yaml: the billing bucket, the Databricks billing job, and
# the monitoring stack's roles and state (monitoring.tf). The stack itself is
# monitoring/'s; the AWS export is the platform owner's, in its hub.

run "a_grouped_registry_builds_in_its_primary_account" {
  state_key = "a_grouped_registry_builds_in_its_primary_account"
  command   = plan

  # aws.organizations: the same accounts under Example-Org, primary Example-Org/production.
  variables {
    config_path = "tests/fixtures/grouped-registry.yaml"
  }

  assert {
    condition     = local.account_id == "222222222222" && local.state_bucket_name == "jaws-terraform-state-222222222222"
    error_message = "a grouped registry builds in its primary account, Example-Org/production (222222222222)"
  }

  assert {
    condition     = local.bucket_admin_principal_arns[0] == "arn:aws:iam::222222222222:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"
    error_message = "the break-glass principal is the grouped primary account's admin_role_arn"
  }

  assert {
    condition     = jsonencode(local.billing_bucket.aws_export_source_account_ids) == jsonencode(["111111111111"])
    error_message = "the management account of a grouped registry, Example-Org/management, is the payer whose export may deliver"
  }
}

run "the_billing_bucket_takes_the_organizations_export" {
  state_key = "the_billing_bucket_takes_the_organizations_export"
  command   = plan

  assert {
    condition     = length(module.billing_bucket) == 1 && module.billing_bucket[0].arn == "arn:aws:s3:::jaws-billing-222222222222"
    error_message = "the billing bucket is monitoring.cost.bucket, jaws-billing-222222222222"
  }

  assert {
    condition     = jsonencode(local.billing_bucket.aws_export_source_account_ids) == jsonencode(["111111111111"])
    error_message = "only the management account's exports (config/aws.yaml, type management) may deliver: the payer's export covers every account"
  }

  assert {
    condition     = local.billing_bucket.protect_raw == false
    error_message = "protect_raw is monitoring.cost.protect_raw: off until the first deliveries are checked"
  }
}

run "databricks_billing_is_exported_from_the_shared_host" {
  state_key = "databricks_billing_is_exported_from_the_shared_host"
  command   = plan

  assert {
    condition     = length(module.databricks_billing_export) == 1
    error_message = "with monitoring.cost.databricks and Databricks enabled and recorded, the foundation runs the billing job on the shared host"
  }

  assert {
    condition     = module.databricks_billing_export[0].role_arn == "arn:aws:iam::222222222222:role/jaws-databricks-billing-export" && module.databricks_billing_export[0].prefix == "raw/provider=databricks/source=system-tables"
    error_message = "the job writes as jaws-databricks-billing-export, under the Databricks source prefix the normalizer reads"
  }
}

run "the_monitoring_roles_get_the_monitoring_and_compute_leaves" {
  state_key = "the_monitoring_roles_get_the_monitoring_and_compute_leaves"
  command   = plan

  assert {
    condition     = module.monitoring_ci_plan[0].role_name == "jaws-monitoring-ci-plan" && module.monitoring_ci_apply[0].role_name == "jaws-monitoring-ci-apply"
    error_message = "the stack's roles are jaws-monitoring-ci-plan and jaws-monitoring-ci-apply, for the jaws-monitoring stack"
  }

  assert {
    condition     = toset(keys(module.monitoring_ci_plan[0].policy_arns)) == toset(["tfstate/read", "monitoring/read", "compute/read"])
    error_message = "the plan role reads its state, the stack (monitoring/read) and its VPC (compute/read), nothing more"
  }

  assert {
    condition = toset(keys(module.monitoring_ci_apply[0].policy_arns)) == toset([
      "tfstate/write", "monitoring/read", "monitoring/node", "monitoring/config", "monitoring/functions", "monitoring/backup",
      "monitoring/off-hours-page", "compute/read", "compute/manage",
    ])
    error_message = "the apply role holds every monitoring/* leaf, and compute/* for the stack's own VPC (spec 6.5)"
  }

  # IAM's default quota: 10 managed policies attached to a role.
  assert {
    condition     = length(module.monitoring_ci_apply[0].policy_arns) <= 10 && length(module.monitoring_ci_plan[0].policy_arns) <= 10
    error_message = "a role may attach at most 10 managed policies (IAM's default quota)"
  }
}

run "the_monitoring_roles_reach_the_grafana_record_and_the_pages_validation_record" {
  state_key = "the_monitoring_roles_reach_the_grafana_record_and_the_pages_validation_record"
  command   = plan

  override_module {
    target = module.zone
    outputs = {
      zone_id = "Z0000000000EXAMPLE"
      arn     = "arn:aws:route53:::hostedzone/Z0000000000EXAMPLE"
    }
  }

  assert {
    condition     = local.monitoring_ci.monitoring == { zone_id = "Z0000000000EXAMPLE", domain = "grafana.example.com" }
    error_message = "the roles' record is monitoring.domain in the foundation's zone, given together as the catalog requires"
  }

  assert {
    condition     = contains(keys(module.monitoring_ci_apply[0].policy_arns), "monitoring/off-hours-page") && !contains(keys(module.monitoring_ci_plan[0].policy_arns), "monitoring/off-hours-page")
    error_message = "the Grafana A record is the plan role's reach; the apply role adds the page's certificate validation CNAME through monitoring/off-hours-page"
  }
}

run "a_private_node_has_no_off_hours_page_permissions" {
  state_key = "a_private_node_has_no_off_hours_page_permissions"
  command   = plan

  variables {
    config_path = "tests/fixtures/private-node.yaml"
  }

  assert {
    condition     = local.monitoring_ci.monitoring == null
    error_message = "without monitoring.domain the roles are given no record"
  }

  assert {
    condition     = length(module.monitoring_ci_apply) == 1 && !contains(keys(module.monitoring_ci_apply[0].policy_arns), "monitoring/off-hours-page")
    error_message = "a private node's apply role has no off-hours page policy: the catalog refuses it without the zone and domain"
  }
}

# The node's Caddy gets its certificate for monitoring.domain from Let's
# Encrypt, which honours the zone's apex CAA record (RFC 8659 climbs to it).
run "lets_encrypt_may_issue_the_monitoring_nodes_certificate" {
  state_key = "lets_encrypt_may_issue_the_monitoring_nodes_certificate"
  command   = plan

  assert {
    condition     = jsonencode(local.caa_issuers) == jsonencode(["amazon.com", "amazontrust.com", "awstrust.com", "amazonaws.com", "letsencrypt.org"])
    error_message = "with monitoring.domain the zone's CAA allows ACM's four Amazon issuers and letsencrypt.org, nothing else"
  }
}

run "the_monitoring_stack_reaches_its_state" {
  state_key = "the_monitoring_stack_reaches_its_state"
  command   = plan

  override_module {
    target = module.monitoring_ci_plan
    outputs = {
      role_arn = "arn:aws:iam::222222222222:role/jaws-monitoring-ci-plan"
    }
  }

  override_module {
    target = module.monitoring_ci_apply
    outputs = {
      role_arn = "arn:aws:iam::222222222222:role/jaws-monitoring-ci-apply"
    }
  }

  assert {
    condition = jsonencode(try(local.state_prefix_access["project=monitoring/env=prod/monitoring-prod.tfstate"], null)) == jsonencode({
      read  = ["arn:aws:iam::222222222222:role/jaws-monitoring-ci-plan"]
      write = ["arn:aws:iam::222222222222:role/jaws-monitoring-ci-apply"]
    })
    error_message = "the state bucket policy lists monitoring/'s key (the one jaws platform writes into its backend), readable by its plan role and writable by its apply role"
  }

  assert {
    condition     = !anytrue([for key in keys(local.state_prefix_access) : strcontains(key, "billing-export")])
    error_message = "no state prefix names billing-export/, the owner's root"
  }
}

run "nothing_of_the_platform_without_its_section" {
  state_key = "nothing_of_the_platform_without_its_section"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-monitoring.yaml"
  }

  assert {
    condition     = length(module.billing_bucket) == 0 && length(module.databricks_billing_export) == 0
    error_message = "without config/monitoring.yaml's monitoring section there is no billing bucket and no billing job"
  }

  assert {
    condition     = length(module.monitoring_ci_plan) == 0 && length(module.monitoring_ci_apply) == 0
    error_message = "without the section there are no monitoring roles"
  }

  assert {
    condition     = !anytrue([for key in keys(local.state_prefix_access) : startswith(key, "project=monitoring/")])
    error_message = "without the section no state prefix is the monitoring stack's"
  }

  assert {
    condition     = jsonencode(local.caa_issuers) == jsonencode(["amazon.com", "amazontrust.com", "awstrust.com", "amazonaws.com"])
    error_message = "without the section (no node, no monitoring.domain) the zone's CAA allows only ACM's four Amazon issuers"
  }
}

# Organizational email (config/email.yaml): the domain's mail records go into
# the zone through hosted-zone, and the section builds two roles.
run "the_zone_publishes_the_email_records" {
  state_key = "the_zone_publishes_the_email_records"
  command   = plan

  assert {
    condition = jsonencode(local.email_mx_records) == jsonencode({ "@" = [
      { priority = 10, host = "mx.zoho.com" },
      { priority = 20, host = "mx2.zoho.com" },
      { priority = 50, host = "mx3.zoho.com" },
    ] })
    error_message = "the apex MX records are Zoho's US mail exchangers, with their priorities"
  }

  assert {
    condition = jsonencode(local.zone_txt_records["@"]) == jsonencode([
      "example-site-verification=example-apex-token",
      "v=spf1 include:zohomail.com ~all",
      "zoho-verification=zb00000000.zmverify.zoho.com",
    ])
    error_message = "the apex is one TXT record set: dns.txt_records[\"@\"], then the SPF value, then Zoho's verification value"
  }

  assert {
    condition     = jsonencode(local.zone_txt_records["mail1._domainkey"]) == jsonencode([join("", ["v=DKIM1; k=rsa; p=", join("", [for i in range(392) : "A"])])])
    error_message = "each DKIM selector is published whole at <selector>._domainkey; hosted-zone splits it"
  }

  assert {
    condition     = jsonencode(local.zone_txt_records["_dmarc"]) == jsonencode(["v=DMARC1; p=none; rua=mailto:admin@example.com"])
    error_message = "_dmarc carries the policy and the reports address on the domain"
  }

  assert {
    condition     = local.zone_txt_records["_example-challenge-1"] == local.txt_records["_example-challenge-1"] && length(local.zone_txt_records) == length(local.txt_records) + 2
    error_message = "the zone owner's other TXT records are kept, and email adds only _dmarc and its selectors"
  }

  assert {
    condition     = jsonencode(local.zone_mx_records) == jsonencode(local.email_mx_records)
    error_message = "the zone's MX records are email's"
  }
}

run "a_verification_value_in_the_apex_is_published_once" {
  state_key = "a_verification_value_in_the_apex_is_published_once"
  command   = plan

  variables {
    config_path = "tests/fixtures/email-duplicate-apex.yaml"
  }

  assert {
    condition = jsonencode(local.zone_txt_records["@"]) == jsonencode([
      "example-site-verification=example-apex-token",
      "zoho-verification=zb00000000.zmverify.zoho.com",
      "v=spf1 include:zohomail.com ~all",
    ])
    error_message = "the apex is a set: a value the zone owner and email both name is kept once"
  }
}

run "an_spf_include_comes_before_all" {
  state_key = "an_spf_include_comes_before_all"
  command   = plan

  variables {
    config_path = "tests/fixtures/email-senders.yaml"
  }

  assert {
    condition     = local.zone_txt_records["@"][1] == "v=spf1 include:zohomail.com include:mail.example.net ~all"
    error_message = "each spf.include follows the provider's include, before ~all"
  }

  assert {
    condition     = jsonencode(local.zone_txt_records["_dmarc"]) == jsonencode(["v=DMARC1; p=quarantine"])
    error_message = "without dmarc.reports, _dmarc carries the policy alone"
  }
}

run "the_email_roles_read_and_manage_its_credentials" {
  state_key = "the_email_roles_read_and_manage_its_credentials"
  command   = plan

  assert {
    condition     = module.email_ci_plan[0].role_name == "jaws-email-ci-plan" && module.email_ci_apply[0].role_name == "jaws-email-ci-apply"
    error_message = "the roles are <name_root>-email-ci-plan and <name_root>-email-ci-apply"
  }

  assert {
    condition     = toset(keys(module.email_ci_plan[0].policy_arns)) == toset(["email/read"]) && toset(keys(module.email_ci_apply[0].policy_arns)) == toset(["email/manage"])
    error_message = "the plan role reads the read credential and the apply role the write credential, nothing more (no state: the email commands keep none)"
  }

  assert {
    condition = local.email_ci.credentials == {
      read_parameter_arn  = "arn:aws:ssm:us-east-1:222222222222:parameter/jaws/email/credentials/read"
      write_parameter_arn = "arn:aws:ssm:us-east-1:222222222222:parameter/jaws/email/credentials/write"
    }
    error_message = "the credentials are /<name_root>/email/credentials/read and /write in the account, in us-east-1"
  }

  assert {
    condition = jsondecode(module.email_ci_plan[0].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:pull_request",
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:ref:refs/heads/main",
    ]
    error_message = "the plan role trusts the platform's pull requests"
  }

  assert {
    condition = jsondecode(module.email_ci_apply[0].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:environment:prod",
      "repo:${split("/", local.platform_repository.repository)[0]}@${local.platform_repository.owner_id}/${split("/", local.platform_repository.repository)[1]}@${local.platform_repository.repository_id}:environment:prod-rollout",
    ]
    error_message = "the apply role trusts the platform's prod and prod-rollout environments only"
  }
}

run "a_hub_s_email_roles_pull_its_image" {
  state_key = "a_hub_s_email_roles_pull_its_image"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition     = toset(keys(module.email_ci_plan[0].policy_arns)) == toset(["email/read", "ecr/pull"])
    error_message = "with a hub the plan role holds email/read and the hub image pull, nothing more"
  }

  assert {
    condition     = toset(keys(module.email_ci_apply[0].policy_arns)) == toset(["email/manage", "ecr/pull"])
    error_message = "with a hub the apply role holds email/manage and the hub image pull, nothing more"
  }

  assert {
    condition     = contains(jsondecode(module.email_ci_apply[0].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], "repo:Example-Hub@10000099/platform@20000099:environment:prod")
    error_message = "the apply role trusts the hub's prod environment"
  }
}

run "no_email_without_its_section" {
  state_key = "no_email_without_its_section"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-email.yaml"
  }

  assert {
    condition     = length(local.zone_mx_records) == 0 && jsonencode(local.zone_txt_records) == jsonencode(local.txt_records)
    error_message = "without config/email.yaml's email section the zone has no MX records and only dns.txt_records"
  }

  assert {
    condition     = length(module.email_ci_plan) == 0 && length(module.email_ci_apply) == 0
    error_message = "without the section there are no email roles"
  }
}

run "databricks_billing_waits_for_the_host" {
  state_key = "databricks_billing_waits_for_the_host"
  command   = plan

  variables {
    config_path = "tests/fixtures/awaiting-host.yaml"
  }

  expect_failures = [check.shared_host_url]

  assert {
    condition     = length(module.databricks_billing_export) == 0 && length(module.billing_bucket) == 1
    error_message = "the billing job is created through the shared host, so it waits for its URL as the datasets do; the bucket does not"
  }
}

# `task run` and `task sweep` write each run's records to the billing bucket
# (jaws.run_records), with the project's task role: task/records lets it put
# objects under its own project's prefix and nothing else in the bucket.
run "each_task_role_writes_only_its_own_run_records" {
  state_key = "each_task_role_writes_only_its_own_run_records"
  command   = plan

  assert {
    condition     = length(module.bot_ci_task) > 0 && alltrue([for key, role in module.bot_ci_task : toset(keys(role.policy_arns)) == toset(["task/launch", "task/records"])])
    error_message = "every task role launches its tasks and writes their records, nothing more"
  }

  assert {
    condition     = toset(keys(local.task_records)) == toset(keys(module.bot_ci_task))
    error_message = "every task role has its records prefix"
  }

  assert {
    condition = local.task_records["braveheart-trainer"] == {
      bucket = "jaws-billing-222222222222"
      prefix = "raw/provider=jaws/source=task-runs/project=braveheart-trainer"
    }
    error_message = "a project's task role writes only under raw/provider=jaws/source=task-runs/project=<project>/ in the billing bucket"
  }
}

run "no_task_records_without_the_billing_bucket" {
  state_key = "no_task_records_without_the_billing_bucket"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-monitoring.yaml"
  }

  assert {
    condition     = length(local.task_records) == 0 && alltrue([for key, role in module.bot_ci_task : toset(keys(role.policy_arns)) == toset(["task/launch"])])
    error_message = "without the billing bucket the task roles only launch"
  }
}

run "stops_without_a_configuration" {
  state_key = "stops_without_a_configuration"
  command   = plan

  variables {
    config_path = null
  }

  expect_failures = [var.config_path]
}

run "the_datasets_are_beside_a_configuration_given_elsewhere" {
  state_key = "the_datasets_are_beside_a_configuration_given_elsewhere"
  command   = plan

  variables {
    config_path   = "tests/fixtures/awaiting-host.yaml"
    datasets_path = null
  }

  # No dataset is onboarded before the host's URL is recorded, so the missing registry stops nothing.
  expect_failures = [check.shared_host_url]

  assert {
    condition     = local.datasets_path == "tests/fixtures/datasets"
    error_message = "config_path is where a caller's JAWS_CONFIG points, and the registry is the datasets/ beside it (jaws.access.infra_root)"
  }
}

run "a_configuration_directory_may_end_in_a_slash" {
  state_key = "a_configuration_directory_may_end_in_a_slash"
  command   = plan

  variables {
    config_path   = "../tests/fixtures/platform/"
    datasets_path = null
  }

  assert {
    condition     = local.datasets_path == "../tests/fixtures/datasets"
    error_message = "a trailing slash on config_path must not make the registry the config directory itself"
  }
}

run "stops_without_the_datasets_registry" {
  state_key = "stops_without_the_datasets_registry"
  command   = plan

  variables {
    datasets_path = "tests/fixtures/no-datasets"
  }

  expect_failures = [data.aws_caller_identity.current]
}

run "a_platform_without_the_cli_image_has_no_cli_image_repository" {
  state_key = "a_platform_without_the_cli_image_has_no_cli_image_repository"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-cli-image.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition     = length(module.sites_image) == 0 && local.image_repository_arns == tolist([local.hub_image_repository_arn])
    error_message = "without ecr.repository nothing creates the cli image's repository, and the roles' ECR policies name only the hub's"
  }

  assert {
    condition     = alltrue([for key, role in module.site_ci_plan : toset(keys(role.policy_arns)) == toset(["tfstate/read", "static-site/read", "ecr/pull"])])
    error_message = "without the cli image a site's plan role pulls only the hub's image"
  }

  assert {
    condition     = contains(keys(module.infra_ci_apply.policy_arns), "ecr/push") && contains(keys(module.infra_ci_apply.policy_arns), "ecr/pull") && !contains(keys(module.infra_ci_apply.policy_arns), "ecr/push-2") && !contains(keys(module.infra_ci_apply.policy_arns), "ecr/pull-2")
    error_message = "without the cli image the infra apply role pushes and pulls the hub's one repository"
  }
}

run "refuses_a_platform_with_no_image" {
  state_key = "refuses_a_platform_with_no_image"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-image.yaml"
  }

  expect_failures = [data.aws_iam_openid_connect_provider.github]
}

# A mirror project (type mirror) has no stack: the foundation builds its bucket
# and its two roles from the registry entry alone, and nothing else for it.
run "a_mirror_gets_its_bucket_and_two_roles" {
  state_key = "a_mirror_gets_its_bucket_and_two_roles"
  command   = plan

  assert {
    condition     = toset(keys(module.mirror_bucket)) == toset(["field-notes", "handbook"]) && toset(keys(module.mirror_ci_plan)) == toset(keys(local.mirrors)) && toset(keys(module.mirror_ci_sync)) == toset(keys(local.mirrors))
    error_message = "every registered mirror has its bucket, its plan role and its sync role"
  }

  assert {
    condition     = module.mirror_bucket["handbook"].name == "jaws-handbook-mirror" && module.mirror_bucket["field-notes"].name == "jaws-field-notes-mirror"
    error_message = "a mirror's bucket is <name_root>-<project>-mirror"
  }

  assert {
    condition     = module.mirror_ci_plan["handbook"].role_name == "jaws-handbook-ci-plan" && module.mirror_ci_sync["handbook"].role_name == "jaws-handbook-ci-sync"
    error_message = "a mirror's roles are <name_root>-<project>-ci-plan and -ci-sync"
  }
}

run "a_mirror_can_expire_old_versions" {
  state_key = "a_mirror_can_expire_old_versions"
  command   = plan

  assert {
    condition     = local.mirrors["handbook"].expire_noncurrent_days == null
    error_message = "without a mirror entry, every version is kept"
  }

  assert {
    condition     = local.mirrors["field-notes"].expire_noncurrent_days == 365
    error_message = "mirror.expire_noncurrent_days reaches the bucket"
  }
}

run "a_mirror_s_plan_role_trusts_its_own_pull_requests" {
  state_key = "a_mirror_s_plan_role_trusts_its_own_pull_requests"
  command   = plan

  assert {
    condition = jsonencode(jsondecode(module.mirror_ci_plan["handbook"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]) == jsonencode([
      "repo:example-owner@10000002/handbook@20000013:pull_request",
    ])
    error_message = "a mirror's plan role trusts its own repository's pull requests, in both subject forms, and nothing else"
  }
}

run "a_mirror_s_roles_hold_only_the_mirror_policies" {
  state_key = "a_mirror_s_roles_hold_only_the_mirror_policies"
  command   = plan

  assert {
    condition     = jsonencode(keys(module.mirror_ci_plan["handbook"].policy_arns)) == jsonencode(["mirror/read"])
    error_message = "the plan role lists the bucket and holds nothing else"
  }

  assert {
    condition     = jsonencode(keys(module.mirror_ci_sync["handbook"].policy_arns)) == jsonencode(["mirror/sync"])
    error_message = "the sync role writes the bucket's current objects and holds nothing else"
  }
}

# With a hub, a mirror's jobs run the hub's image, so its roles pull it. The hub
# itself never assumes them: it reads no mirror project's repository.
run "with_a_hub_a_mirror_s_roles_pull_its_image_and_still_trust_only_the_project" {
  state_key = "with_a_hub_a_mirror_s_roles_pull_its_image_and_still_trust_only_the_project"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition     = jsonencode(keys(module.mirror_ci_plan["handbook"].policy_arns)) == jsonencode(["ecr/pull", "mirror/read"]) && jsonencode(keys(module.mirror_ci_sync["handbook"].policy_arns)) == jsonencode(["ecr/pull", "mirror/sync"])
    error_message = "each mirror role adds the hub image's pull grant, and nothing else"
  }

  assert {
    condition     = length(jsondecode(module.mirror_ci_plan["handbook"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"]) == 1
    error_message = "the hub's repository is never trusted by a mirror's plan role"
  }
}

run "a_mirror_has_no_stack_of_its_own" {
  state_key = "a_mirror_has_no_stack_of_its_own"
  command   = plan

  assert {
    condition     = length(setintersection(keys(local.mirrors), concat(keys(local.projects), keys(local.bots), keys(local.databricks_projects)))) == 0
    error_message = "a mirror is no site, bot, research or Databricks project: it gets no apply role and no state prefix"
  }
}

# A repository that still issues GitHub's name subject form keeps it where the
# configuration says so (trust_name_subject), beside the immutable form, and
# nowhere else.
run "the_name_subject_form_is_kept_only_where_the_config_says" {
  state_key = "the_name_subject_form_is_kept_only_where_the_config_says"
  command   = plan

  variables {
    config_path = "tests/fixtures/name-subjects.yaml"
  }

  assert {
    condition = jsondecode(module.infra_ci_plan.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:Jaws-Platform/jaws:pull_request",
      "repo:Jaws-Platform/jaws:ref:refs/heads/main",
      "repo:Jaws-Platform@${local.platform_repository.owner_id}/jaws@${local.platform_repository.repository_id}:pull_request",
      "repo:Jaws-Platform@${local.platform_repository.owner_id}/jaws@${local.platform_repository.repository_id}:ref:refs/heads/main",
      "repo:Example-Hub@10000099/platform@20000099:pull_request",
      "repo:Example-Hub@10000099/platform@20000099:ref:refs/heads/main",
    ]
    error_message = "the platform's own repository keeps its name form; the second, which does not ask, is trusted in the immutable form only"
  }

  assert {
    condition = alltrue([
      for policy in concat(
        [module.infra_ci_apply.assume_role_policy, module.data_access_ci_plan.assume_role_policy, module.data_access_ci_apply.assume_role_policy],
        [for role in module.monitoring_ci_plan : role.assume_role_policy],
        [for role in module.email_ci_apply : role.assume_role_policy],
        [for key, role in module.bot_ci_plan : role.assume_role_policy],
        [for key, role in module.databricks_ci_apply : role.assume_role_policy],
        ) : length([
          for subject in jsondecode(policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] : subject if startswith(subject, "repo:Jaws-Platform/jaws:")
          ]) > 0 && length([
          for subject in jsondecode(policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] : subject if startswith(subject, "repo:Example-Hub/platform:")
      ]) == 0
    ])
    error_message = "every role of the platform's own keeps the first repository's name form, and none the second's"
  }

  assert {
    condition = (
      jsondecode(module.site_ci_plan["main-site"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
        "repo:example-owner/site:pull_request",
        "repo:example-owner@${local.registry["main-site"].owner_id}/site@${local.registry["main-site"].repository_id}:pull_request",
      ] &&
      jsondecode(module.site_ci_apply["main-site"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
        "repo:example-owner/site:environment:prod",
        "repo:example-owner@${local.registry["main-site"].owner_id}/site@${local.registry["main-site"].repository_id}:environment:prod",
      ]
    )
    error_message = "a site that asks keeps its name form in its plan and apply roles"
  }

  assert {
    condition = jsondecode(module.site_ci_plan["cs-survival-guide"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
      "repo:example-owner@${local.registry["cs-survival-guide"].owner_id}/cs-survival-guide@${local.registry["cs-survival-guide"].repository_id}:pull_request",
    ]
    error_message = "a site that does not ask is trusted in the immutable form only"
  }

  assert {
    condition = (
      contains(jsondecode(module.mirror_ci_plan["handbook"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"], "repo:example-owner/handbook:pull_request") &&
      jsondecode(module.mirror_ci_plan["field-notes"].assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] == [
        "repo:example-owner@${local.registry["field-notes"].owner_id}/field-notes@${local.registry["field-notes"].repository_id}:pull_request",
      ]
    )
    error_message = "a mirror that asks keeps its name form in its plan role; one that does not, has none"
  }
}

# ------------------------------------------------- private sites: the platform's
# The platform's roles take private-site/read and private-site/manage, and the
# apply role Lambda@Edge's service-linked roles, whenever the infra apply role
# has room for two more managed policies, with or without a private site. A
# private site where it has none stops the plan. With a private site, the
# foundation builds one user pool for the platform (sign-in.tf).

# The neutral platform: no hub, the old CLI image, and one private site.
run "the_platform_s_roles_may_build_private_sites" {
  state_key = "the_platform_s_roles_may_build_private_sites"
  command   = plan

  assert {
    condition     = contains(keys(module.infra_ci_plan.policy_arns), "private-site/read") && !contains(keys(module.infra_ci_plan.policy_arns), "private-site/manage")
    error_message = "the infra plan role reads the private sites, and manages none"
  }

  assert {
    condition     = contains(keys(module.infra_ci_apply.policy_arns), "private-site/read") && contains(keys(module.infra_ci_apply.policy_arns), "private-site/manage")
    error_message = "the infra apply role reads and manages the private sites"
  }

  assert {
    condition     = contains(local.infra_ci.foundation.service_linked_role_services, "replicator.lambda.amazonaws.com") && contains(local.infra_ci.foundation.service_linked_role_services, "logger.cloudfront.amazonaws.com")
    error_message = "the infra apply role may create Lambda@Edge's service-linked roles, which CloudFront creates as the caller when a distribution first takes an edge function"
  }

  assert {
    condition     = local.infra_apply_policy_count == 6 && length(module.infra_ci_apply.policy_arns) == local.infra_apply_policy_count + 2 && length(module.infra_ci_apply.policy_arns) <= 10
    error_message = "without a hub, beside the old CLI image, the apply role holds its six and the two grants: eight, within IAM's ten"
  }

  assert {
    condition     = local.infra_apply_policy_count == 5 + length(local.image_repository_arns) * (local.hub == null ? 1 : 2)
    error_message = "the count takes one ecr/push per image repository the apply role pushes (ecr.tf)"
  }
}

run "the_sign_in_pool" {
  state_key = "the_sign_in_pool"
  command   = plan

  assert {
    condition     = length(module.sign_in_pool) == 1 && module.sign_in_pool[0].sign_in_domain == "sign-in.example.com"
    error_message = "the platform has one user pool, signing in at sign-in.<zone>"
  }

  assert {
    condition     = local.sign_in_users == { "owner-one" = { email = "owner@example.com" } }
    error_message = "the pool's users are the people of aws.access a private site names, with their email"
  }

  assert {
    condition     = local.sign_in_groups == { internal = ["owner-one"] }
    error_message = "each private site's group is its project key, with its sign_in.users as members"
  }

  assert {
    condition     = output.sign_in.sign_in_domain == "sign-in.example.com"
    error_message = "the output sign_in carries the pool's sign-in domain"
  }
}

# A hub beside the old CLI image: the infra apply role's nine leave no room.
run "no_private_site_no_pool_and_no_room" {
  state_key = "no_private_site_no_pool_and_no_room"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition     = length(local.private_sites) == 0 && length(module.sign_in_pool) == 0 && output.sign_in == null
    error_message = "without a private site the platform has no user pool"
  }

  assert {
    condition     = length([for key in concat(keys(module.infra_ci_plan.policy_arns), keys(module.infra_ci_apply.policy_arns)) : key if startswith(key, "private-site/")]) == 0
    error_message = "with no room on the apply role, neither infra role takes a private-site policy"
  }

  assert {
    condition     = !contains(local.infra_ci.foundation.service_linked_role_services, "replicator.lambda.amazonaws.com") && !contains(local.infra_ci.foundation.service_linked_role_services, "logger.cloudfront.amazonaws.com")
    error_message = "with no room on the apply role, it may not create Lambda@Edge's service-linked roles either"
  }

  assert {
    condition     = !local.private_site_grants && local.infra_apply_policy_count == 9 && length(module.infra_ci_apply.policy_arns) == local.infra_apply_policy_count
    error_message = "a hub beside the old CLI image leaves the apply role nine of IAM's ten managed policies"
  }

  assert {
    condition     = local.infra_apply_policy_count == 5 + length(local.image_repository_arns) * (local.hub == null ? 1 : 2)
    error_message = "the count takes an ecr/push and an ecr/pull per image repository with a hub (ecr.tf)"
  }
}

# A hub and no ecr.repository, as the owner's hub is.
run "a_hub_without_the_cli_image_has_room" {
  state_key = "a_hub_without_the_cli_image_has_room"
  command   = plan

  variables {
    config_path = "tests/fixtures/no-cli-image.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  assert {
    condition     = local.private_site_grants && length(module.sign_in_pool) == 1
    error_message = "a hub without the old CLI image has room for the grants, and builds its private site's pool"
  }

  assert {
    condition     = toset(keys(module.infra_ci_apply.policy_arns)) == toset(["tfstate/write", "foundation/read", "foundation/manage", "databricks/read", "ecr-public/pull", "ecr/push", "ecr/pull", "private-site/read", "private-site/manage"])
    error_message = "the apply role holds exactly nine of IAM's ten managed policies, the two private-site grants among them"
  }

  assert {
    condition     = toset(keys(module.infra_ci_plan.policy_arns)) == toset(["tfstate/read", "foundation/read", "databricks/read", "ecr/pull", "private-site/read"])
    error_message = "the plan role holds exactly five, private-site/read among them"
  }

  assert {
    condition     = contains(local.infra_ci.foundation.service_linked_role_services, "replicator.lambda.amazonaws.com") && contains(local.infra_ci.foundation.service_linked_role_services, "logger.cloudfront.amazonaws.com")
    error_message = "the apply role may create Lambda@Edge's service-linked roles"
  }

  assert {
    condition     = jsonencode(keys(module.private_site_ci_sync["internal"].policy_arns)) == jsonencode(["ecr/pull", "private-site/deploy"])
    error_message = "with a hub, a private site's sync role adds the hub image's pull grant, and nothing else"
  }
}

# A hub beside the old CLI image, with a private site: the plan stops, naming
# ecr.repository, rather than the apply failing mid-way with LimitExceeded.
run "refuses_a_private_site_without_room" {
  state_key = "refuses_a_private_site_without_room"
  command   = plan

  variables {
    config_path = "tests/fixtures/hub-and-cli-image-with-a-private-site.yaml"
  }

  override_module {
    target = module.hub_image
    outputs = {
      arn = "arn:aws:ecr:us-east-1:222222222222:repository/jaws-platform"
    }
  }

  expect_failures = [data.aws_caller_identity.current]
}

# ------------------------------------------------- private sites: each site
# Each private site gets the family's root module, built from its registry
# entry, and one role its repository can assume: <name_root>-<key>-ci-sync,
# from its main. Each mirror whose readers name the site grants the site's
# distribution those folders, in the mirror's bucket policy (mirrors.tf).
#
# A mocked plan leaves the root module's distribution unknown: these runs give
# it one, and the entry handbook's bucket must grant it.

run "a_private_site_gets_its_site_and_its_sync_role" {
  state_key = "a_private_site_gets_its_site_and_its_sync_role"
  command   = plan

  override_module {
    target = module.private_site["internal"]
    outputs = {
      bucket_name      = "jaws-internal"
      distribution_id  = "E1234567890ABC"
      distribution_arn = "arn:aws:cloudfront::222222222222:distribution/E1234567890ABC"
      url              = "https://internal.example.com"
      client_id        = "1example23456789"
      mirror_readers = {
        handbook = {
          distribution_arn = "arn:aws:cloudfront::222222222222:distribution/E1234567890ABC"
          prefixes         = ["documents/policies/", "documents/onboarding/"]
        }
      }
    }
  }

  assert {
    condition     = jsonencode(keys(module.private_site)) == jsonencode(["internal"]) && jsonencode(keys(module.private_site_ci_sync)) == jsonencode(["internal"])
    error_message = "the one private site has its site and its sync role"
  }

  assert {
    condition     = module.private_site_ci_sync["internal"].role_name == "jaws-internal-ci-sync" && local.private_site_sync_role_arns["internal"] == "arn:aws:iam::222222222222:role/jaws-internal-ci-sync"
    error_message = "a private site's sync role is <name_root>-<project>-ci-sync, and its bucket lets that role, by its ARN, publish it"
  }

  assert {
    condition     = jsonencode(keys(module.private_site_ci_sync["internal"].policy_arns)) == jsonencode(["private-site/deploy"])
    error_message = "without a hub, the sync role holds private-site/deploy and nothing else"
  }

  assert {
    condition = (
      output.private_sites["internal"].repository == "example-owner/internal" &&
      output.private_sites["internal"].bucket_name == "jaws-internal" &&
      output.private_sites["internal"].distribution_id == "E1234567890ABC" &&
      output.private_sites["internal"].distribution_arn == "arn:aws:cloudfront::222222222222:distribution/E1234567890ABC" &&
      output.private_sites["internal"].url == "https://internal.example.com" &&
      output.private_sites["internal"].client_id == "1example23456789"
    )
    error_message = "the output private_sites reports each site's repository, bucket, distribution, URL and app client"
  }
}

# jaws-ci's ci-sync-role (0.12.0) has no assume_role_policy output, so the
# foundation can't read the trust policy its sync roles get: jaws-ci's own test
# (ci_sync_role.tftest.hcl) pins it, ref:refs/heads/<branch> under StringEquals
# in GitHub's immutable subject form when both IDs are set. ci-sync-role takes
# no additional repository, so no hub can be trusted beside the project. This
# checks only the role's name and the locals the foundation builds its inputs
# from: the project's repository and both its IDs, and not the name form.
# Pinning the module's real arguments, branch included, is Jaws-Platform/jaws#419.
run "a_private_site_s_sync_role_is_named_and_its_locals_hold_its_repository" {
  state_key = "a_private_site_s_sync_role_is_named_and_its_locals_hold_its_repository"
  command   = plan

  assert {
    condition = (
      module.private_site_ci_sync["internal"].role_name == "jaws-internal-ci-sync" &&
      local.private_sites["internal"].repository == "example-owner/internal" &&
      local.private_sites["internal"].owner_id == "10000002" &&
      local.private_sites["internal"].repository_id == "20000015" &&
      !local.private_sites["internal"].trust_name_subject
    )
    error_message = "the sync role is named for its project, and its locals hold the project's own repository, by both its GitHub IDs, and not the name form"
  }
}

# site-bucket refuses the account's root form, which bucket_admin_principal_arns
# (state.tf) holds. With the apply role's ARN known, the real root module plans
# here, and its validation reads both admins. This checks the local the module is
# given; pinning the module's real argument is Jaws-Platform/jaws#419.
run "a_private_site_s_bucket_admins_local_holds_full_role_arns" {
  state_key = "a_private_site_s_bucket_admins_local_holds_full_role_arns"
  command   = plan

  override_module {
    target  = module.infra_ci_apply
    outputs = { role_arn = "arn:aws:iam::222222222222:role/jaws-infra-ci-apply" }
  }

  assert {
    condition = jsonencode(local.private_site_admin_principal_arns) == jsonencode([
      "arn:aws:iam::222222222222:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef",
      "arn:aws:iam::222222222222:role/jaws-infra-ci-apply",
    ])
    error_message = "a private site's bucket admins are the primary account's admin role, with its path, and the infra apply role"
  }

  assert {
    condition     = !anytrue([for arn in local.private_site_admin_principal_arns : endswith(arn, ":root")])
    error_message = "a private site's bucket admins hold no root ARN, which site-bucket refuses"
  }
}

run "a_private_site_reads_the_folders_its_mirrors_grant" {
  state_key = "a_private_site_reads_the_folders_its_mirrors_grant"
  command   = plan

  assert {
    condition = jsonencode(local.private_site_mirrors["internal"]) == jsonencode({
      handbook = {
        bucket_regional_domain_name = "jaws-handbook-mirror.s3.us-east-1.amazonaws.com"
        folders                     = ["documents/policies/", "documents/onboarding/"]
      }
    })
    error_message = "a private site serves the folders each mirror's readers grant it, from the mirror bucket's regional name, and no other mirror"
  }
}

run "a_mirror_s_readers_reach_its_bucket_policy" {
  state_key = "a_mirror_s_readers_reach_its_bucket_policy"
  command   = plan

  override_module {
    target = module.private_site["internal"]
    outputs = {
      distribution_arn = "arn:aws:cloudfront::222222222222:distribution/E1234567890ABC"
      mirror_readers = {
        handbook = {
          distribution_arn = "arn:aws:cloudfront::222222222222:distribution/E1234567890ABC"
          prefixes         = ["documents/policies/", "documents/onboarding/"]
        }
      }
    }
  }

  assert {
    condition = jsonencode(local.mirror_cloudfront_readers["handbook"]) == jsonencode([{
      distribution_arn = "arn:aws:cloudfront::222222222222:distribution/E1234567890ABC"
      prefixes         = ["documents/policies/", "documents/onboarding/"]
    }])
    error_message = "a mirror's bucket grants each reading site's distribution the site's folders, as the site's root module gives them"
  }

  assert {
    condition     = jsonencode(local.mirror_cloudfront_readers["field-notes"]) == "[]"
    error_message = "a mirror without readers grants no distribution anything"
  }
}
