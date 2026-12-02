# Organizational email (config/email.yaml, docs/email.md): the domain's mail
# records in the platform's zone, and the two roles the email commands run as.
# Mailboxes and aliases aren't Terraform's: `jaws email plan` and `jaws email
# apply` compare the section with the provider, and keep no state. Without the
# email section none of this exists.
#
#   MX         @                    the data center's mail exchangers
#   TXT        @                    dns.txt_records["@"], then SPF, then the provider's
#                                   verification value: one record set
#   TXT        <selector>._domainkey  each zoho.dkim value (hosted-zone splits it
#                                   into strings of 255 characters)
#   TXT        _dmarc               v=DMARC1; p=<policy>[; rua=mailto:<reports>@<domain>]
#   <name_root>-email-ci-plan   pull_request and main         email/read (the read credential)
#   <name_root>-email-ci-apply  trusted for environment:prod  email/manage (the write credential)
#                               and environment:prod-rollout (a hub release's email-apply job)
#
# No record sets allow_overwrite: `jaws platform plan foundation` refuses a plan
# that would create a record the zone already has. The CLI refuses a
# dns.txt_records entry that email owns (an SPF value at @, _dmarc, a selector),
# so the merge below never replaces one of the zone owner's records.

locals {
  email = try(local.tool_config.email, null)

  # A provider's fixed records, by data center, from its own documentation.
  # src/jaws/email/catalog.py (ZOHO_DATACENTERS) holds the same values, and
  # tests/test_email_catalog.py checks that the two agree.
  email_datacenters = {
    us = {
      mx = [
        { priority = 10, host = "mx.zoho.com" },
        { priority = 20, host = "mx2.zoho.com" },
        { priority = 50, host = "mx3.zoho.com" },
      ]
      spf_include = "zohomail.com"
    }
  }

  email_datacenter = local.email == null ? null : local.email_datacenters[local.email.zoho.datacenter]

  email_spf = local.email == null ? null : join(" ", concat(
    ["v=spf1", "include:${local.email_datacenter.spf_include}"],
    [for domain in try(local.email.spf.include, []) : "include:${domain}"],
    ["~all"],
  ))

  email_dmarc_reports = try(local.email.dmarc.reports, null)
  email_dmarc = local.email == null ? null : join("; ", concat(
    ["v=DMARC1", "p=${try(local.email.dmarc.policy, "none")}"],
    local.email_dmarc_reports == null ? [] : ["rua=mailto:${local.email_dmarc_reports}@${local.email.domain}"],
  ))

  email_mx_records = local.email == null ? {} : { "@" = local.email_datacenter.mx }

  # Merged over dns.txt_records (dns.tf): the apex holds one record set, so the
  # zone owner's apex values come first and email's follow.
  email_txt_records = local.email == null ? {} : merge(
    {
      "@"      = distinct(concat(try(local.txt_records["@"], []), [local.email_spf, local.email.zoho.verification]))
      "_dmarc" = [local.email_dmarc]
    },
    { for selector, value in try(local.email.zoho.dkim, {}) : "${selector}._domainkey" => [value] },
  )

  # Each role reads its one credential, a SecureString the owner sets with
  # `jaws email credentials set read|write`.
  email_ci = {
    project = "email"
    credentials = {
      read_parameter_arn  = "arn:aws:ssm:${local.region}:${local.account_id}:parameter/${local.context.name_root}/email/credentials/read"
      write_parameter_arn = "arn:aws:ssm:${local.region}:${local.account_id}:parameter/${local.context.name_root}/email/credentials/write"
    }
  }
}

# The email commands keep no state, so neither role has a tfstate policy.
module "email_ci_plan" {
  count   = local.email == null ? 0 : 1
  source  = "Jaws-Platform/jaws-ci/aws//modules/ci-plan-role"
  version = "0.14.0"

  project                 = local.email_ci.project
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  # main, with no environment: a release's plan and a rollback's preview, before their
  # prod approval (docs/platform-workflows.md). Pull requests already reach this role.
  trust_main = true

  policies = concat(["email/read"], local.hub_image_pull)

  policy_inputs = {
    email = { read_parameter_arn = local.email_ci.credentials.read_parameter_arn }
    ecr   = local.hub_image_ecr
  }
}

module "email_ci_apply" {
  count   = local.email == null ? 0 : 1
  source  = "Jaws-Platform/jaws-ci/aws//modules/ci-apply-role"
  version = "0.14.0"

  project                 = local.email_ci.project
  name_root               = local.context.name_root
  repository              = local.platform_trust.repository
  owner_id                = local.platform_trust.owner_id
  repository_id           = local.platform_trust.repository_id
  trust_name_subject      = local.platform_trust.trust_name_subject
  additional_repositories = local.platform_trust.additional_repositories
  oidc_provider_arn       = data.aws_iam_openid_connect_provider.github.arn
  environment             = "prod"
  additional_environments = ["prod-rollout"]

  policies = concat(["email/manage"], local.hub_image_pull)

  policy_inputs = {
    email = { write_parameter_arn = local.email_ci.credentials.write_parameter_arn }
    ecr   = local.hub_image_ecr
  }
}
