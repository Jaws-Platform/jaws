# The platform's own CI roles, assumed through OIDC by GitHub Actions in the platform's hub.
#
#   jaws-infra-ci-plan   pull_request and main         tfstate/read, foundation/read, databricks/read,
#                                                                   private-site/read
#   jaws-infra-ci-apply  trusted for environment:prod  tfstate/write, foundation/read, foundation/manage, ecr/push,
#                                                                   databricks/read, ecr-public/pull,
#                                                                   private-site/read, private-site/manage
#
# (the private-site policies when the apply role has room for them, below).
#
# The apply role is also trusted for environment:prod-rollout, a hub's
# main-only environment without a reviewer, for a hub release's image and
# current jobs. The release's apply job, its one approval, and every by-hand
# workflow stay in prod.
#
# databricks/read lets both roles read the Databricks client secret, which
# the foundation's Databricks resources (databricks.tf) authenticate with.
# It does not wait for databricks.enabled: the plan of the pull request that
# flips it to true must already be able to read the secret.
#
# ecr-public/pull lets the apply role log in to ECR Public. A hub's release
# builds its image as this role, and logs in first, so the build pulls its Jaws
# base logged in: ECR Public limits anonymous pulls by source address, which
# GitHub's hosted runners share. No other role takes it.
#
# private-site/read lets both roles read the platform's private sites and its
# sign-in pool (sign-in.tf), and private-site/manage lets the apply role build
# them; with them the apply role may create Lambda@Edge's two service-linked
# roles, which CloudFront creates as the caller when a distribution first takes
# an edge function. They do not wait for a private site: the plan of the pull
# request that adds the first one must already read CloudFront's cache
# policies, and its apply already hold private-site/manage, so a hub's upgrade
# release grants them first. They go only where the apply role has room: IAM
# attaches at most ten managed policies to a role, and the apply role holds
# five, one ecr/push per image repository, and with a hub one ecr/pull per
# repository too (ecr.tf). Beside a hub, the old CLI image's repository
# (ecr.repository) leaves it nine, so it takes none of them, and a private site
# on that platform stops the plan (config.tf) rather than the apply failing
# mid-way with LimitExceeded.
#
# Each role gets its permissions as managed policies from the library's
# ci-policies catalog, built for this stack. The plan role only accepts read
# policies. The apply role is the highest-privilege identity in the setup:
# foundation/manage restricts its IAM permissions to roles and policies named
# jaws-* and allow-lists the managed policies it may attach, so it
# cannot attach an AWS-managed policy such as AdministratorAccess. It can still
# edit jaws-* roles and policies, itself included, so the prod
# environment must stay protected. The full justification is in the
# ci-policies README; a summary is in README.md.

locals {
  infra_ci = {
    # Short role-name segment (jaws-infra-ci-plan/apply).
    # Deliberately not local.context.project, which is the Project tag value;
    # changing this renames and replaces the roles.
    project = "infra"

    tfstate = {
      bucket_arn = module.state_bucket.arn
      key        = local.state_key
    }

    # service_linked_role_services: the plan role may read, and the apply role
    # create and tag (never delete), the account's EC2 Spot service-linked role,
    # which the foundation owns in every account with a task runner. Granted one
    # release before the role is managed, so that release's plans can already
    # read it. With the private-site grants, Lambda@Edge's two follow it:
    # CloudFront creates them, never the foundation.
    foundation = {
      state_bucket_arn = module.state_bucket.arn
      hosted_zone_arn  = module.zone.arn
      service_linked_role_services = concat(
        local.hosts_task_runners ? ["spot.amazonaws.com"] : [],
        local.private_site_grants ? ["replicator.lambda.amazonaws.com", "logger.cloudfront.amazonaws.com"] : [],
      )
    }

    # The platform's image repositories, which the apply role pushes to (ecr.tf).
    ecr = {
      repository_arns = local.image_repository_arns
    }

    # databricks/read: the secret, and this stack's events under project=infra/
    # (the literal is local.infra_ci.project, which cannot be referenced here).
    databricks = {
      secret_parameter_arn = local.databricks_secret_parameter_arn
      events_object_arn    = "${local.databricks_events_arn_prefix}project=infra/*"
    }

    # The private-site policies read and change only what carries the
    # platform's ManagedBy tag.
    private_site = {
      managed_by = local.account.context.managed_by
    }
  }

  # The managed policies the infra apply role holds without the private-site
  # grants: its five (tfstate/write, foundation/read, foundation/manage,
  # databricks/read and ecr-public/pull), one ecr/push per image repository,
  # and with a hub one ecr/pull per repository too. The repositories are
  # counted by name, as many as local.image_repository_arns holds: those ARNs
  # name the caller's account, and the precondition that reads this count is
  # on that account's data source (config.tf), which would make a cycle.
  infra_apply_policy_count = 5 + length(compact([local.cli_image, local.hub == null ? null : local.hub.image])) * (local.hub == null ? 1 : 2)

  # Room for private-site/read and private-site/manage within IAM's ten.
  private_site_grants = local.infra_apply_policy_count + 2 <= 10

  infra_plan_private_site  = local.private_site_grants ? ["private-site/read"] : []
  infra_apply_private_site = local.private_site_grants ? ["private-site/read", "private-site/manage"] : []
}

module "infra_ci_plan" {
  source  = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version = "0.14.0"

  project                 = local.infra_ci.project
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  # main, with no environment: a release's plan and a rollback's preview, before their
  # prod approval (docs/platform-workflows.md). Pull requests already reach this role.
  trust_main = true

  policies = concat(["tfstate/read", "foundation/read", "databricks/read"], local.hub_image_pull, local.infra_plan_private_site)

  policy_inputs = {
    tfstate      = local.infra_ci.tfstate
    foundation   = local.infra_ci.foundation
    databricks   = local.infra_ci.databricks
    ecr          = local.hub_image_ecr
    private_site = local.infra_ci.private_site
  }
}

module "infra_ci_apply" {
  source  = "Jaws-Platform/jaws-ci/aws//modules/ci-apply-role"
  version = "0.14.0"

  project                 = local.infra_ci.project
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  environment             = "prod"
  additional_environments = ["prod-rollout"]

  policies = concat(["tfstate/write", "foundation/read", "foundation/manage", "databricks/read", "ecr-public/pull"], local.infra_image_push, local.hub_image_pull, local.infra_apply_private_site)

  policy_inputs = {
    tfstate      = local.infra_ci.tfstate
    foundation   = local.infra_ci.foundation
    ecr          = local.infra_ci.ecr
    databricks   = local.infra_ci.databricks
    private_site = local.infra_ci.private_site
  }
}

# The reconcile's roles (data-access/, which a hub's sweep applies):
#
#   jaws-data-access-ci-plan   pull_request and main         tfstate/read, databricks/read
#   jaws-data-access-ci-apply  trusted for environment:prod  tfstate/write, databricks/read
#
# The stack only binds and grants in Databricks, through the service principal
# whose secret databricks/read reads; neither role has any other AWS
# permission, and only its own state key. The key follows config/terraform.yaml
# state.key_template, as every stack's does.
locals {
  data_access_ci = {
    project = "data-access"

    tfstate = {
      bucket_arn = module.state_bucket.arn
      key        = replace(replace(local.tool_config.state.key_template, "{project}", "data-access"), "{environment}", "prod")
    }

    # The literal is local.data_access_ci.project, which cannot be referenced here.
    databricks = {
      secret_parameter_arn = local.databricks_secret_parameter_arn
      events_object_arn    = "${local.databricks_events_arn_prefix}project=data-access/*"
    }
  }
}

module "data_access_ci_plan" {
  source  = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version = "0.14.0"

  project                 = local.data_access_ci.project
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  # main, with no environment: a release's plan and a rollback's preview, before their
  # prod approval (docs/platform-workflows.md). Pull requests already reach this role.
  trust_main = true

  policies = concat(["tfstate/read", "databricks/read"], local.hub_image_pull)

  policy_inputs = {
    tfstate    = local.data_access_ci.tfstate
    databricks = local.data_access_ci.databricks
    ecr        = local.hub_image_ecr
  }
}

module "data_access_ci_apply" {
  source  = "Jaws-Platform/jaws-ci/aws//modules/ci-apply-role"
  version = "0.14.0"

  project                 = local.data_access_ci.project
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  environment             = "prod"

  policies = concat(["tfstate/write", "databricks/read"], local.hub_image_pull)

  policy_inputs = {
    tfstate    = local.data_access_ci.tfstate
    databricks = local.data_access_ci.databricks
    ecr        = local.hub_image_ecr
  }
}
