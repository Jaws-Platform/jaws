provider "aws" {
  region = var.region

  # The platform's tag set, as on the foundation stack. Of this stack's
  # resources only the permission sets and the state bucket take tags.
  default_tags {
    tags = module.context.tags
  }
}

# The tags every jaws stack carries (docs/tagging.md), from the configuration's
# context: Project is the name root, as the foundation's, Repository the hub
# that holds the configuration, and the platform's own context.tags under them.
module "context" {
  source  = "Jaws-Platform/jaws-foundation/aws//modules/context"
  version = "0.6.0"

  project      = var.context.name_root
  environment  = "prod"
  repository   = var.context.repository
  owner        = var.context.owner
  organization = var.context.organization
  name_root    = var.context.name_root
  managed_by   = var.context.managed_by
  extra_tags   = var.context.tags
}
