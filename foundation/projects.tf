# The jaws sites: the projects of type site in config/projects.yaml, where a
# site is onboarded. Each gets an S3 bucket (jaws-<key>) and three CI roles
# (jaws-<key>-ci-{plan,preview,apply}) scoped to its repository, bucket, state
# prefix and DNS names.
#
# Modules come from the Jaws-Platform/jaws-*/aws registry modules (one family
# per component), pinned to an exact version in every block (module versions
# are not recorded in .terraform.lock.hcl, so a range would not be
# reproducible). Dependabot opens bump PRs; keep every pin of a family
# identical, and equal to the family's entry in src/jaws/product.yaml.

locals {
  # The sites (type site in config/projects.yaml). repository_id is the numeric
  # GitHub ID; with its owner's ID it lets the CI roles trust GitHub's immutable
  # OIDC subject form, which every repository here issues.
  projects = {
    for key, project in local.registry : key => {
      repository    = project.repository
      repository_id = project.repository_id
      owner_id      = project.owner_id
      # GitHub's name subject form too, for a repository that still issues it.
      trust_name_subject = project.trust_name_subject
      domain             = project.domain
      core_publisher     = { apply = false, core = true }[coalesce(try(project.production_publisher, null), "apply")]
    } if project.type == "site"
  }

  # Record names each project's CI roles may manage in the zone: the site
  # itself and its wildcard preview hostnames. The module adds the ACM
  # validation CNAMEs for these names automatically.
  project_record_names = {
    for key, project in local.projects : key => [
      project.domain,
      "*.preview.${project.domain}",
    ]
  }
}

# Look up the platform-provisioned publisher before changing its bucket policy.
data "aws_iam_role" "site_core_publisher" {
  for_each = { for key, project in local.projects : key => project if project.core_publisher }
  name     = "${local.context.name_root}-${each.key}-core-publisher"
}

locals {
  site_prefix_writers = {
    for key, project in local.projects : key => {
      "prod/"     = [project.core_publisher ? data.aws_iam_role.site_core_publisher[key].arn : module.site_ci_apply[key].role_arn]
      "dev/"      = [module.site_ci_apply[key].role_arn]
      "previews/" = [module.site_ci_preview[key].role_arn]
    }
  }
}

module "site_bucket" {
  for_each = local.projects
  source   = "Jaws-Platform/jaws-static-site/aws//modules/site-bucket"
  version  = "0.2.0"

  project   = each.key
  name_root = local.context.name_root

  # A site has one ordinary production writer. The apply role continues to
  # write dev/, the preview role handles previews/, and the break-glass admins
  # (state.tf) retain their existing exemptions.
  admin_principal_arns = local.bucket_admin_principal_arns
  prefix_writers       = local.site_prefix_writers[each.key]
}

# Each project's CI roles get their permissions as managed policies from the
# library's ci-policies catalog. Plan only accepts read policies and preview
# only static-site/previews, because both are assumable from any pull request.
# Every role also pulls the platform's image repositories (ecr/pull), when it has
# any (ecr.tf).
locals {
  project_ci = {
    for key, project in local.projects : key => {
      tfstate = {
        bucket_arn = module.state_bucket.arn
        prefix     = "project=${key}/"
      }
      static_site = {
        # Built from the bucket's fixed name, not module.site_bucket[key].arn:
        # each site bucket's policy names these roles, so reading the bucket
        # module here would be a dependency cycle.
        bucket_arn   = "arn:aws:s3:::${local.context.name_root}-${key}"
        zone_id      = module.zone.zone_id
        record_names = local.project_record_names[key]
      }
      ecr = {
        repository_arns = local.image_repository_arns
      }
    }
  }
}

module "site_ci_plan" {
  for_each = local.projects
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version  = "0.14.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  # The hub plans every site too, once platform.hub names it.
  additional_repositories = local.hub_trust

  policies = concat(["tfstate/read", "static-site/read"], local.site_image_pull)

  policy_inputs = {
    tfstate     = local.project_ci[each.key].tfstate
    static_site = local.project_ci[each.key].static_site
    ecr         = local.project_ci[each.key].ecr
  }
}

module "site_ci_preview" {
  for_each = local.projects
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-preview-role"
  version  = "0.14.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  policies = concat(["static-site/previews"], local.site_image_pull)

  policy_inputs = {
    static_site = local.project_ci[each.key].static_site
    ecr         = local.project_ci[each.key].ecr
  }
}

module "site_ci_apply" {
  for_each = local.projects
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-apply-role"
  version  = "0.14.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn
  environment        = "prod"

  policies = concat(["tfstate/write", "static-site/read", "static-site/deploy"], local.site_image_pull)

  policy_inputs = {
    tfstate     = local.project_ci[each.key].tfstate
    static_site = local.project_ci[each.key].static_site
    ecr         = local.project_ci[each.key].ecr
  }
}

# local.project_ci builds each site bucket ARN from the bucket's name to avoid
# a dependency cycle. Flag it if that ever drifts from the module's output.
check "site_bucket_arns_match" {
  assert {
    condition = alltrue([
      for key, project in local.projects :
      module.site_bucket[key].arn == local.project_ci[key].static_site.bucket_arn
    ])
    error_message = "local.project_ci builds a site bucket ARN that differs from module.site_bucket's arn; the CI role policies would point at the wrong bucket."
  }
}
