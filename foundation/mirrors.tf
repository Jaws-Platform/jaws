# The mirror projects: type mirror in config/projects.yaml. A mirror is a private,
# versioned bucket whose current objects a project's main branch keeps equal to
# folders of its repository (docs/mirrors.md). Each gets:
#
#   <name_root>-<key>-mirror    the bucket: versioned always, kept forever
#   <name_root>-<key>-ci-plan   trusted for the project repo's pull_request   mirror/read
#   <name_root>-<key>-ci-sync   trusted for the project repo's main only      mirror/sync
#
# and nothing else. A mirror has no stack, no state prefix and no apply role:
#
# - Everything here comes from the registry entry. No run of the hub reads a
#   mirror project's repository, so the repository may be private.
# - The bucket's settings are the hub's, not the project's. Whoever may write a
#   bucket's lifecycle may expire everything in it, and a private repository on
#   GitHub's Free plan has no environment and no ruleset to guard such a role.
#   The two roles the project can assume list the bucket, or add and remove its
#   current objects; neither can delete a version or change the bucket.
# - The plan role does not trust the hub: the hub has nothing of a mirror's to plan.

locals {
  mirrors = {
    for key, project in local.registry : key => {
      repository    = project.repository
      repository_id = project.repository_id
      owner_id      = project.owner_id
      # GitHub's name subject form too, for a repository that still issues it.
      trust_name_subject = project.trust_name_subject
      bucket             = "${local.context.name_root}-${key}-mirror"
      # Days before a noncurrent version expires; null keeps every version.
      expire_noncurrent_days = try(project.mirror.expire_noncurrent_days, null)
    } if project.type == "mirror"
  }
}

module "mirror_bucket" {
  for_each = local.mirrors
  source   = "Jaws-Platform/jaws-foundation/aws//modules/private-bucket"
  version  = "0.6.0"

  name      = each.value.bucket
  component = "mirror"

  noncurrent_version_expiration_days = each.value.expire_noncurrent_days

  # `access` is left unset, so the bucket policy is the TLS rule alone and IAM
  # decides who reaches the objects: under `access` only administrators delete,
  # and a sync removes current objects.
}

module "mirror_ci_plan" {
  for_each = local.mirrors
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version  = "0.12.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  policies = concat(["mirror/read"], local.hub_image_pull)

  policy_inputs = {
    mirror = { bucket_name = each.value.bucket }
    ecr    = local.hub_image_ecr
  }
}

module "mirror_ci_sync" {
  for_each = local.mirrors
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-sync-role"
  version  = "0.12.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  policies = concat(["mirror/sync"], local.hub_image_pull)

  policy_inputs = {
    mirror = { bucket_name = each.value.bucket }
    ecr    = local.hub_image_ecr
  }
}
