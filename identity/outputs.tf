output "access_portal_url" {
  description = "The AWS access portal: where people sign in for the console, and the sso_start_url of their CLI profiles."
  value       = "https://${local.identity_store_id}.awsapps.com/start"
}

output "identity_store_id" {
  description = "ID of the Identity Center instance's identity store."
  value       = local.identity_store_id
}

output "permission_sets" {
  description = "Each role kind's permission set: its ARN, its name (the sso_role_name of a CLI profile) and its session duration."
  value       = module.access.permission_sets
}

output "role_arns" {
  description = "Each permission set's IAM role in the management account, by its exact ARN; null until IAM lists it."
  value       = module.access.role_arns
}

output "user_ids" {
  description = "Each user's identity store ID, by user name."
  value       = module.access.user_ids
}
