# The bot and research projects: types bot and research in config/projects.yaml,
# where a project is onboarded (jaws.yaml with `components`: a container image
# and a Lichess bot, or a task runner and datasets). Each gets three CI roles,
# and a fourth with a task runner (its instance_types in config/projects.yaml):
#
#   jaws-<key>-ci-plan     trusted for pull_request on the hub        tfstate/read, container/read, task/read
#                                                                                 (+ dataset/read with datasets)
#                                                                                 (compute/read for container/read on research)
#   jaws-<key>-ci-apply    trusted for environment:prod on the hub tfstate/write, container/read, container/manage, task/read,
#                                                                                 task/manage, container/schedule
#                                                                                 (+ dataset/read, dataset/manage with datasets)
#                                                                                 (compute/* for container/* on research; no container/schedule)
#   jaws-<key>-ci-release  trusted for the bot repo's v* tags only   container/release (none on research)
#   jaws-<key>-ci-task     trusted for the bot repo's pull_request   task/launch, for every task profile
#                                       and main only (never forks)      (+ task/records with the billing bucket)
#
# The bot's infrastructure is planned and applied from the platform's hub (the
# consumer keeps no Terraform and no infra workflow): a bot stack apply can
# replace the instance, so it is a deliberate act here, not a consumer push.
# The consumer's own release workflow only ships images and rolls them out,
# with the release role, which can push to the bot's image repository, write
# /jaws/<key>/bot/* parameters and run the reconciler, and
# nothing else (it cannot read the Lichess token).
#
# State lives in the shared bucket under project=<key>/ (state.tf).

locals {
  # A bot's key is at most 15 characters: it is repeated in the ARNs of the apply
  # role's container/manage policy, which IAM caps at 6,144 characters, and at 15
  # that policy is about 6,130. A research project's policies are far smaller
  # (compute/manage about 3,900 and task/launch about 4,050 characters at 19), so
  # its key may take the 30 a project name allows (tests/test_bots_registry.py).
  bots = {
    for key, project in local.registry : key => {
      repository    = project.repository
      repository_id = project.repository_id
      owner_id      = project.owner_id
      # GitHub's name subject form too, for a repository that still issues it.
      trust_name_subject = project.trust_name_subject
    } if contains(["bot", "research"], project.type)
  }

  # The research projects (type research): their plan and apply roles get
  # compute/* for container/*, and they have no release role, since nothing is
  # released from them. A bot project that drops its bot becomes one
  # (docs/research-projects.md, "A bot project that drops its bot").
  research_projects = toset([for key, project in local.registry : key if project.type == "research"])

  # The guardrails come from config/projects.yaml, not from the project
  # file. The launch role is assumed by the consumer's pull requests, so
  # these lists bound what that repository's code can start and which roles
  # it can use, and the consumer's own file must not be able to widen them.
  # A change to them is a reviewed change to config/projects.yaml in the platform's hub.
  #
  # Bots with a task-runner component, and the instance types their task
  # launch role may start.
  bot_task_types = { for k, p in local.registry : k => p.instance_types if length(try(p.instance_types, [])) > 0 }

  # Their task profiles: the launch role may pass each profile's instance
  # role, <org>-<key>-task[-<profile>].
  bot_task_profiles = { for k, p in local.registry : k => p.task_profiles if length(try(p.task_profiles, [])) > 0 }

  # Whether this account runs anyone's remote tasks: the same projects
  # bot_ci_task makes launch roles for. Spot tasks need the account's EC2 Spot
  # service-linked role, which the foundation owns, and which EC2 would create
  # only for a caller allowed to, and a task launch role is not. A project file
  # picks spot or on demand per profile, out of the hub's sight, so any
  # task runner counts.
  hosts_task_runners = length(local.bot_task_types) > 0

  # Bots with dataset components, and their buckets, <name_root>-<project>-<name>.
  # Their plan and apply roles may read and configure these buckets, never
  # their objects.
  bot_dataset_names = {
    for k, p in local.registry : k => keys(try(p.datasets, {}))
  }
  bot_datasets = { for k, names in local.bot_dataset_names : k => names if length(names) > 0 }

  bot_tfstate = {
    for key, bot in local.bots : key => {
      bucket_arn = module.state_bucket.arn
      prefix     = "project=${key}/"
    }
  }
}

module "bot_ci_plan" {
  for_each = local.bots
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version  = "0.14.0"

  project                 = each.key
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn

  policies = concat(
    contains(local.research_projects, each.key) ? ["tfstate/read", "compute/read", "task/read"] : ["tfstate/read", "container/read", "task/read"],
    contains(keys(local.bot_datasets), each.key) ? ["dataset/read"] : [],
    local.hub_image_pull,
  )

  policy_inputs = {
    tfstate = local.bot_tfstate[each.key]
    dataset = contains(keys(local.bot_datasets), each.key) ? { bucket_names = local.bot_datasets[each.key] } : null
    ecr     = local.hub_image_ecr
  }
}

module "bot_ci_apply" {
  for_each = local.bots
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-apply-role"
  version  = "0.14.0"

  project                 = each.key
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  environment             = "prod"

  policies = concat(
    contains(local.research_projects, each.key) ? ["tfstate/write", "compute/read", "compute/manage", "task/read", "task/manage"] : ["tfstate/write", "container/read", "container/manage", "task/read", "task/manage", "container/schedule"],
    contains(keys(local.bot_datasets), each.key) ? ["dataset/read", "dataset/manage"] : [],
    local.hub_image_pull,
  )

  policy_inputs = {
    tfstate = local.bot_tfstate[each.key]
    dataset = contains(keys(local.bot_datasets), each.key) ? { bucket_names = local.bot_datasets[each.key] } : null
    ecr     = local.hub_image_ecr
  }
}

module "bot_ci_release" {
  for_each = { for key, bot in local.bots : key => bot if !contains(local.research_projects, key) }
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-release-role"
  version  = "0.14.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  policies = concat(["container/release"], local.hub_image_pull)

  policy_inputs = { ecr = local.hub_image_ecr }
}

# Launches, runs and terminates the bot's ephemeral CI task instances from
# the consumer's own workflows (`task run`). Trusted for the consumer's
# pull_request and main events only: GitHub issues no OIDC token to fork
# pull requests, and the remote-task workflow refuses every other event.
module "bot_ci_task" {
  for_each = local.bot_task_types
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-task-role"
  version  = "0.14.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = local.bots[each.key].repository
  owner_id           = local.bots[each.key].owner_id
  repository_id      = local.bots[each.key].repository_id
  trust_name_subject = local.bots[each.key].trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  # task/records with the billing bucket (monitoring.tf): the run records.
  policies = concat(["task/launch"], contains(keys(local.task_records), each.key) ? ["task/records"] : [], local.hub_image_pull)

  policy_inputs = {
    task = {
      instance_types = each.value
      profiles       = local.bot_task_profiles[each.key]
      records        = lookup(local.task_records, each.key, null)
      # Every launch carries MaxLifetimeHours, from 1 to the platform's longest
      # task (config/bots.yaml), so the guardrails' sweep has a deadline to hold.
      max_hours = local.tool_config.tasks.limits.max_hours
    }
    ecr = local.hub_image_ecr
  }
}
