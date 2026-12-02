# The tool configuration, the account it builds in, and every onboarded project.
#
# The tool configuration is several YAML files read as one document, each file
# holding some of its top-level sections: /etc/jaws/config in a platform's image,
# or config_path. This root builds in the account registry's primary account
# (config/aws.yaml), read here as `local.account`, and never in the registry's
# other accounts. Every project it gives roles, buckets and state prefixes to is
# an entry of config/projects.yaml (`local.registry`).

variable "config_path" {
  description = "The tool configuration: a directory of .yaml files, or one .yaml file holding every section. Null reads /etc/jaws/config when a platform's image has it, and otherwise stops the plan; a caller passes JAWS_CONFIG (TF_VAR_config_path), the tests a fixture."
  type        = string
  default     = null

  validation {
    condition     = var.config_path != null || local.in_image
    error_message = "No configuration: run in a platform's image, which holds /etc/jaws/config, or pass config_path (a caller's JAWS_CONFIG, as TF_VAR_config_path)."
  }
}

variable "datasets_path" {
  description = "The onboarded datasets: the directory holding <owner>/<name>.yaml. Null reads the datasets/ beside the configuration (/etc/jaws/datasets in a platform's image); a caller passes $JAWS_INFRA_ROOT/datasets (TF_VAR_datasets_path)."
  type        = string
  default     = null
}

locals {
  # Where the hub's image keeps the configuration, as the CLI looks (jaws.settings.IMAGE_CONFIG_PATH).
  image_config_path = "/etc/jaws/config"
  in_image          = length(fileset(local.image_config_path, "*.yaml")) > 0
  config_path       = var.config_path != null ? var.config_path : local.image_config_path
  # An empty document unless a configuration is given or the image holds one (the validation stops the plan).
  config_files = !(var.config_path != null || local.in_image) ? [] : endswith(local.config_path, ".yaml") ? [local.config_path] : [
    for name in sort(fileset(local.config_path, "*.yaml")) : "${local.config_path}/${name}"
  ]
  config_documents = [for config_file in local.config_files : yamldecode(file(config_file))]
  tool_config      = merge(local.config_documents...)

  # The datasets/ beside the configuration, as the CLI reads them (jaws.access.infra_root).
  datasets_path = var.datasets_path != null ? var.datasets_path : "${dirname(trimsuffix(local.config_path, "/"))}/datasets"

  # Every account in the registry by name, as the CLI reads it (jaws.settings.AwsSection.registry):
  # each account of aws.organizations as <organization>/<type>, or aws.accounts as written.
  aws_accounts = try(merge([
    for organization, accounts in local.tool_config.aws.organizations : {
      for type, account in accounts : "${organization}/${type}" => {
        type           = type
        account_id     = account.account_id
        admin_role_arn = try(account.admin_role_arn, null)
      }
    }
    ]...), {
    for name, account in local.tool_config.aws.accounts : name => {
      type           = account.type
      account_id     = account.account_id
      admin_role_arn = try(account.admin_role_arn, null)
    }
  })

  # The account this root builds in.
  primary_account = local.aws_accounts[local.tool_config.aws.primary]

  # The sections that name things in the account.
  account = {
    aws = {
      account_id     = local.primary_account.account_id
      admin_role_arn = local.primary_account.admin_role_arn
      # The Identity Center users that own the platform (aws.access.users.<name>.owner), by name.
      owners = [for name, user in try(local.tool_config.aws.access.users, {}) : name if try(user.owner, false)]
    }
    context = local.tool_config.context
    state   = local.tool_config.state
    ecr     = local.tool_config.ecr
    # The names a platform leaves out follow its name root, as jaws.settings.databricks_defaults derives them
    databricks = merge({
      secret_parameter = "/${local.tool_config.context.name_root}/databricks/client-secret"
      metastore_name   = "${local.tool_config.context.name_root}-us-east-1"
      audit_bucket     = "${local.tool_config.context.name_root}-databricks-audit-logs"
    }, local.tool_config.databricks)
  }

  # Every onboarded project by its key, whichever GitHub owner it is under, with
  # its owner's ID and its repository as <owner>/<name>. projects.tf, bots.tf and
  # databricks.tf take the projects of their type from here.
  registry = merge([
    for owner, group in local.tool_config.projects : {
      for key, project in group.projects : key => merge(project, {
        owner      = owner
        owner_id   = group.owner_id
        repository = "${owner}/${project.repository}"
        # Keep GitHub's name subject form beside the immutable one (jaws-ci's
        # trust_name_subject), for a repository that still issues it.
        trust_name_subject = try(project.trust_name_subject, false)
      })
    }
  ]...)
}

# The credentials must be the account's, or the plan stops here: applied with
# another account's credentials, this root would create its names there.
data "aws_caller_identity" "current" {
  lifecycle {
    # merge() would let a later file's section silently win; the CLI refuses the
    # same configuration (jaws.settings.load_document).
    precondition {
      condition     = length(flatten([for document in local.config_documents : keys(document)])) == length(keys(local.tool_config))
      error_message = "A section of the tool configuration is in two files of ${local.config_path}: each section lives in one."
    }

    # A missing directory reads as an empty registry, which would plan every onboarded dataset away.
    precondition {
      condition     = !(local.databricks_enabled && local.databricks_host_recorded) || fileexists("${local.datasets_path}/README.md")
      error_message = "The onboarded datasets are not at ${local.datasets_path} (no README.md there): planned without them, every onboarded dataset would be removed. Set datasets_path (TF_VAR_datasets_path), or keep datasets/ beside the configuration."
    }

    precondition {
      condition     = length(flatten([for group in values(local.tool_config.projects) : keys(group.projects)])) == length(keys(local.registry))
      error_message = "A project key is onboarded under two GitHub owners in config/projects.yaml: a key is unique across owners."
    }

    # A private site needs the private-site grants, which the infra apply role
    # takes only when it has room for them (ci-roles.tf): stop at the plan,
    # never mid-apply.
    precondition {
      condition     = length(local.private_sites) == 0 || local.private_site_grants
      error_message = "A private site (${join(", ", sort(keys(local.private_sites)))}) needs private-site/read and private-site/manage on the infra apply role, which already holds ${local.infra_apply_policy_count} of IAM's ten managed policies: beside a hub, the old CLI image's repository (ecr.repository in config/tool.yaml) leaves it nine. Remove ecr.repository first, in a release before the private site's."
    }

    postcondition {
      condition     = self.account_id == local.account.aws.account_id
      error_message = "These credentials belong to account ${self.account_id}, but the primary account (config/aws.yaml) is ${local.account.aws.account_id}: use that account's credentials."
    }

    postcondition {
      condition     = can(regex("^arn:aws:iam::${local.account.aws.account_id}:role/", local.account.aws.admin_role_arn))
      error_message = "The primary account's admin_role_arn (config/aws.yaml) is not a role in ${local.account.aws.account_id}. Without it the hardened bucket policies would lock the owner out."
    }
  }
}
