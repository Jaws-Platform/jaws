# Organizational email

Jaws can host a platform's mailboxes and aliases on its own domain. The hub declares them in `config/email.yaml`, under `email`. The foundation publishes the domain's mail records in the zone Jaws already owns, and `jaws email` reconciles the mailboxes and aliases with the email provider's admin API. **Zoho Mail** is the one provider in this release, behind a small provider interface.

It is **off by default**. A platform without an `email` section gets no mail records and no roles, and Jaws calls no provider. Turning it on needs a subscription with the provider and a setup by hand ([below](#turning-it-on)).

## What it is and isn't

It is email for people and identities: a person's business mailbox, role addresses such as `admin@` and `support@`, and separate identities for automation. A coding agent's GitHub account, or a bot's accounts, can each have an address and a sign-in of their own, so nothing automated signs in to a person's mailbox.

- A mailbox or an alias is one reviewed change to the hub's configuration. The hub's release applies it, and nobody presses a by-hand workflow.
- Every mail record in the zone is the foundation's, and shows in its plan.
- An existing organization is adopted in place: its mailboxes keep their mail and their passwords.
- Jaws holds no mailbox password. The credential that provisions mailboxes signs in to none of them.

It is not:

- **Application mail.** Sending from an application (SES, transactional or marketing mail) is a different feature.
- **A way to read or send mail.** Jaws has no operation that does either, and no agent's mailbox credential lives in Jaws.
- **A way to move mail between providers**, delete mailboxes, or buy licenses ([what Jaws never does](#what-jaws-adopts-refuses-reports-and-never-does)).
- **Groups, catch-all addresses, forwarding, several domains, a subdomain or a domain alias.** An alias covers a role address with one reader.
- **Mail client or sign-in policy.** IMAP, POP and multi-factor sign-in are set by hand in the provider's console.
- **A creator of DKIM selectors.** The owner generates one in the console. Jaws publishes it, verifies it and checks it.
- **A scheduled drift check.** Every hub pull request's email plan is the drift report.

## Turning it on

By hand, once, by the organization's owner:

1. Create the Zoho organization for the domain, **in the US data center**, choose the plan, and buy a license for each mailbox. Turn on multi-factor sign-in for the administrator now: turning it on later can revoke the credentials made in step 3. In Zoho's sign-up wizard, skip its DNS steps (or delete any record it had you add): the foundation refuses an MX or TXT record that already exists in the zone, and it publishes these records itself.
2. On a branch of the hub, add `config/email.yaml` with the provider's block and no mailboxes. Point the commands at that checkout: `export JAWS_CONFIG=<hub>/config`.
3. Register a Self Client in Zoho's API console. With `JAWS_CONFIG=<hub>/config` still set and the administrator profile of the platform's account, generate a grant code with the read scopes and run `jaws email credentials set read`, then the same with the write scopes for `write` ([credentials](#credentials-and-the-scopes-to-grant)). The command reads the data center from the section, so the file comes first, on a branch if nowhere else.

Then two hub pull requests:

4. **Turn it on.** Open the branch as a pull request. The Terraform plan shows the MX, SPF, verification and DMARC records, and the two roles. The email plan is skipped, since its role doesn't exist yet. The release creates them, and its email apply verifies the domain. It creates no mailbox: the section declares none.
5. **DKIM, mailboxes and aliases.** Generate a 2048-bit DKIM selector in Zoho's console. Add its value under `zoho.dkim`, and declare the mailboxes and aliases, the administrator's own included. This pull request's email plan shows, before the merge, which mailboxes it adopts and which it creates. Its release publishes the key, verifies it and creates them.

So no mailbox is created before a plan has shown it.

By hand, after that: set each new mailbox's password in the console, turn on its multi-factor sign-in, and turn on IMAP for a mailbox that a mail client reads. Raise `dmarc.policy` once the reports look right.

## The `email` keys

```yaml
email:
  provider: zoho
  domain: example.com            # the dns zone (config/sites.yaml)

  mailboxes:                     # each is a seat at the provider, with its own sign-in
    owner:                       # owner at example.com
      display_name: Example Owner
    agent:
      display_name: Example Agent

  aliases:                       # extra addresses on a mailbox: no seat, no sign-in
    admin: owner                 # mail for admin is delivered to owner
    support: owner

  spf:
    include: []                  # other services that send mail as the domain

  dmarc:
    policy: none                 # none | quarantine | reject
    reports: admin               # optional

  zoho:                          # what Zoho issued for this organization; none of it is secret
    datacenter: us
    organization_id: "10000001"
    verification: zoho-verification=zb00000000.zmverify.zoho.com
    dkim:
      mail1: "v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8A..."
```

| Key | Default | Rule |
| --- | --- | --- |
| `provider` | required | `zoho`. The block named after the provider is required, and no other provider's block may be present. |
| `domain` | required | The domain the addresses are on. It must be `dns.zone` in this release. |
| `mailboxes.<name>` | `{}` | The local part of the address: lowercase letters, digits, `.`, `_` and `-`, starting and ending with a letter or digit. A section may declare none, which is how it starts. |
| `mailboxes.<name>.display_name` | required | The name mail from the mailbox carries. |
| `mailboxes.<name>.disabled` | `false` | `true` blocks sign-in. The mailbox, its mail and its aliases are kept. On Zoho it also refuses new mail for it. Refused on an administrator. |
| `aliases.<name>` | `{}` | The name of a declared mailbox. An alias can't point at another alias, or share a mailbox's name. |
| `spf.include` | `[]` | Other services that send mail as the domain, as lowercase SPF `include` domains. They come before `~all`. |
| `dmarc.policy` | `none` | `none` only reports. `quarantine` and `reject` need a DKIM selector in the file, and the email plan fails while the provider doesn't report SPF and DKIM as verified. |
| `dmarc.reports` | none | The mailbox or alias that receives the aggregate reports (`rua`). |
| `zoho.datacenter` | required | `us` in this release. It decides the API's host, the MX names and the SPF include. |
| `zoho.organization_id` | required | The organization's ID, as Zoho's admin console shows it: 1 to 19 digits. Jaws refuses to run against any other organization. |
| `zoho.verification` | required | The TXT value Zoho shows for the domain's verification, as it is (`zoho-verification=zb<token>.zmverify.zoho.com`). |
| `zoho.dkim.<selector>` | `{}` | The TXT value Zoho generated for the selector, as it is. It starts with `v=DKIM1;`. Without one, mail isn't signed, and the plan says so. |

The common keys say what the platform wants: addresses, and how strict the domain's policy is. The provider's block holds what that provider issued. Nothing in the file is a secret.

Three things about its shape are deliberate:

- **No `enabled` key.** The section's presence is the switch, as it is for `monitoring`.
- **No switches for SPF and DKIM.** A domain that hosts mail always gets MX and SPF, and gets DKIM as soon as the key is in the file. The large receivers junk or refuse mail from a domain without them.
- **Maps, not lists.** Mailboxes and aliases are keyed by name, as `aws.access.users` is.

Jaws refuses a configuration, before it touches anything, that:

- declares a name twice across `mailboxes` and `aliases`;
- repeats a key anywhere in the tool configuration. YAML keeps the last of two equal keys without a word, in the CLI's loader and in Terraform's alike, so the loader refuses one in every section;
- names a mailbox or alias that YAML 1.1 reads as a boolean (`yes`, `no`, `on`, `off`, `y`, `n`): Terraform would read it as `true` or `false`;
- exceeds the provider's limits. On Zoho that is more than 29 aliases on a mailbox, and any mailbox or alias named `abuse` or `postmaster`, which Zoho allows only as groups;
- asks for what the provider can't do, such as mailboxes from a forwarding-only provider, naming the capability;
- defines in `dns.txt_records` what `email` owns: an SPF value at the domain, `_dmarc`, or a declared DKIM selector's name. Two SPF records make every SPF check fail;
- keys a project `email`. `email` is a reserved project key, since a project with that key would take this feature's role names, and the plan role reads the parameters under `/<name_root>/email/`.

## The records the foundation builds

With an `email` section, the foundation adds these to the zone, through the `hosted-zone` module:

| Record | Name | Value |
| --- | --- | --- |
| MX | the domain | The provider's hosts and priorities. For Zoho's US data center: `10 mx.zoho.com`, `20 mx2.zoho.com`, `50 mx3.zoho.com`. |
| TXT | the domain | **One record set** holding whatever `dns.txt_records["@"]` holds, then the SPF value (`v=spf1 include:zohomail.com ~all`, with any `spf.include` before `~all`), then `zoho.verification`. |
| TXT | `<selector>._domainkey` | Each `zoho.dkim` value, split into strings of 255 characters. |
| TXT | `_dmarc` | `v=DMARC1; p=<policy>`, with `rua=mailto:` the `reports` address when one is set. |

- **The apex is one record set.** SPF, the provider's verification token and any `dns.txt_records["@"]` value are one Route 53 record set, so they are one resource.
- **A provider's fixed records are the product's.** The MX names and the SPF include for a data center are constants that ship with Jaws (`src/jaws/email/catalog.py`), from the provider's own documentation. The foundation (`foundation/email.tf`) derives every record in HCL from the configuration and the same table, so it still plans from the configuration alone. A test holds the two equal.
- **An existing record is refused, never overwritten.** None of these records sets `allow_overwrite`. `jaws platform plan foundation` compares each record set its plan would create with the zone, and fails the pull request, naming the record, when one is already there. For an MX record the message says what that means: mail for the domain is hosted somewhere else, and Jaws doesn't move mail between providers. If the plan role can't read the zone, the check fails too, naming the error code and never its message. Exit code 3.
- **A site at the zone's apex can't change them.** A site's apply role is limited to A, AAAA and CNAME records, so no site's role can write an MX or TXT record.
- **Two CI roles**, as monitoring has: `<name_root>-email-ci-plan`, trusted for the hub's pull requests, and `<name_root>-email-ci-apply`, trusted for the hub's `prod` and `prod-rollout` environments. Each reads one credential ([below](#credentials-and-the-scopes-to-grant)), and neither can change anything in the account.

Removing the section removes the records ([giving it up](#giving-it-up)).

## The commands

| Command | Role it expects | What it does |
| --- | --- | --- |
| `jaws email plan` | `email-ci-plan` | Compare the section with the provider, and write the plan comment and the outputs `result` (`no-changes`, `changes` or `failed`) and `changes=true\|false`. It writes nothing at the provider. |
| `jaws email apply` | `email-ci-apply` | Plan, refuse what a plan refuses, then apply the changes in order, and write the run summary. Output `result`: `applied`, `no-changes` or `failed`. |
| `jaws email status` | the owner's shell | The plan's view as tables: the domain's state, licenses, managed mailboxes, the mailboxes Jaws doesn't manage, the next apply's changes, refusals and the DKIM lines to paste. Read-only. |
| `jaws email credentials set read\|write` | the owner's shell | Print the scopes to grant, prompt (no echo for the secrets) for the client ID, the client secret and a one-time grant code, exchange the code, check its scopes, and store the credential. |
| `jaws email credentials check` | the owner's shell | Whether each credential is stored and still works. It never prints a value. |
| `jaws config env --email` | none | Print `email=configured\|absent`, the gate the hub's workflows read. |

Exit codes:

| Command | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| `plan` | no changes, or changes | the plan refuses, or the provider failed | no `email` section | the wrong role, or the credential is missing or unreadable |
| `apply` | applied, or no changes | the plan refuses (nothing was written), or the provider failed | no `email` section | the wrong role, or the credential is missing or unreadable |
| `status` | always, even with refusals | the provider failed | no `email` section | not the platform's account, or the credential is missing |
| `credentials set` | stored | Zoho refused or expired the grant code, or the write to SSM failed | no `email` section, or the kind isn't `read` or `write` | not the platform's account, an empty answer, or scopes that are wrong (nothing is stored) |
| `credentials check` | both credentials work | | no `email` section | either credential is missing or doesn't work, or SSM can't be asked (access denied) |

The owner's-shell commands need the administrator profile: `status` and `check` decrypt a SecureString, which the read-only role is denied. They run in `us-east-1`, where the CI roles read the credentials. They check only the account, not the kind of credentials: unlike `jaws identity`, they don't refuse CI credentials.

### What a plan compares, and what an apply does

An apply plans again first, and refuses whatever a plan refuses. There is no state: every run reads the provider again, so a run that stopped partway is finished by the next one. In this order:

1. **The domain.** It must be in the organization named by `zoho.organization_id`. An apply asks the provider to verify ownership, then enables mail hosting and verifies MX, SPF and each declared DKIM selector, and makes the first declared selector the default (the others are published and verified, not made the default). A selector that doesn't verify yet is not made the default and is retried at the next release. Ownership is asked again every 20 seconds for at most 180 seconds, which the release's concurrency group holds, so a rollback queues behind it. If it's still unverified the apply stops with "re-run the job", before anything else is written, and the next run picks up there. A record that fails its check is logged as a warning, and the mailbox steps still run.
2. **Mailboxes to create.** A declared mailbox the provider doesn't have is created as a plain member, never an administrator, with a random 24-character password that Jaws never stores, logs or prints. The owner sets its real password in the provider's console.
3. **Display names** that differ are updated.
4. **Aliases.** A declared alias is added. On a declared mailbox the aliases are exactly the declared ones, so an alias that isn't declared is removed. An alias moved to another declared mailbox is removed from the old one and added to the new. Removals run last.
5. **`disabled`.** A mailbox is disabled or enabled to match. Disabling removes nothing: its mail, aliases and memberships stay (the adapter asks Zoho to keep them).

A second apply changes nothing. A mailbox or alias that already exists when a create or an add runs is taken as done, so two overlapping runs create nothing twice.

## The plan comment

`jaws email plan` writes the same branded sticky comment as the other plans, under the header `email-plan`:

| Plan | Alert |
| --- | --- |
| No changes | `NOTE`: the release will change nothing at the provider |
| Mailboxes created, display names changed, aliases added or moved, a mailbox enabled, a domain step | `WARNING`, with the counts and a row for each change |
| Any alias removed or mailbox disabled | `CAUTION`, naming each: mail for those addresses will be refused |
| A refusal | `CAUTION`, with each reason, and the check fails |
| The plan failed | `CAUTION`, with the redacted error of Jaws's own errors ("unexpected error, see the run log" for any other), and the check fails |

Below the alert, the comment shows the changes, the domain's state as the provider sees it (ownership, mail hosting, MX, SPF, each DKIM selector, DMARC), the licenses in use, free and bought when the provider says, and the count of mailboxes it leaves alone. When the provider has a DKIM selector that the section lacks, the comment prints a `zoho:` / `dkim:` block to paste. A long comment drops change rows and counts them.

The comment names only addresses the section declares. An address outside it, such as a mailbox Jaws doesn't manage that a refusal mentions, shows as "another mailbox".

## What Jaws adopts, refuses, reports and never does

- **Adopted by name.** A declared mailbox that already exists is managed from then on. Adoption changes only what the plan shows: a display name, aliases, `disabled`. Its mail and its password aren't touched. The organization's first mailbox, which its administrator created at sign-up, is adopted this way.
- **Refused, with the plan failing:**
  - a declared address that is already an alias of a mailbox the section doesn't declare, or a declared alias that is another undeclared mailbox's own address
  - a declared mailbox that is currently an alias of a declared mailbox (remove the alias first)
  - more new mailboxes than the organization has free licenses for, where the provider reports them. Jaws never buys one
  - a DKIM selector that the provider lacks, or whose value differs from the provider's
  - `zoho.verification` differing from the provider's, or a domain that isn't in the organization
  - a `dmarc.policy` above `none` while SPF or no declared DKIM selector is verified
  - `disabled: true` on an administrator
- **Reported, and left alone.** Mailboxes on the domain that the section doesn't declare are counted in the plan and named by `jaws email status`. Jaws never changes one. Removing a mailbox from the section only moves it here.
- **Never.** Jaws has no operation that deletes a mailbox, a domain or an organization, resets a password, changes a role or a sign-in setting, reads or sends mail, or buys a license. The provider interface has no delete, so no adapter can add one. To retire a mailbox, set `disabled: true`. Deleting it is done by hand, in the provider's console.

## Credentials and the scopes to grant

Jaws keeps secrets in SSM SecureStrings that the owner sets from their shell. Email does the same, in `us-east-1`. Nothing in Jaws uses AWS Secrets Manager here.

| Credential | Parameter | Read by | Scopes |
| --- | --- | --- | --- |
| `read` | `/<name_root>/email/credentials/read` | the plan role | `ZohoMail.organization.accounts.READ`, `ZohoMail.organization.domains.READ`, `ZohoMail.organization.subscriptions.READ` |
| `write` | `/<name_root>/email/credentials/write` | the apply role | the read scopes, and `ZohoMail.organization.accounts.CREATE`, `ZohoMail.organization.accounts.UPDATE`, `ZohoMail.organization.domains.UPDATE` |

- **Each credential is one SecureString**: a line of JSON with the client's ID and secret, the refresh token and the scopes it was granted.
- **Neither can delete.** Zoho's scopes split by verb, and neither credential holds a `DELETE` scope. `credentials set` refuses a credential that holds one (any scope with `DELETE` in it), that grants every verb (`.ALL`), that holds a scope its kind doesn't need, or that lacks one it does, and stores nothing. If Zoho's answer doesn't list the scopes, it warns and stores the credential anyway.
- **A pull request can read, never write.** The plan role may read the first parameter and the apply role the second, so nothing that runs on a pull request can change a mailbox.
- **Nothing else stores them.** They aren't in the configuration, in Terraform state or in a workflow's secrets. The refresh token doesn't expire. Each run trades it for an hour-long access token, made once and kept in memory.
- **Each secret part is masked on its own.** The client secret, the refresh token and the access token are each masked, as `::add-mask::` lines on a runner and in the logger's filter, which covers the uploaded `.jaws/` log. No request body is logged, and a provider's error text is redacted before it reaches a log, a comment or an annotation.

To make one, in Zoho's API console register a Self Client, generate a one-time code with exactly the scopes above (the command prints them), and run `jaws email credentials set <read|write>` before the code expires, in a few minutes. Do it for each kind.

A credential can die. Changing the administrator's password, or turning on its multi-factor sign-in, can revoke the tokens that administrator granted. `credentials check` and the plan say so ("set it again with `jaws email credentials set`"), and the fix is to set the credential again.

## Security

- **The write credential is stronger than what Jaws does with it.** `UPDATE` also resets passwords and changes roles, and Zoho can't grant less. Three things bound it: it has no `DELETE` scope; only the apply role reads it, and that role trusts only the `prod` environment of the hub, which the hub's own settings limit to `main`; and whoever can use that role can already use the foundation's apply role, which can repoint the domain's MX record and so receive its mail.
- **A pull request can read, never write.** Its credential lists the organization's users, domains and subscription, and can't read mail.
- **No mailbox password is Jaws's.** Nothing Jaws stores signs in to a mailbox. Creation uses a random password that is never kept.
- **No mail record is anyone else's.** The foundation owns every record above, a check refuses a record that already exists, and no site's role can write MX or TXT.
- **What's public.** A hub's configuration names every managed address and display name, and a public hub publishes them. The plan comment names only what the section declares, and counts the rest. For a platform that wants its addresses private, the answer is a private hub.
- **Email is account recovery.** Whoever controls a mailbox can reset the accounts registered to it. The provider's administrator account needs multi-factor sign-in, which is set by hand.
- **Redirects aren't followed.** The adapter never resends a request, its authorization header included, to another address. A redirect is a failure.

## Costs

- **AWS: nothing new is billed.** The records live in the zone the platform already has, the parameters are standard SSM parameters, and roles are free.
- **The provider: a seat for each mailbox.** Aliases are free. On Zoho, Mail Lite 5 GB was US$1 a user a month, billed yearly, before tax when this was written: US$36 a year for three mailboxes. Check Zoho's price list. Licenses are bought by hand, one for each user, and creating a user without a free license fails. Where the provider reports them, the plan shows the licenses in use and free, and fails a pull request that needs one the organization doesn't have.

The subscription isn't on the cost dashboards, which would need a fixed-cost source in `terraform-aws-jaws-monitoring` ([monitoring.md](monitoring.md)).

## Giving it up

Removing the `email` section removes its records, which the foundation's plan flags with `CAUTION`, and mail for the domain then bounces. The mailboxes, their mail and the subscription stay as they are until the owner cancels them with the provider. The two roles go too, and the stored credentials stay in SSM until the owner deletes them.

To retire one mailbox, set `disabled: true`. To stop managing it, remove it from the section: it stays at the provider, reported as not managed.

## Zoho Mail

The facts Jaws relies on, read from Zoho's documentation on 2026-11-30:

- **The documented admin API covers all of it.** It lists, creates, renames, enables and disables users, adds and removes aliases, and reads and verifies a domain's ownership, MX, SPF and DKIM. The DKIM public keys and the verification code are readable, which is how the plan checks the section's values. No browser automation and no undocumented API is used.
- **Signing in without a browser.** A "Self Client" issues a one-time code, valid for a few minutes, that is exchanged for a refresh token.
- **Scopes split by verb only**, so the write credential can do more than Jaws does ([security](#security)).
- **The US data center only.** Zoho documents the MX and SPF values for the US only, and says they differ elsewhere. `include:zohomail.<tld>` isn't safe to build by pattern: not every such domain is Zoho's. Another data center is added once its values are read from its admin console. A `zoho.datacenter` other than `us` is refused.
- **Aliases are free.** A mailbox holds 30 addresses, its own included, so 29 aliases.
- **A failed check answers `200`.** Zoho reports a verification that didn't pass in the body of a successful response, so the adapter reads the body, never the status alone. A failure reported inside a `200` is a failure.
- **Limits the adapter respects.** 30 API requests a minute, with a lockout past it: the adapter starts a request at least 2.1 seconds after the last. 10 access tokens in 10 minutes for the administrator who granted them, a limit the plans and the release's apply share. A run makes one token and reuses it. A throttled plan says so and is re-run, and an apply waits 60 seconds and tries again, up to three times.
- **Disabling can strip.** Zoho's disable call can also remove a user's aliases, group memberships and forwarding, and enabling doesn't put them back. The adapter always asks for them to be kept.
- **IMAP** works on paid plans only, and is off for each user until switched on.
- **The organization's ID is in the file** because reading it from the API needs a scope Zoho documents for its partners.
- **Zoho's API reference contradicts itself in places**: the spelling of some `mode` values, and the type of a status field. That is why the next section exists.

## Before the first apply

Some of Zoho's behaviour isn't settled by its documentation, and the adapter was written and tested against recorded responses shaped as the reference's samples, not a real organization. Before the first apply, check each of these against the real organization. `jaws email status` is the read-only way: it reads the organization with the read credential and writes nothing. Run it first, then read its tables and the first pull request's email plan before the merge that creates anything.

1. **The admin API works on the plan you bought.** Zoho says only that plans and permissions "determine the availability of the API". `credentials check` and `status` fail clearly if it doesn't.
2. **The token answer lists the granted scopes.** `credentials set` needs it to refuse a `DELETE` scope. If it doesn't, the command warns, and the scopes are whatever you chose in the console: check them there.
3. **The separator of those scopes**, space or comma. The adapter reads either.
4. **How the administrator's own mailbox shows through the API**, before and after the domain is verified. `status` lists it, and the plan shows whether it is adopted.
5. **How a disabled user appears in the listing.** The adapter reads `enabled`, else `status`, else `mailboxStatus`, and a user with none of them counts as enabled. A mailbox that stays "enabled" in the plan after a disable is this.
6. **The license counts.** The reference's subscription sample holds no counts, so the plan can't check licenses and shows none until the real answer is read (`_parse_licenses` in `src/jaws/email/zoho.py` is the one function to change). Until then, check the free licenses by hand before declaring a mailbox. A short count shows as a creation failure.
7. **What Zoho answers past its rate limit**: the status code and the body. The adapter treats 429, "too many requests" and "access denied" as a throttle.
8. **What Zoho answers to creating an existing user or adding an existing alias.** The adapter takes the phrase "already exists" as done. A different wording would fail the apply instead of finishing it.
9. **What it answers for a domain that isn't in the organization.** A 404, or a not-found phrase, reads as absent. Anything else is an error.
10. **The spelling of `verifySpfRecord`.** The text says one, the sample another, and the adapter sends the text's.
11. **That `updateDisplayName` exists** with `displayName` and `zuid` in the body, and that **`deleteEmailAlias`** takes what `addEmailAlias` does. The first plan with a display-name change or an alias removal shows whether they work.
12. **That `zuid` and `dkimId` are accepted as strings**, as the samples send them.
13. **That a listing page of 50 is honoured.** The adapter pages until an empty page, and refuses a server that ignores `start`, so a lower cap costs requests and not users.
14. **Whether a DKIM selector can be generated before the domain is verified.** If it can, the setup is one pull request.
15. **Whether making a verified selector the default is all it takes for mail to be signed.** The console has an "Enable DKIM" step that the API doesn't name. Send a mail to an outside account and read its headers.
16. **Whether Zoho's SPF check accepts `~all`.** Its help shows `-all` and says `~all` is accepted.
17. **Whether a disabled user still uses a license.**
18. **That the hub's zone has no MX, apex TXT or `_dmarc` record today.** The check for an existing record answers it on the first pull request.

The first apply on a new organization should be the setup's step 4, which creates no mailbox: it confirms the token, the domain and the checks before step 5 declares anything.
