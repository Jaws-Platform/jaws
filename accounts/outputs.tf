output "managed" {
  description = "The alternate contacts this stack manages, as `<account ID>/<type>`; the values stay out of the outputs."
  value       = sort(keys(aws_account_alternate_contact.this))
}
