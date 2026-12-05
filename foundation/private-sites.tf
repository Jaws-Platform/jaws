# The private sites: type private-site in config/projects.yaml, each a static
# site that only signed-in members of its group may read (docs/private-sites.md).
# Each gets, from the registry entry alone:
#
#   module.private_site         jaws-private-site's root module:
#     <name_root>-<key>           the bucket; the site is its prod/
#     <name_root>-<key>-sign-in   the edge function, its role and its app client
#                                 in the platform's pool (sign-in.tf), whose
#                                 group <key> may read the site
#                                 the distribution at its domain, with its
#                                 certificate and alias records, serving the
#                                 folders each mirror's readers grant it
#   <name_root>-<key>-ci-sync   legacy publisher trusted for the project repo's main
#   <name_root>-<key>-core-publisher   owner-provisioned replacement for enrolled sites
#
# The sync role is the only role the project's repository can assume. A private
# site has no stack and no state: the hub plans and applies everything here, as
# the foundation, so the project has nothing to plan. Its main only publishes
# the built site: it writes under prod/, removes what is gone, and invalidates
# its own distribution, which it finds by its domain (private-site/deploy).
# Nothing else of the site's can be changed from the project's repository.
#
# The bucket's admins are the primary account's admin role and the infra apply
# role, not bucket_admin_principal_arns (state.tf): that list also holds the
# account's root, arn:aws:iam::<account>:root, and site-bucket takes exact user
# and role ARNs only. The root user can still delete a bucket policy that locks
# everyone else out.
#
# The bucket's policy names the sync role, and the sync role's
# private-site/deploy names the distribution. The role's ARN is built from its
# name, as the site roles' bucket ARN is (projects.tf), and a check compares it
# with the module's: module.private_site_ci_sync[each.key] reads every output
# of the module, its policies' too, so naming the role through it would be a
# cycle. The policy names the role in conditions only, so S3 takes it before
# the role exists.

locals {
  # Who may change a private site's bucket: the owner's admin role, a full
  # role ARN with its aws-reserved/sso.amazonaws.com/ path, and the role that
  # applies it, which must be one or could never change the policy again.
  private_site_admin_principal_arns = [local.account.aws.admin_role_arn, module.infra_ci_apply.role_arn]

  # Who may publish a private site: its sync role, by the ARN its name gives.
  private_site_sync_role_arns = {
    for key in keys(local.private_sites) : key => "arn:aws:iam::${local.account_id}:role/${local.context.name_root}-${key}-ci-sync"
  }

  # Each private site's mirrors: the mirrors whose readers name it, with the
  # folders each grants it. The regional name is built from the bucket's
  # name, since private-bucket has no such output.
  private_site_mirrors = {
    for site in keys(local.private_sites) : site => {
      for key, mirror in local.mirrors : key => {
        bucket_regional_domain_name = "${mirror.bucket}.s3.${local.region}.amazonaws.com"
        folders                     = mirror.readers[site]
      } if contains(keys(mirror.readers), site)
    }
  }
}

data "aws_iam_role" "private_site_core_publisher" {
  for_each = { for key, site in local.private_sites : key => site if site.core_publisher }
  name     = "${local.context.name_root}-${each.key}-core-publisher"
}

module "private_site" {
  for_each = local.private_sites
  source   = "Jaws-Platform/jaws-private-site/aws"
  version  = "0.3.0"

  name_root   = local.context.name_root
  project     = each.key
  domain_name = each.value.domain
  zone_id     = module.zone.zone_id

  admin_principal_arns  = local.private_site_admin_principal_arns
  writer_principal_arns = [each.value.core_publisher ? data.aws_iam_role.private_site_core_publisher[each.key].arn : local.private_site_sync_role_arns[each.key]]
  publisher_reads_prod  = each.value.core_publisher

  user_pool = {
    id             = module.sign_in_pool[0].user_pool_id
    issuer         = module.sign_in_pool[0].issuer
    sign_in_domain = module.sign_in_pool[0].sign_in_domain
  }
  group = each.key

  mirrors = local.private_site_mirrors[each.key]
}

module "private_site_ci_sync" {
  for_each = { for key, site in local.private_sites : key => site if !site.core_publisher }
  source   = "Jaws-Platform/jaws-ci/aws//modules/ci-sync-role"
  version  = "0.14.0"

  project            = each.key
  name_root          = local.context.name_root
  repository         = each.value.repository
  owner_id           = each.value.owner_id
  repository_id      = each.value.repository_id
  trust_name_subject = each.value.trust_name_subject
  oidc_provider_arn  = data.aws_iam_openid_connect_provider.github.arn

  policies = concat(["private-site/deploy"], local.hub_image_pull)

  policy_inputs = {
    private_site = {
      # The bucket's fixed name, which private-site/deploy requires.
      bucket_name      = "${local.context.name_root}-${each.key}"
      distribution_arn = module.private_site[each.key].distribution_arn
    }
    ecr = local.hub_image_ecr
  }
}

check "private_site_sync_role_arns_match" {
  assert {
    condition     = alltrue([for key, role in module.private_site_ci_sync : role.role_arn == local.private_site_sync_role_arns[key]])
    error_message = "local.private_site_sync_role_arns differs from module.private_site_ci_sync's role_arn; a private site's bucket would let no role publish it."
  }
}
