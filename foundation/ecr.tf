# The private ECR repository that holds the old jaws CLI image, when the platform
# still has one (ecr.repository); without it, the hub image's is the only one.
# Every site's CI roles pull it (ecr/pull); this repo's apply role pushes a
# tagged image on each release (ecr/push). Name and lifecycle come from
# config/tool.yaml, the tool's configuration, so the CLI and the repository that
# holds it agree.
#
# With a hub (platform.hub in config/platform.yaml) a second private repository,
# named platform.hub.image, holds the hub's own image. Every CI role pulls it
# (ecr/pull) and this repo's apply role, which acts as the hub's release role,
# pushes it. jaws-ci's ECR policies take several repositories: each further one
# adds an ecr/pull-<n> or ecr/push-<n> policy, so with a hub the infra apply role
# holds nine managed policies (six, plus ecr/pull, ecr/pull-2 and ecr/push-2),
# every other role one more than today (ecr/pull, or ecr/pull-2 on a site role), none above IAM's limit of ten.

locals {
  # The old jaws-cli image's repository (ecr.repository in config/tool.yaml). A
  # platform whose image is its hub's leaves it out, and nothing creates it.
  cli_image = try(local.account.ecr.repository, null)

  # Built from the configured name rather than module.sites_image.arn so the
  # roles' ECR policies do not depend on the repository. That lets the
  # repository depend on the apply role below, which orders its creation after
  # the foundation/manage update that grants ecr:CreateRepository on a fresh
  # account. A check below flags any drift from the module's own ARN.
  # Null without ecr.repository.
  sites_image_repository_arn = local.cli_image == null ? null : "arn:aws:ecr:${local.region}:${data.aws_caller_identity.current.account_id}:repository/${local.cli_image}"

  # The hub image's repository, in the platform account, built from its name for
  # the same reason. Null without a hub.
  hub_image_repository_arn = local.hub == null ? null : "arn:aws:ecr:${local.region}:${data.aws_caller_identity.current.account_id}:repository/${local.hub.image}"

  # What each CI role adds to its policies and its ecr input for the hub image.
  hub_image_pull = local.hub == null ? [] : ["ecr/pull"]
  hub_image_ecr  = local.hub == null ? null : { repository_arns = [local.hub_image_repository_arn] }

  # The repositories the infra apply role pushes and the site roles pull.
  image_repository_arns = compact([local.sites_image_repository_arn, local.hub_image_repository_arn])

  # What the site roles and the infra apply role ask for on those repositories.
  # jaws-ci's ECR policies refuse an empty list; a platform with neither repository
  # is refused by the precondition on the OIDC provider, so no real platform has none.
  site_image_pull  = length(local.image_repository_arns) == 0 ? [] : ["ecr/pull"]
  infra_image_push = length(local.image_repository_arns) == 0 ? [] : ["ecr/push"]
}

module "sites_image" {
  count   = local.cli_image == null ? 0 : 1
  source  = "Jaws-Platform/jaws-lichess-bot/aws//modules/ecr-repository"
  version = "0.2.0"

  name                       = local.cli_image
  keep_release_images        = local.account.ecr.keep_release_images
  expire_untagged_after_days = local.account.ecr.expire_untagged_after_days

  depends_on = [module.infra_ci_apply]
}

# The module gained a count: a platform that keeps the repository sees only a move.
moved {
  from = module.sites_image
  to   = module.sites_image[0]
}

check "sites_image_repository_arn_matches" {
  assert {
    condition     = alltrue([for m in module.sites_image : m.arn == local.sites_image_repository_arn])
    error_message = "local.sites_image_repository_arn differs from module.sites_image's arn; the roles' ECR policies would point at the wrong repository."
  }
}

module "hub_image" {
  count   = local.hub == null ? 0 : 1
  source  = "Jaws-Platform/jaws-lichess-bot/aws//modules/ecr-repository"
  version = "0.2.0"

  name = local.hub.image

  # Each release build is sha-<commit>, never moved; current is the live build.
  # It moves, and the lifecycle never expires it. Ten builds are kept for rollback.
  mutable_tags         = ["current"]
  release_tag_prefixes = ["sha-"]
  keep_release_images  = 10

  depends_on = [module.infra_ci_apply]
}

check "hub_image_repository_arn_matches" {
  assert {
    condition     = alltrue([for m in module.hub_image : m.arn == local.hub_image_repository_arn])
    error_message = "local.hub_image_repository_arn differs from module.hub_image's arn; the roles' ECR policies would point at the wrong repository."
  }
}

# config/aws.yaml names the account the workflows build role ARNs for; a plan
# against any other account is a mistake worth flagging.
