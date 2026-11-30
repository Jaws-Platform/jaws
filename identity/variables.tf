# Every variable is rendered by `jaws identity` from the configuration's
# aws.access, aws.accounts and context, and from what Identity Center already
# has, into terraform.tfvars.json. Nothing here is set by hand, and the stack
# holds no value of a platform's owner.

variable "region" {
  description = "The region of the organization's IAM Identity Center instance (aws.access.region, else state.region): the provider's region, where the state bucket is too."
  type        = string

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.region))
    error_message = "region must be an AWS region such as us-east-1."
  }
}

variable "management_account_id" {
  description = "The registry's management account (aws.accounts, type management): the organization's management account, where Identity Center and this stack's state are. The stack refuses to run anywhere else."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.management_account_id))
    error_message = "management_account_id must be a 12-digit AWS account ID."
  }
}

variable "state_bucket" {
  description = "This stack's own state bucket in the management account, `<name_root>-owner-access-state-<management account ID>`: the backend's bucket, always adopted (imports.tf) and managed here, owners only (state.tf)."
  type        = string
}

variable "context" {
  description = "The configuration's context (config/tool.yaml) and the hub repository, for the tags: the name root (also the Project tag), the organization, the owner, the repository, the ManagedBy tag (context.managed_by) and the platform's own tags (context.tags), which every resource carries."
  type = object({
    name_root    = string
    organization = string
    owner        = string
    repository   = string
    managed_by   = string
    tags         = optional(map(string), {})
  })
}

variable "users" {
  description = "The Identity Center users (aws.access.users), keyed by user name: given and family name, primary email and an optional display name. Removing one deletes the user."
  type = map(object({
    given_name   = string
    family_name  = string
    email        = string
    display_name = optional(string)
  }))
}

variable "permission_sets" {
  description = "The permission sets, keyed by role kind (`administrator`, `read_only`): name, description, session duration (`PT<n>H`), managed policies and an optional inline policy. read_only's inline policy denies reading secret values."
  type = map(object({
    name                = string
    description         = string
    session_duration    = string
    managed_policy_arns = list(string)
    inline_policy       = optional(string)
  }))

  validation {
    condition     = contains(keys(var.permission_sets), "administrator")
    error_message = "permission_sets must have an administrator set: its role is the one the state bucket's policy lets in."
  }

  # The module sends an empty description as null, and AWS rejects "".
  validation {
    condition     = alltrue([for k, s in var.permission_sets : trimspace(s.description) != ""])
    error_message = "every permission set's description must not be empty."
  }

  # Whatever renders it, the read-only role must not read a secret value or
  # decrypt a SecureString, whatever a key policy allows: at least these two
  # actions are denied on every resource, with no condition.
  validation {
    condition = !contains(keys(var.permission_sets), "read_only") || alltrue([
      for action in ["secretsmanager:GetSecretValue", "kms:Decrypt"] : anytrue([
        for st in flatten([try(jsondecode(var.permission_sets["read_only"].inline_policy).Statement, [])]) :
        try(st.Effect == "Deny" && contains(flatten([st.Action]), action) && contains(flatten([st.Resource]), "*") && !can(st.Condition), false)
      ])
    ])
    error_message = "the read_only permission set's inline policy must deny secretsmanager:GetSecretValue and kms:Decrypt on *, without a condition."
  }
}

variable "assignments" {
  description = "One grant per user, permission set and account (aws.access.users.<name>.grants): `user` is a key of users, `permission_set` a key of permission_sets, `account_id` a registry account."
  type = list(object({
    user           = string
    permission_set = string
    account_id     = string
  }))
}

variable "owners" {
  description = "The users with `owner: true`: of the administrator role's sessions, only theirs may use the state bucket (the person check)."
  type        = list(string)

  validation {
    condition     = length(var.owners) > 0
    error_message = "owners must name at least one user; otherwise only the root user could use the state bucket."
  }

  validation {
    condition     = alltrue([for o in var.owners : contains(keys(var.users), o)])
    error_message = "every owner must be a key of users."
  }
}

variable "adopt" {
  description = "What Identity Center already has that the configuration describes, found by `jaws identity` and imported (imports.tf): user name to user ID, set key to permission set ARN, each set's managed policies and inline policy, and the existing grants of adopted users and sets. Anything not listed is created."
  type = object({
    users           = map(string)
    permission_sets = map(string)
    managed_policies = list(object({
      permission_set = string
      policy_arn     = string
    }))
    inline_policies = list(string)
    assignments = list(object({
      user           = string
      permission_set = string
      account_id     = string
    }))
  })

  # Their import IDs are built from the adopted user's ID and set's ARN.
  validation {
    condition = alltrue(concat(
      [for p in var.adopt.managed_policies : contains(keys(var.adopt.permission_sets), p.permission_set)],
      [for k in var.adopt.inline_policies : contains(keys(var.adopt.permission_sets), k)],
      [for a in var.adopt.assignments : contains(keys(var.adopt.users), a.user) && contains(keys(var.adopt.permission_sets), a.permission_set)],
    ))
    error_message = "every adopted policy must be of an adopted permission set, and every adopted grant of an adopted user and permission set."
  }
}
