output "repository_uri" {
  description = "The image's public address, public.ecr.aws/<alias>/jaws: the repository variable JAWS_PUBLIC_IMAGE."
  value       = aws_ecrpublic_repository.jaws.repository_uri
}

output "role_arn" {
  description = "The publishing role's ARN: the repository variable JAWS_PUBLISH_ROLE_ARN."
  value       = module.publish_role.arn
}

output "component_repository_uris" {
  description = "Each component image's public address, public.ecr.aws/<alias>/<image>, by image name."
  value       = { for image, repository in aws_ecrpublic_repository.component : image => repository.repository_uri }
}

output "component_role_arns" {
  description = "Each component's publishing role ARN, by component: the variable PUBLISH_ROLE_ARN in that component's repository."
  value       = { for key, role in module.component_publish_role : key => role.arn }
}
