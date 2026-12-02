# Account contacts

Jaws can manage two kinds of account contact from the account registry: the **alternate contacts** and the **primary contact** ([below](#the-primary-contact)). Both are opt-in, both run through the same `jaws accounts` command, stack and state, and each can be configured without the other.

## Alternate contacts

AWS keeps three alternate contacts for every account, **billing**, **security** and **operations**, and sends its billing notices, security alerts (abuse reports, credential leaks, Trusted Advisor and Health security notices) and operational notices to them as well as to the root email. Jaws can keep them the same across a platform's accounts, from the account registry in `config/aws.yaml`.

It is opt-in. A platform with no `contacts` sees no change to its alternate contacts: Jaws never reads, writes or deletes them, and with no `primary_contact` either, `jaws accounts` refuses to run. Once a type is configured, Jaws owns that contact and keeps it matching the configuration.

`jaws accounts` does the work, from the owner's shell only: no CI role or workflow reaches AWS Organizations or the management account.

| Command | Does |
| --- | --- |
| `jaws accounts plan` | Shows what the configuration would change, by account and contact type, and each primary contact field it changes, old and new. Exit code 2 when anything would change. |
| `jaws accounts apply` | Plans, shows the changes, and applies that plan once you type `yes`. Needs a terminal. |

The stack itself is `accounts/` in this repository, shipped in the image at `/opt/jaws/stacks/accounts`: one `aws_account_alternate_contact` per account and type, and one `aws_account_primary_contact` per account with a primary contact, plain resources since no Jaws module family has them. It keeps its state in the owner-only bucket the identity stack manages in the management account, `<name_root>-owner-access-state-<management account ID>` ([docs/identity.md](identity.md)), under its own key, `project=accounts/env=prod/accounts-prod.tfstate`. So that bucket must exist first: set up [Identity Center access](identity.md) before contacts. The state holds every contact's name, email, address and phone, and Jaws keeps the stack's variables and plan out of its debug log.

### The keys

`aws.contacts` is the platform's default for every account in the registry, and an account's own `contacts` (beside its `account_id`, in `aws.accounts` or `aws.organizations`) overrides it one type at a time. The README's [Alternate contacts](../README.md#alternate-contacts-contacts) has the example.

| Key | Rule |
| --- | --- |
| `billing`, `security`, `operations` | Each optional and independent. Any other key is refused, so a typo such as `securty` fails `jaws validate` instead of leaving the contact unmanaged. `null` is refused too. |
| `<type>.name` | Required, not blank, at most 64 characters. |
| `<type>.title` | Required, not blank, at most 50 characters. |
| `<type>.email` | Required, an address, at most 254 characters. |
| `<type>.phone` | Required, at most 25 characters: digits, spaces and `+ - ( )`. |

An account's contact of a type is its own `contacts.<type>`, else `aws.contacts.<type>`, else unmanaged. Contacts are personal data: they belong in the hub's private `config/`, never in this repository (`tests/test_no_owner_values.py`).

### Removing a contact

Removing a type from the configuration, from an account or from the default, stops managing it and **leaves its value in AWS**. Jaws never clears a contact. The plan lists it under "Stops managing, leaving the value in AWS" and does not plan its deletion (the plan targets only the configured contacts), and `jaws accounts apply` then drops it from the stack's state, after the apply and only once you typed `yes`. To clear a contact, do it in the console after removing it here. `security: null` is refused, and kept free for an explicit deletion should one ever be needed.

Removing every contact makes `jaws accounts` refuse to run, so the last ones stay in the state until a contact is configured again; their values stay in AWS either way.

A contact whose account ID changes in the registry is replaced: Jaws deletes it in the old account and sets it in the new one. The apply's prompt names every contact it deletes or replaces.

## The primary contact

Every account has one primary contact: a full name, an optional company and website, a mailing address and a phone number. AWS uses it for account verification, recovery and business correspondence, so a wrong value can lock the owner out of recovering an account. It is a different record from the alternate contacts: one whole record per account, written all at once, which AWS can update but never delete.

It is opt-in too. With no `primary_contact` anywhere, Jaws never reads, writes or changes an account's primary contact.

`aws.primary_contact` is the platform's default for every account in the registry, and an account's own `primary_contact` (beside its `account_id`, in `aws.accounts` or `aws.organizations`) **replaces the default whole**. It never merges field by field: an account that overrides only to change the phone must give the whole contact. That keeps every account's contact complete and readable where it is written, and in the plan. The README's [Primary contact](../README.md#primary-contact-primary_contact) has the example.

| Key | Rule |
| --- | --- |
| `full_name` | Required, not blank, at most 50 characters. |
| `company_name` | Optional, at most 50 characters. |
| `website_url` | Optional, an `http://` or `https://` URL, at most 256 characters. |
| `address.line1` | Required, at most 60 characters. |
| `address.line2`, `address.line3` | Optional, at most 60 characters. |
| `address.city` | Required, at most 50 characters. |
| `address.district_or_county` | Optional, at most 50 characters. |
| `address.state_or_region` | Optional, at most 50 characters. AWS requires it for some countries, such as `US`, and refuses the apply without it. |
| `address.postal_code` | Required, at most 20 characters. |
| `address.country_code` | Required, two capital letters (ISO 3166-1 alpha-2), such as `US`. |
| `phone` | Required, at most 20 characters: digits, spaces and `+ - ( )`. |

Any other key is refused, at either level and inside `address`. AWS writes the record whole, so **an optional field the configuration leaves out is cleared in AWS** at the next apply; the plan shows it as `'<old>' -> (none)`.

### What the plan shows

For every primary contact the plan sets or updates, `jaws accounts` reads the account's current contact from AWS (`account:GetContactInformation`, only for those accounts and only to show it) and prints each field that changes, old and new, under the account:

```text
Sets, overwriting what AWS has (1):
  development: primary contact
    company_name: (none) -> 'Example Co'
    phone: '+1-555-0199' -> '+1-555-0100'
Updates (1):
  production: primary contact
    address.line2: (none) -> 'Suite 100'
```

These values are printed on the terminal only, never written to Jaws's log. The first apply of an account's primary contact sets it whatever AWS had, and the plan lists it under "Sets" with the fields it changes, or with "no field changes" when AWS already matches.

### Removing it

There is no way to delete a primary contact, and `null` is the same as leaving the block out. Removing `primary_contact` from an account that has no default, or removing the default, stops managing it: the plan lists it under "Stops managing, leaving the value in AWS", targets only the configured contacts, and `jaws accounts apply` drops it from the stack's state after the apply, so its value stays in AWS as it is. Removing an account's own `primary_contact` while a default exists moves that account to the default, which the plan shows as an update.

## One-time setup

Once, as the owner, with the management account's admin credentials:

1. Set up [Identity Center access](identity.md) and apply it once, so the owner-only state bucket exists.
2. Turn on trusted access for AWS Account Management in AWS Organizations, so the management account can write the member accounts' contacts:

   ```sh
   aws organizations enable-aws-service-access --service-principal account.amazonaws.com
   ```

   Or in the console: **AWS Organizations, Services, AWS Account Management, Enable trusted access**. The management account's own contacts, alternate and primary, don't need it; without it, the plan stops with this command in its error as soon as any member account has a contact.
3. Add `contacts`, `primary_contact` or both to the hub's `config/aws.yaml`, and run `jaws validate`.

## Running it

The commands run where `jaws identity` runs ([docs/identity.md](identity.md#running-it)), with the same credentials: the management account's admin profile, `<management>-admin`. They refuse when `GITHUB_ACTIONS` or `CI` is set, when the credentials are a CI role's, and when they aren't the management account's. With `aws.access` configured, they also accept only an owner's administrator session or the account's root user. The stack checks again at plan that the credentials are the organization's management account.

**From a checkout** of this repository, at its root, with the hub's configuration:

```sh
export JAWS_CONFIG=<hub>/config
export AWS_PROFILE=<management>-admin
aws sso login --profile "$AWS_PROFILE"
JAWS_STACK_DIR=$PWD/accounts uv run jaws accounts plan
JAWS_STACK_DIR=$PWD/accounts uv run jaws accounts apply
```

**In the hub's image**, as for `jaws identity`, pass the credentials from a temporary file outside any checkout:

```sh
creds=$(mktemp)
aws configure export-credentials --profile <management>-admin --format env-no-export > "$creds"
docker run --rm --env-file "$creds" <hub image> accounts plan
docker run --rm -it --env-file "$creds" <hub image> accounts apply
rm -f "$creds"
```

The plan names each account and alternate contact type it would change, never an alternate contact's values, and each primary contact field it would change, old and new ([What the plan shows](#what-the-plan-shows)):

```text
Sets, overwriting what AWS has (2):
  production: security
  development: security
Stops managing, leaving the value in AWS (1):
  production: operations
```

The first apply of a type sets it whatever AWS had, so check the configuration before typing `yes`.
