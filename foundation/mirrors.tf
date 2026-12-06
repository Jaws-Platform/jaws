# The mirror projects: type mirror in config/projects.yaml. A mirror is a private,
# versioned bucket whose current objects a project's main branch keeps equal to
# folders of its repository (docs/mirrors.md). Each gets:
#
#   <name_root>-<key>-mirror    the bucket: versioned always, kept forever
#   <name_root>-<key>-ci-plan   trusted for the project repo's pull_request   mirror/read
#   <name_root>-<key>-ci-sync   legacy writer for the project repo's main
# An owner selecting Core retires the legacy sync role and provisions its own
# reviewed writer. The mirror bucket, plan role and reader grants stay in place.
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
#
# A mirror's readers (mirror.readers) are private sites (private-sites.tf) that
# serve folders of it: the bucket's policy lets each one's distribution read and
# list the folders granted it, and nothing else.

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
      core_publisher         = try(project.production_publisher, null) == "core"
      # Private site key => the folders it may serve.
      readers = try(project.mirror.readers, {})
    } if project.type == "mirror"
  }

  # Each mirror's cloudfront_readers: an entry per private site reading it, as
  # the site's root module gives it. [] for a mirror without readers.
  mirror_cloudfront_readers = {
    for key, mirror in local.mirrors : key => [
      for site in sort(keys(mirror.readers)) : module.private_site[site].mirror_readers[key]
    ]
  }
}

module "mirror_bucket" {
  for_each = local.mirrors
  source   = "Jaws-Platform/jaws-foundation/aws//modules/private-bucket"
  version  = "0.6.0"

  name      = each.value.bucket
  component = "mirror"

  noncurrent_version_expiration_days = each.value.expire_noncurrent_days

  # `access` is left unset, so the bucket policy is the TLS rule and the
  # readers' allows, and IAM decides who else reaches the objects: under
  # `access` only administrators delete, and a sync removes current objects.
  cloudfront_readers = local.mirror_cloudfront_readers[each.key]
}

module "mirror_ci_plan" {
  for_each = local.mirrors
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version  = "0.14.0"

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
  for_each = { for key, mirror in local.mirrors : key => mirror if !mirror.core_publisher }
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-sync-role"
  version  = "0.14.0"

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
