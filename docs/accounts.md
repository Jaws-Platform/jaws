# Alternate contacts: `jaws accounts`

AWS keeps three alternate contacts for every account, `billing`, `security` and `operations`, and sends its billing, security and operational notices to them as well as to the root email. Jaws can keep them in the account registry: `aws.contacts` is the platform's default for every account, and an account's own `contacts` overrides it one type at a time. The keys and their rules are in [README.md](../README.md#alternate-contacts-contacts).

The `accounts/` stack sets them, one `aws_account_alternate_contact` per account and managed type, from the organization's management account. Only the owner runs it, from their shell, with `jaws accounts plan` and `jaws accounts apply`. No CI role, workflow or action can: like the [identity stack](identity.md), it needs the management account's administrator credentials.

## Before the first apply

1. **The identity stack is applied.** `jaws accounts` keeps its state under its own key, `project=accounts/env=prod/accounts-prod.tfstate`, in the identity stack's owners-only bucket, `<name_root>-owner-access-state-<management account ID>`, and checks the caller the way `jaws identity` does. So `aws.access` must be configured and applied first ([docs/identity.md](identity.md)).
2. **Trusted access for AWS Account Management is enabled, once.** Setting a member account's contacts from the management account needs the organization's trusted access for the Account Management service (`account.amazonaws.com`), and the organization's all features. The management account's own contacts need neither. With the management account's administrator profile:

   ```sh
   aws organizations enable-aws-service-access --service-principal account.amazonaws.com
   aws organizations list-aws-service-access-for-organization   # lists account.amazonaws.com
   ```

   Or, in the console: **AWS Organizations** → **Services** → **AWS Account Management** → **Enable trusted access**. It is a setting of the organization, not of a stack: Jaws never turns it on itself, and the stack's plan fails with a message pointing here while it is off and any member account has a contact.

## Running it

```sh
jaws accounts plan    # what would change, by account and type; exit 2 if anything
jaws accounts apply   # the same plan, then `yes` to apply it; needs a terminal
```

Both refuse CI, any account but the registry's management account, a CI role and any session but root or an owner's session of the administrator permission set, as `jaws identity` does. The plan lists the contacts it sets, those it updates and those it stops managing, by account name, type and `<account ID>/<type>`, and never prints a contact's values.

- **The first apply overwrites.** AWS has one contact of each type per account and Jaws does not read it first: setting a type replaces whatever was there, set by hand or not.
- **A type left out is never touched.** A type set nowhere, neither in the account's own `contacts` nor in `aws.contacts`, is never read, written or cleared.
- **Removing a type stops managing it.** When a contact leaves the configuration, the plan lists it under "Stops managing (the value stays in AWS)". After `yes`, `jaws accounts apply` removes it from the state, never from AWS, plans again and applies only if that plan is exactly the sets and updates you were shown and deletes nothing. Otherwise it stops and asks you to run it again. To clear a contact, clear it in AWS yourself after it has left the configuration.
- **A replacement is never applied.** One would clear the contact before setting it again, so a plan with one stops before the prompt.

The stack's own checks, in its plan: the organization's management account is the registry's management account, the credentials are that account's, and trusted access is on when a member account has a contact. The management account's own contacts are set without an account ID, as AWS requires.
