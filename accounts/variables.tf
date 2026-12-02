# Every variable is rendered by `jaws accounts` from the configuration's
# aws.contacts, aws.accounts (or aws.organizations) and aws.access, into
# terraform.tfvars.json. Nothing here is set by hand, and the stack holds no
# value of a platform's owner.

variable "region" {
  description = "The region of the state bucket (aws.access.region, else state.region): the provider's region, as the identity stack's."
  type        = string

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.region))
    error_message = "region must be an AWS region such as us-east-1."
  }
}

variable "management_account_id" {
  description = "The registry's management account (type management): the organization's management account, where this stack runs. Its own contacts are set without an account ID."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.management_account_id))
    error_message = "management_account_id must be a 12-digit AWS account ID."
  }
}

variable "contacts" {
  description = "Each managed alternate contact, keyed by `<account ID>/<type>`: the account, the type (`billing`, `security` or `operations`) and the four fields AWS requires. A contact left out is not managed: `jaws accounts` stops managing it and leaves its value in AWS."
  type = map(object({
    account_id = string
    type       = string
    name       = string
    title      = string
    email      = string
    phone      = string
  }))

  validation {
    condition     = alltrue([for c in values(var.contacts) : contains(["billing", "security", "operations"], c.type)])
    error_message = "every contact's type must be billing, security or operations."
  }

  validation {
    condition     = alltrue([for c in values(var.contacts) : can(regex("^[0-9]{12}$", c.account_id))])
    error_message = "every contact's account_id must be a 12-digit AWS account ID."
  }

  # The key is what the state is addressed by, and what `jaws accounts` reads
  # back to tell which contacts it no longer manages.
  validation {
    condition     = alltrue([for key, c in var.contacts : key == "${c.account_id}/${c.type}"])
    error_message = "every contact's key must be `<account_id>/<type>`."
  }
}
