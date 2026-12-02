# Every variable is rendered by `jaws accounts` from the configuration's
# aws.contacts, aws.primary_contact, each account's contacts and
# primary_contact, and the account registry, into
# terraform.tfvars.json. Nothing here is set by hand, and the stack holds no
# value of a platform's owner.

variable "region" {
  description = "The region of the owner-only state bucket (aws.access.region, else state.region). Alternate contacts are global; this is only the provider's region."
  type        = string

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.region))
    error_message = "region must be an AWS region such as us-east-1."
  }
}

variable "management_account_id" {
  description = "The registry's management account (type management): the organization's management account, which writes every account's contacts. The stack refuses to run anywhere else."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.management_account_id))
    error_message = "management_account_id must be a 12-digit AWS account ID."
  }
}

variable "contacts" {
  description = "The alternate contacts Jaws manages, keyed `<account name>/<type>`: the account's ID, the type (BILLING, SECURITY or OPERATIONS) and the four fields AWS requires. A type left out of the configuration is not here and is left alone in AWS: `jaws accounts` stops managing it without deleting it. Empty, the stack has no resources."
  type = map(object({
    account_id = string
    type       = string
    name       = string
    title      = string
    email      = string
    phone      = string
  }))
  default = {}

  validation {
    condition     = alltrue([for c in values(var.contacts) : can(regex("^[0-9]{12}$", c.account_id))])
    error_message = "every contact's account_id must be a 12-digit AWS account ID."
  }

  validation {
    condition     = alltrue([for c in values(var.contacts) : contains(["BILLING", "SECURITY", "OPERATIONS"], c.type)])
    error_message = "every contact's type must be BILLING, SECURITY or OPERATIONS."
  }

  validation {
    condition     = alltrue([for k, c in var.contacts : endswith(k, "/${lower(c.type)}")])
    error_message = "every contact's key must end in /<its type in lowercase>."
  }
}

variable "primary_contacts" {
  description = "The primary contacts Jaws manages, keyed by account name: the account's ID and the contact's fields, the optional ones null. An account left out of the configuration is not here and is left alone in AWS: `jaws accounts` stops managing it without changing it. Empty, the stack has no primary contacts."
  type = map(object({
    account_id         = string
    full_name          = string
    company_name       = optional(string)
    website_url        = optional(string)
    address_line_1     = string
    address_line_2     = optional(string)
    address_line_3     = optional(string)
    city               = string
    district_or_county = optional(string)
    state_or_region    = optional(string)
    postal_code        = string
    country_code       = string
    phone              = string
  }))
  default = {}

  validation {
    condition     = alltrue([for c in values(var.primary_contacts) : can(regex("^[0-9]{12}$", c.account_id))])
    error_message = "every primary contact's account_id must be a 12-digit AWS account ID."
  }

  validation {
    condition     = alltrue([for c in values(var.primary_contacts) : can(regex("^[A-Z]{2}$", c.country_code))])
    error_message = "every primary contact's country_code must be two capital letters (ISO 3166-1 alpha-2)."
  }
}
