output "managed" {
  description = "The alternate contacts Jaws manages, keyed `<account name>/<type>`: each one's account ID and type, without the contact's own values."
  value = {
    for key, c in var.contacts : key => {
      account_id = c.account_id
      type       = c.type
    }
  }
}
