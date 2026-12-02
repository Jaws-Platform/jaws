output "managed" {
  description = "The alternate contacts Jaws manages, keyed `<account name>/<type>`: each one's account ID and type, without the contact's own values."
  value = {
    for key, c in var.contacts : key => {
      account_id = c.account_id
      type       = c.type
    }
  }
}

output "managed_primary" {
  description = "The primary contacts Jaws manages, keyed by account name: each one's account ID, without the contact's own values."
  value       = { for name, c in var.primary_contacts : name => { account_id = c.account_id } }
}
