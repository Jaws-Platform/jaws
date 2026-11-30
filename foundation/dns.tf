# The platform's hosted zone (config/sites.yaml, dns.zone). The zone itself is
# owned here; records are owned by the project repos. The only records this stack
# manages are zone-level ones: CAA, the TXT records that belong to the zone
# owner (domain verification, dns.txt_records), and, with an email section, the
# domain's mail records (email.tf). The module hard-codes prevent_destroy.

locals {
  zone_name = local.tool_config.dns.zone

  zone_comment = "${local.context.name_root}: zone owned by ${local.context.repository_tag}; records owned by project repos"

  # Certificate authorities allowed to issue for the zone and its subdomains.
  # ACM needs the four Amazon entries: every site is served by CloudFront with
  # an ACM certificate. The monitoring node's Caddy gets its certificate for
  # monitoring.domain (config/monitoring.yaml) from Let's Encrypt, which honours
  # this apex record (RFC 8659 climbs to it), so letsencrypt.org is allowed
  # while that domain is configured. No other issuer is allowed.
  caa_issuers = concat(
    [
      "amazon.com",
      "amazontrust.com",
      "awstrust.com",
      "amazonaws.com",
    ],
    try(local.monitoring.domain, null) == null ? [] : ["letsencrypt.org"],
  )

  # TXT records that belong to the zone owner, not to a project (config/sites.yaml,
  # dns.txt_records; the reason each is kept is written there).
  txt_records = try(local.tool_config.dns.txt_records, {})

  # What the zone publishes: the zone owner's TXT records with email's merged
  # over them (email.tf keeps the owner's apex values first), and email's MX.
  zone_txt_records = merge(local.txt_records, local.email_txt_records)
  zone_mx_records  = local.email_mx_records
}

module "zone" {
  source  = "Jaws-Platform/jaws-static-site/aws//modules/hosted-zone"
  version = "0.2.0"

  name        = local.zone_name
  comment     = local.zone_comment
  caa_issuers = local.caa_issuers
  txt_records = local.zone_txt_records
  mx_records  = local.zone_mx_records
  name_tag    = "${local.name_prefix}-dns-zone"
}
