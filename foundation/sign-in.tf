# The platform's sign-in: what the foundation builds once for every private site
# (type private-site in config/projects.yaml), when any exists.
#
#   <name_root>-sign-in   the Cognito user pool, on the Essentials tier: only an
#                         administrator creates a user, MFA is required, and
#                         email is the recovery channel
#   sign-in.<zone>        its managed login's custom domain, with the domain's
#                         certificate and alias records in the platform's zone
#
# The pool holds a user for each person of aws.access (config/aws.yaml) whom a
# private site's sign_in.users names, under the same key and with that entry's
# email, and a group for each private site, named by its project key, with its
# sign_in.users as members. A user whom no site names any longer is deleted at
# the next release.
#
# The pool outlives the last private site. The module keeps it with deletion
# protection and prevent_destroy, since deleting it deletes every user with
# their MFA, and a later pool would have another ID and issuer. So removing the
# last private site fails the plan here until the owner removes
# module.sign_in_pool[0] from the foundation's state; whether to delete the pool
# itself is then the owner's choice.
#
# Cognito creates sign-in.<zone> only when the zone's apex resolves, so the apex
# needs an A record before the release that builds the pool.

locals {
  # Each private site by its key.
  private_sites = {
    for key, project in local.registry : key => {
      repository    = project.repository
      repository_id = project.repository_id
      owner_id      = project.owner_id
      # GitHub's name subject form too, for a repository that still issues it.
      trust_name_subject = project.trust_name_subject
      domain             = project.domain
      core_publisher     = try(project.production_publisher, null) == "core"
      # Keys of aws.access.users.
      users = project.sign_in.users
    } if project.type == "private-site"
  }

  # The pool's users: the people of aws.access whom any private site names.
  sign_in_users = {
    for name, user in try(local.tool_config.aws.access.users, {}) : name => { email = user.email }
    if anytrue([for site in values(local.private_sites) : contains(site.users, name)])
  }

  # A group per private site, named by its key, with its users.
  sign_in_groups = { for key, site in local.private_sites : key => site.users }
}

module "sign_in_pool" {
  count   = length(local.private_sites) > 0 ? 1 : 0
  source  = "Jaws-Platform/jaws-private-site/aws//modules/user-pool"
  version = "0.3.0"

  name        = "${local.context.name_root}-sign-in"
  domain_name = "sign-in.${local.zone_name}"
  zone_id     = module.zone.zone_id
  users       = local.sign_in_users
  groups      = local.sign_in_groups
}
