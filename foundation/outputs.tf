output "state_bucket_name" {
  description = "Terraform state bucket shared by every jaws stack."
  value       = module.state_bucket.name
}

output "state_key_convention" {
  description = "State key convention used in the shared bucket."
  value       = "project=<project>/env=<env>/<project>-<env>.tfstate"
}

output "hosted_zone_id" {
  description = "Route 53 hosted zone ID of the platform's zone (config/sites.yaml dns.zone)."
  value       = module.zone.zone_id
}

output "hosted_zone_name_servers" {
  description = "Name servers delegated for the platform's zone (config/sites.yaml dns.zone), for the registrar."
  value       = module.zone.name_servers
}

output "github_oidc_provider_arn" {
  description = "ARN of the GitHub Actions OIDC identity provider."
  value       = data.aws_iam_openid_connect_provider.github.arn
}

output "infra_ci_plan_role_arn" {
  description = "Role assumed by the platform hub's pull request plans (built from `jaws config env`, never a variable)."
  value       = module.infra_ci_plan.role_arn
}

output "infra_ci_apply_role_arn" {
  description = "Role assumed by the platform hub's release applies (built from `jaws config env`, never a variable)."
  value       = module.infra_ci_apply.role_arn
}

output "projects" {
  description = "Per-project bucket name, CI role ARNs and zone ID. Project repos set their AWS_*_ROLE_ARN and bucket variables from these."
  value = {
    for key, project in local.projects : key => {
      repository       = project.repository
      domain           = project.domain
      record_names     = local.project_record_names[key]
      bucket_name      = module.site_bucket[key].name
      plan_role_arn    = module.site_ci_plan[key].role_arn
      preview_role_arn = module.site_ci_preview[key].role_arn
      apply_role_arn   = module.site_ci_apply[key].role_arn
      hosted_zone_id   = module.zone.zone_id
    }
  }
}

output "mirrors" {
  description = "Per-mirror repository, bucket name and CI role ARNs. The workflows derive these from the tool configuration (config/); this output is for reference."
  value = {
    for key, mirror in local.mirrors : key => {
      repository    = mirror.repository
      bucket_name   = module.mirror_bucket[key].name
      plan_role_arn = module.mirror_ci_plan[key].role_arn
      sync_role_arn = module.mirror_ci_sync[key].role_arn
    }
  }
}

output "sign_in" {
  description = "The platform's sign-in, which every private site signs in at: its user pool's ID, its token issuer and its sign-in domain (sign-in.<zone>). Null without a private site."
  value = one([
    for pool in module.sign_in_pool : {
      user_pool_id   = pool.user_pool_id
      issuer         = pool.issuer
      sign_in_domain = pool.sign_in_domain
    }
  ])
}

output "private_sites" {
  description = "Per-private-site repository, URL, bucket name, distribution, app client and sync role ARN. The deploy finds its distribution by the site's domain, and the workflow builds its role from the tool configuration (config/); this output is for reference."
  value = {
    for key, site in local.private_sites : key => {
      repository       = site.repository
      url              = module.private_site[key].url
      bucket_name      = module.private_site[key].bucket_name
      distribution_id  = module.private_site[key].distribution_id
      distribution_arn = module.private_site[key].distribution_arn
      client_id        = module.private_site[key].client_id
      sync_role_arn    = module.private_site_ci_sync[key].role_arn
    }
  }
}

output "sites_image_repository_url" {
  description = "ECR repository URL for the old jaws CLI image, for `docker push` and `docker pull`. Null without ecr.repository."
  value       = one(module.sites_image[*].url)
}

output "bots" {
  description = "Per-bot repository, CI role ARNs and state key. The workflows derive these ARNs from the tool configuration (config/); this output is for reference."
  value = {
    for key, bot in local.bots : key => {
      repository       = bot.repository
      plan_role_arn    = module.bot_ci_plan[key].role_arn
      apply_role_arn   = module.bot_ci_apply[key].role_arn
      release_role_arn = contains(local.research_projects, key) ? null : module.bot_ci_release[key].role_arn
      task_role_arn    = contains(keys(local.bot_task_types), key) ? module.bot_ci_task[key].role_arn : null
      state_key        = "project=${key}/env=prod/${key}-prod.tfstate"
    }
  }
}

output "databricks_shared_host" {
  description = "The shared-objects host workspace (null while databricks.enabled is false): the workspace-level provider host of stacks/databricks-shared."
  value = local.databricks_enabled ? {
    workspace_id  = module.databricks_shared_host[0].workspace_id
    workspace_url = module.databricks_shared_host[0].workspace_url
  } : null
}

output "databricks_datasets" {
  description = "Each onboarded dataset (datasets/) by its key: its id, external location, URL, role, and where consumers find it (catalog, schema, volume path)."
  value = {
    for key, m in module.databricks_dataset : key => {
      id                = local.onboarded_datasets[key].id
      external_location = m.external_location_name
      url               = m.url
      role_arn          = m.role_arn
      catalog           = local.onboarded_datasets[key].catalog
      schema            = local.onboarded_datasets[key].schema
      volume_path       = m.volume_path
    }
  }
}
