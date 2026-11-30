# Organizational email: mailboxes, aliases and mail records from the hub

**Status.**
- Designed in [#374](https://github.com/Jaws-Platform/jaws/issues/374), which is this document's source; the research notes are its first comment.
- On 2026-11-30 the owner asked for #374 to be built autonomously. The issue's proposals stand as decided, and the answers to its open questions below are **my calls**, made under that go-ahead. The owner can change any of them.
- The plans are in `docs/superpowers/plans/2026-11-30-email-00-roadmap.md`.

## Decided

The issue's seven open questions, answered with its proposals:

1. **The apply runs at the hub's release**, as the job `Email apply (<tag>)`, last in the release.
2. **`Email plan` isn't a check a hub has to require.** The file's own rule (a stricter `dmarc.policy` needs a DKIM selector) always holds.
3. **A public hub publishes every managed address.** Accepted, as for sites' domains.
4. **DKIM selectors are made by hand** in the provider's console. Jaws publishes, verifies and checks them.
5. **SPF ends in `~all`.** DMARC carries the policy.
6. **A disabled mailbox refuses new mail** (Zoho's `blockIncoming`), and keeps its mail, aliases and memberships.
7. **No scheduled check** in this version.

Two more calls, about the build:

- **No new commit scope.** The work fits `cli`, `foundation`, `workflows` and `repo`, as mirror projects did.
- **Each credential is one SecureString**, a JSON document with the client's ID and secret, the refresh token and the scopes it was granted. The client secret, the refresh token and every access token are masked one by one.

## Problem

A platform's organization needs addresses on its own domain: a person's business mailbox, role addresses such as `admin@` and `support@`, and separate identities for automation. A coding agent's GitHub account and a bot's accounts each need an address of their own, with their own sign-in, so that nothing automated signs in to a person's mailbox.

Jaws owns the domain's zone (`dns.zone`) and can't host mail on it:

- **The zone can't carry mail records.** The foundation builds the zone with the `hosted-zone` module, which creates a CAA record and TXT records and nothing else. There is no MX record, and a TXT string over 255 characters is refused, which rules out a 2048-bit DKIM key.
- **A record made by hand collides with the zone's owner.** Nobody reviews it, no plan shows it, and the foundation's apply fails if it later creates the same name. The apex is the sharp case: SPF, a provider's verification token and any `dns.txt_records["@"]` value are one Route 53 record set, so they have to be one resource.
- **Mailboxes live in a console.** Who has one, which aliases point where, and whether the domain still passes SPF, DKIM and DMARC is recorded nowhere, reviewed by nobody, and checked by nothing.

The first need is JWall Engineering's, on `jwall.engineering`: its owner's mailbox, one for the coding agent's GitHub account and one for the Braveheart Chess bot's accounts (`jimmy`, `agent` and `braveheart`), with `admin` and `support` as aliases of the first.

## Proposal

Add **organizational email** to Jaws: the hub declares the mailboxes and aliases on its domain, Jaws publishes the mail records in the zone it already owns, and reconciles the mailboxes and aliases through the email provider's admin API. **Zoho Mail** is the first provider, behind a small provider interface.

It is **off by default**. A platform without an `email` section gets no records and no roles, and Jaws calls no provider. Turning it on means a subscription with the provider and a setup by hand, so it's for platforms that want it.

This is email for people and identities. Sending mail from applications (SES, transactional or marketing mail) is a different feature, and not this one.

This is the tracking issue. The per-repository tasks are under "Work breakdown".

**Goals**

- A mailbox or an alias is one reviewed change to the hub's configuration, applied by the hub's release. Nobody presses a by-hand workflow.
- Every mail record in the zone is the foundation's, shown in its plan.
- Jaws never deletes a mailbox, and can't: its credential doesn't hold the permission.
- An existing organization is adopted in place: its mailboxes keep their mail and their passwords.
- Jaws holds no mailbox password. The credential that provisions mailboxes signs in to none of them.
- A second provider is an adapter and a block of settings, not a second feature.

**The interface: the hub's `config/email.yaml`**

A new section, `email`. Leaving it out turns the feature off.

```yaml
email:
  provider: zoho                 # the one provider in this release
  domain: example.com            # the dns zone (config/sites.yaml)

  mailboxes:                     # each is a seat at the provider, with its own sign-in
    owner:                       # owner at example.com
      display_name: Example Owner
    agent:
      display_name: Example Agent
    bot:
      display_name: Example Bot

  aliases:                       # extra addresses on a mailbox: no seat and no sign-in of their own
    admin: owner                 # mail for admin is delivered to owner
    support: owner

  dmarc:
    policy: none                 # none | quarantine | reject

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
| `mailboxes.<name>` | `{}` | The local part of the address: lowercase letters, digits, `.`, `_` and `-`. A section may declare none, which is how it starts (see "Setting it up"). |
| `mailboxes.<name>.display_name` | required | The name mail from the mailbox carries. |
| `mailboxes.<name>.disabled` | `false` | `true` blocks sign-in. The mailbox, its mail and its aliases are kept. On Zoho it also refuses new mail for it. |
| `aliases.<name>` | `{}` | A declared mailbox's name. An alias can't point at another alias, or share a mailbox's name. |
| `spf.include` | `[]` | Other services that send mail as the domain, as SPF `include` domains. |
| `dmarc.policy` | `none` | `none` only reports. `quarantine` and `reject` need a DKIM selector in the file, and the email plan fails while the provider doesn't report SPF and DKIM as verified. |
| `dmarc.reports` | none | The mailbox or alias that receives the aggregate reports (`rua`). |
| `zoho.datacenter` | required | `us` in this release. It decides the API's host, the MX names and the SPF include. |
| `zoho.organization_id` | required | The organization's ID, as Zoho's admin console shows it. Jaws refuses to run against any other organization. |
| `zoho.verification` | required | The TXT value Zoho shows for the domain's verification, as it is. |
| `zoho.dkim.<selector>` | `{}` | The TXT value Zoho generated for the selector, as it is. Without one, mail isn't signed, and the plan says so. |

The common keys say what the platform wants: addresses, and how strict the domain's policy is. The provider's block holds what that provider issued: its region, its organization, its verification value and its keys. Nothing in the file is a secret.

Three things about its shape are deliberate:

- **No `enabled` key.** The section's presence is the switch, as it is for `monitoring`.
- **No switches for SPF and DKIM.** A domain that hosts mail always gets MX and SPF, and gets DKIM as soon as the key is in the file. The large receivers junk or refuse mail from a domain without them.
- **Maps, not lists.** Mailboxes and aliases are keyed by name, as `aws.access.users` is.

Validation the CLI and the foundation enforce, before anything is touched:

- A name is declared once across `mailboxes` and `aliases`, compared without case.
- A repeated key is refused. YAML keeps the last of two equal keys without a word, in the CLI's loader and in Terraform's alike, so the CLI's loader starts refusing one, in every section.
- A name that YAML 1.1 reads as a boolean (`yes`, `no`, `on`, `off`, `y`, `n`) is refused: Terraform would read it as `true` or `false`.
- A provider's limits hold: on Zoho, at most 29 aliases on a mailbox, and no mailbox or alias named `abuse` or `postmaster`, which Zoho allows only as groups.
- `dns.txt_records` can't define what `email` owns: an SPF value at the domain, `_dmarc`, or a declared DKIM selector's name. Two SPF records make every SPF check fail.
- **`email` becomes a reserved project key**, refused by the schema. A project keyed `email` would take this feature's role names, and its plan role, which runs on pull requests, reads the parameters under `/<name_root>/email/`. `monitoring` is reserved by a test alone today.
- The new section is added to `SECTION_FILES`, and `email` to `RESERVED_KEYS`, in the hub's tests.

**What the foundation builds**

With an `email` section, the foundation adds these to the zone, through `hosted-zone`:

| Record | Name | Value |
| --- | --- | --- |
| MX | the domain | The provider's hosts and priorities. For Zoho's US data center: `10 mx.zoho.com`, `20 mx2.zoho.com`, `50 mx3.zoho.com`. |
| TXT | the domain | **One record set** holding the SPF value (`v=spf1 include:zohomail.com ~all`, with any `spf.include` before `~all`), `zoho.verification`, and whatever `dns.txt_records["@"]` holds. |
| TXT | `<selector>._domainkey` | Each `zoho.dkim` value, split into strings of 255 characters. |
| TXT | `_dmarc` | `v=DMARC1; p=<policy>`, with `rua=mailto:` the `reports` address when one is set. |

- **The module grows two things**, in `terraform-aws-jaws-static-site`: an `mx_records` input, and TXT values longer than 255 characters, which it splits itself.
- **A provider's fixed records are the product's, not the hub's.** The MX names and the SPF include for a data center are constants that ship with Jaws, from the provider's own documentation. The foundation derives every record in HCL, from the configuration and that table, so it still plans from the configuration alone. The CLI repeats only the validation rules, and a test holds the two equal, as one does for the Databricks names.
- **An existing record is refused, never overwritten.** None of these records sets `allow_overwrite`. `jaws platform plan foundation` compares each record set its plan would create with the zone, which its plan role can already list, and fails the pull request when one is already there. For an MX record the message says what that means: mail for the domain is hosted somewhere else, and Jaws doesn't move mail between providers. This is the CLI's first call to Route 53: the image's pruned AWS SDK gains the service, and the plan keeps its planfile to read the creates from, as `jaws identity` does.
- **Two CI roles**, as monitoring has: `<name_root>-email-ci-plan`, trusted for the hub's pull requests, and `<name_root>-email-ci-apply`, trusted for the hub's `prod` environment. Each holds one policy of a new `ci-policies/email` pair in `terraform-aws-jaws-ci`, which reads its one credential, beside the hub image's pull policy that every platform role holds. Neither can change anything in the account.

**Mailboxes and aliases: the reconcile**

Mailboxes aren't Terraform's. No dependable Terraform provider for Zoho Mail exists (see the alternatives), and a mailbox must never be destroyed because a state file says so. So `jaws email plan` and `jaws email apply` compare the section with what the provider has, as `jaws mirror` compares a repository with a bucket. There is no state: every run reads the provider again, so a run that stopped partway is finished by the next one.

What a plan compares, and what an apply does, in this order:

1. **The domain.** It must be in the organization named by `organization_id`. An apply asks the provider to verify it against the zone's records: ownership, MX, SPF, and each DKIM selector, which it then makes the default. It waits a few minutes at most for a record the release has just created, then stops, and a re-run picks up there. Nothing below runs for a domain that isn't verified.
2. **Mailboxes to create.** A declared mailbox the provider doesn't have is created as a plain member, never an administrator, with a random password that Jaws never stores, logs or prints. The owner sets its real password in the provider's console.
3. **Display names** that differ are updated.
4. **Aliases.** A declared alias is added. On a declared mailbox the aliases are exactly the declared ones, so an alias that isn't declared is removed. Removals run last.
5. **`disabled`.** A mailbox is disabled or enabled to match. Disabling removes nothing: its mail, aliases and memberships stay.

An apply plans again first, and refuses whatever a plan refuses.

What Jaws adopts, refuses, reports and never does:

- **Adopted by name.** A declared mailbox that already exists is managed from then on. Adoption changes only what the plan shows: a display name, aliases, `disabled`. Its mail and its password aren't touched. The organization's first mailbox, which its administrator created at sign-up, is adopted this way.
- **Refused, with the plan failing:**
  - a declared address that is already another mailbox's alias, or a group's
  - more new mailboxes than the organization has free licenses for. Jaws never buys one
  - a DKIM selector whose value differs from the provider's
  - a `dmarc.policy` above `none` while SPF or DKIM isn't verified
  - `disabled: true` on an administrator
- **Reported, and left alone.** Mailboxes on the domain that the section doesn't declare are counted in the plan and named by `jaws email status`. Jaws never changes one. Removing a mailbox from the section only moves it here.
- **Never.** Jaws has no operation that deletes a mailbox, a domain or an organization, resets a password, changes a role or a sign-in setting, reads or sends mail, or buys a license. To retire a mailbox, set `disabled: true`. Deleting it is done by hand, in the provider's console.

**The plan comment**

`jaws email plan` writes the same branded sticky comment as the other plans, under the header `email-plan`:

| Plan | Alert |
| --- | --- |
| No changes | `NOTE`: the release will change nothing at the provider |
| Mailboxes created, display names, aliases added, a mailbox enabled | `WARNING`, with the counts and a row for each |
| Any alias removed or mailbox disabled | `CAUTION`, naming each: mail for those addresses will be refused |
| A refusal, or the plan failed | `CAUTION`, with the reason, and the check fails |

Below the alert, the comment shows the domain's state as the provider sees it (ownership, MX, SPF, each DKIM selector, DMARC), the licenses in use and free, and the count of mailboxes it leaves alone. When the provider has a DKIM selector that the section lacks, the comment prints the lines to paste.

**Commands**

| Command | Role it expects | What it does |
| --- | --- | --- |
| `jaws email plan` | `email-ci-plan` | Compare the section with the provider, and write the plan comment and `changes=true\|false`. It writes nothing at the provider. |
| `jaws email apply` | `email-ci-apply` | Plan, then apply the changes in the order above. |
| `jaws email status` | the owner's shell | The plan's view as a table, with the mailboxes Jaws doesn't manage named. Read-only. |
| `jaws email credentials set read\|write` | the owner's shell | Prompt (no echo) for the client ID, the client secret and a one-time grant code, exchange the code, and store the credential. |
| `jaws email credentials check` | the owner's shell | Whether each credential is stored and still works. It never prints a value. |

The owner's-shell commands need the administrator profile: `status` and `check` decrypt a SecureString, which the read-only role is denied. `credentials set` reads the data center from the section, so the section comes first, on a branch if nowhere else.

**Credentials**

Jaws keeps secrets in SSM SecureStrings that the owner sets from their shell (`databricks credentials set`, `monitoring secrets set`). Email does the same. Nothing in Jaws uses AWS Secrets Manager, and email doesn't start: a standard SSM parameter costs nothing.

- **Two credentials, one for each role.** The one under `/<name_root>/email/credentials/read` can only read the organization. The one under `/<name_root>/email/credentials/write` can also create and update. The plan role may read the first and the apply role the second, so nothing that runs on a pull request can change a mailbox.
- **Neither can delete.** Zoho's scopes split by verb, and the write credential is granted without any `DELETE` scope. `credentials set` refuses a credential that holds one, or that holds more than its role needs.
- **Nothing else stores them.** They aren't in the configuration, in Terraform state or in a workflow's secrets. The hour-long access token is made for each run and kept in memory.
- **Each secret part is masked on its own.** Jaws masks one value today, the Databricks client secret, with a list each command keeps. The client secret, the refresh token and the access token each join such a list, and the runner's mask. A credential masked as one stored value would leave its parts readable, and the runner's mask doesn't reach the uploaded `.jaws/` log, which only the logger's own filter covers. No request body is logged.

**The provider interface**

A provider is an adapter with two halves:

- **Offline:** its capabilities and the settings block it needs, in the CLI, and its records for a domain, in the foundation. Validation and the foundation's plan use this half, with no network.
- **Live:** read the domain's state, the mailboxes with their aliases, and the licenses; create a mailbox; set a display name; enable or disable; add or remove an alias; ask for a verification. The interface has no delete, so no adapter can implement one.

The capabilities are checked against the section before anything runs: whether the provider has mailboxes at all, its alias limit, its reserved names, whether it can disable, and whether it sells seats. A forwarding-only provider would declare no mailboxes, and a section with `mailboxes` would be refused, naming the provider.

The common keys are what the providers surveyed share (see the alternatives), and where they differ the interface takes the narrower meaning:

- **An alias has one target.** Some providers hang an alias on one mailbox, and others route an address to any number. One target works on both. Several readers is a group, which comes later.
- **`disabled` promises only that nobody can sign in and nothing is deleted.** What else a provider does when it disables differs too much to promise more: one stops mail, one keeps billing, one deletes the mailbox a month later. A provider whose disable deletes doesn't offer it.
- **DKIM comes in two shapes.** Zoho and Google issue a key to publish as TXT. Most others host the key and want CNAME records, which need nothing in the hub's file, and need `hosted-zone` to take CNAME records when one of them is added.

The interface is as wide as this feature needs and no wider. It grows when a second provider needs it to.

**Zoho Mail, the first provider**

Checked against Zoho's documentation on 2026-11-30. The calls, scopes and sources are in the research notes, [#374's first comment](https://github.com/Jaws-Platform/jaws/issues/374#issuecomment-7289249017).

- **The documented admin API covers all of it.** It lists, creates, renames, enables and disables users, adds and removes aliases, and reads and verifies a domain's ownership, MX, SPF and DKIM. The DKIM public keys and the verification code are readable, which is how the plan checks the section's values. No browser automation is needed, and no undocumented API.
- **Signing in without a browser.** A "Self Client" in Zoho's API console issues a one-time code, valid for a few minutes, that is exchanged for a refresh token. The refresh token doesn't expire, and each run trades it for an hour-long access token.
- **Scopes split by verb only.** `ZohoMail.organization.accounts` and `ZohoMail.organization.domains` each have `READ`, `CREATE`, `UPDATE` and `DELETE`. Adding an alias and resetting a password are the same call under `UPDATE`, so the write credential can do more than Jaws does (see Security).
- **The plan to buy.** Mail Lite 5 GB is US$1 a user a month, billed yearly, before tax: US$36 a year for three mailboxes. Mail clients (IMAP) work on paid plans only, and are off for each user until switched on. The free plan is web-only, isn't offered in every data center, and can't be mixed with paid users.
- **Aliases are free.** A mailbox holds 30 addresses, its own included.
- **Licenses are bought by hand,** one for each user. Creating a user without a free license fails.
- **The organization's ID is in the file** because reading it from the API needs a scope Zoho documents for its partners.
- **A failed check answers `200`.** Zoho reports a verification that didn't pass in the body of a successful response, so the adapter reads the body, never the status alone.
- **Limits the adapter respects.** 30 API requests a minute, with a lockout past it. 10 access tokens in 10 minutes for the administrator who granted them, a limit the plans and the release's apply share. A run makes one token and reuses it. A throttled plan says so and is re-run, and an apply waits and tries again.
- **The US data center first.** Zoho documents the MX and SPF values for the US only, and says they differ elsewhere. `include:zohomail.<tld>` isn't safe to build by pattern: not every such domain is Zoho's. Another data center is added once its values are read from its admin console.
- **Disabling can strip.** Zoho's disable call can also remove a user's aliases, group memberships and forwarding, and enabling doesn't put them back. The adapter always asks for them to be kept.
- **Zoho's API reference contradicts itself in places**: the spelling of some `mode` values, and the type of a status field. The adapter is checked against a real organization before a documented field is relied on.

**Workflows**

- **`platform-ci.yml`** gains an `email` job, with the check `Email plan`. It runs `jaws email plan` as the plan role on every hub pull request, and posts the comment. It's skipped while the configuration has no `email` section, and, with a notice, while its role doesn't exist yet, as the monitoring plan is. `config env --email` prints the gate, `email=configured|absent`.
- **The check isn't one a hub has to require.** Required, it would make every hub pull request depend on the provider answering, and on a credential nobody has revoked. A hub that wants a failing email plan to stop a merge adds it to its ruleset. That matters for one rule: `_dmarc` is the foundation's record, published from the file by the release, and only the email plan knows whether the provider has verified SPF and DKIM. So the file's own rule (a stricter policy needs a DKIM selector) always holds, and the provider's verdict stops a merge only where the check is required.
- **`platform-release.yml`** gains an `email-apply` job, `Email apply (<tag>)`, in the `prod` environment. It runs last, after `monitoring-apply` whatever that job's result, with the same guards: a successful foundation apply, and no newer release already live. It holds the release's concurrency group as every job that changes something does, so its wait for DNS is kept short: a rollback queues behind it. The `image` job outputs its gate, as it does monitoring's. A failed email apply holds nothing back.
- A hub's callers don't change: both jobs arrive with the Jaws upgrade.

**Setting it up**

By hand, once, by the organization's owner:

1. Create the Zoho organization for the domain, in the US data center, choose the plan, and buy a license for each mailbox. Turn on multi-factor sign-in for the administrator now: turning it on later can revoke the credentials made in step 3.
2. On a branch of the hub, add `config/email.yaml` with the provider's block and no mailboxes.
3. Register a Self Client in Zoho's API console. From that checkout, generate a code with the read scopes and run `jaws email credentials set read`, then the same for `write`.

Then two hub pull requests:

4. **Turn it on.** Open the branch as a pull request. The Terraform plan shows the MX, SPF, verification and DMARC records and the two roles. The email plan is skipped, since its role doesn't exist yet. The release creates them, and the email apply verifies the domain. It creates nothing: the section declares no mailbox.
5. **DKIM, mailboxes and aliases.** Generate a 2048-bit DKIM selector in Zoho's console. Add its value under `zoho.dkim`, and declare the mailboxes and aliases, the administrator's own included. This pull request's email plan shows, before the merge, which mailboxes it adopts and which it creates. Its release publishes the key, verifies it, and creates them.

So no mailbox is created before a plan has shown it.

By hand, after that: set each new mailbox's password in the console, turn on its multi-factor sign-in, and turn on IMAP for a mailbox that a mail client reads. Raise `dmarc.policy` once the reports look right.

**Security**

- **The write credential is stronger than what Jaws does with it.** `UPDATE` also resets passwords and changes roles, and Zoho can't grant less. Three things bound it. It has no `DELETE` scope. Only the apply role reads it, and that role trusts only the `prod` environment of the hub, which the hub's own settings limit to `main`. And whoever can use that role can already use the foundation's apply role, which can repoint the domain's MX record and so receive its mail.
- **A site at the zone's apex can change mail records today, and that closes here.** A site's apply role may change any type of record at the site's own names. For a site whose domain is the zone itself, those names include the apex and `_dmarc`, and that role trusts the site's repository, not the hub. `static-site/deploy` gains a limit to the types a site creates (A, AAAA and CNAME), so no site's role can write an MX or TXT record.
- **A pull request can read, never write.** Its credential lists the organization's users and domains and nothing more. It can't read mail.
- **No mailbox password is Jaws's.** Nothing Jaws stores signs in to a mailbox.
- **What's public.** A hub's configuration names every managed address and display name, and a public hub publishes them. The plan comment names only what the section declares, and counts the rest.
- **Email is account recovery.** Whoever controls a mailbox can reset the accounts registered to it. The provider's administrator account needs multi-factor sign-in, which is set by hand.
- **A credential can die.** Changing the administrator's password, or turning on its multi-factor sign-in, can revoke the tokens that administrator granted. `credentials check` and the plan say so, and the fix is to set the credential again.

**Cost**

- **AWS: nothing new is billed.** The records live in the zone the platform already has, the parameters are standard SSM parameters, and roles are free.
- **The provider: a seat for each mailbox.** Aliases are free. The plan shows the licenses in use and free, and fails a pull request that needs one the organization doesn't have.

**Giving it up**

Removing the `email` section removes its records, which the foundation's plan flags with `CAUTION`, and mail for the domain then bounces. The mailboxes, their mail and the subscription stay as they are until the owner cancels them with the provider.

**Tests**

No test needs a provider account or cloud credentials:

- the section's validation, every refusal above, and the capability check
- the reconcile against an in-memory provider: create, adopt, display name, alias add, remove and move, disable and enable, a second run that changes nothing, and a run that failed partway finished by the next
- the Zoho adapter against recorded responses: the token exchange and refresh, paging, the request pace, a failed verification that answers `200`, and an error mapped to its message
- no delete in the interface or the adapter, and no secret, password or request body in a log, pinned by tests with planted values
- `terraform test` for `hosted-zone` (MX, a long TXT value, the merged apex record set) and for the foundation with and without the section
- the workflows' new jobs, their gates and their roles, and that the plan role can't read the write credential
- the plan comment for each row of its table
- a test against a real organization, off unless asked for, that only reads

The product's fixture gains an `email` section on `example.com`. `tests/test_no_owner_values.py` holds for every new file, so a response recorded from a real organization is scrubbed first: the guard counts any 12-digit number, any address outside the example domains and the owner's brand.

Several tests pin what this changes, and move with it: the policy and role lists (`tests/test_ci_roles.py`, `tests/test_repository_trust.py`), the hub workflows' jobs, names and order (`tests/test_platform_ci.py`, `tests/test_platform_release.py`), the image's services (`tests/test_cli_image.py`), and the foundation's generated fixtures.

**Work breakdown**

The order is the dependency order: each step needs a release of the steps above it.

- [ ] **1. `Jaws-Platform/terraform-aws-jaws-static-site`:** `hosted-zone` takes `mx_records` and splits TXT values over 255 characters, with tests, the example and the README
- [ ] **2. `Jaws-Platform/terraform-aws-jaws-ci`:** the `email/read` and `email/manage` policies under `modules/ci-policies/`, each reading one credential; and `static-site/deploy` limited to A, AAAA and CNAME records
- [ ] **3. `Jaws-Platform/jaws`:**
  - the design, in `docs/superpowers/specs/`
  - the `email` section in the schema, with its checks, the reserved project key and the repeated-key check
  - the records and the two roles in the foundation, and the check for a record that already exists
  - the provider interface, the Zoho adapter and the reconcile
  - `jaws email plan`, `apply`, `status` and `credentials`, and `config env --email`
  - the plan comment
  - the two workflow jobs
  - `docs/email.md`, the README's tables, and an `email` commit scope
- [ ] **4. `JWall-Engineering/platform`:** the setup by hand; upgrade to that Jaws release; `config/email.yaml` in the two pull requests above; `SECTION_FILES` and `RESERVED_KEYS`; and whether `Email plan` joins the required checks

## Done when

- [ ] Without an `email` section, Jaws builds no record and no role, runs no email job, and calls no provider
- [ ] With one, the foundation's plan shows the MX, SPF, verification, DKIM and DMARC records, and the apex has one TXT record set that also holds `dns.txt_records["@"]`
- [ ] A 2048-bit DKIM key is published as one record and verifies at the provider
- [ ] A pull request whose plan would create a record that already exists in the zone fails, naming the record, and nothing is overwritten
- [ ] A hub pull request that changes `email` gets an email plan comment that names every mailbox and alias the release will create, change, disable or remove
- [ ] The release after it creates the mailboxes and aliases, and a second apply changes nothing
- [ ] An apply that stopped partway is finished by the next one, with nothing created twice
- [ ] An existing mailbox is adopted with its mail and password untouched, and the setup creates no mailbox before a plan has shown it
- [ ] Removing a mailbox from the section leaves it at the provider, reported as not managed. Nothing Jaws runs deletes a mailbox, a domain or an organization
- [ ] The write credential holds no `DELETE` scope, and `credentials set` refuses one that does
- [ ] The plan role can read the read credential and nothing else of email's. Only the apply role reads the write credential
- [ ] No project can be keyed `email`, and no site's role can write an MX or TXT record
- [ ] No log, comment, step summary, state file or artifact holds a token, a client secret or a password
- [ ] A plan that needs more licenses than the organization has free fails before anything is created
- [ ] A section that asks for something the provider can't do is refused offline, naming the capability
- [ ] `docs/email.md` covers turning it on, the setup by hand, every key, the commands, the plan comment, what Jaws never does, costs, and giving it up
- [ ] JWall Engineering's three mailboxes and two aliases are declared in its hub, exist at Zoho, and send and receive mail that passes SPF, DKIM and DMARC

## Alternatives and context

**Not in this version**

- **Groups, catch-all addresses and forwarding.** An alias covers a role address with one reader. A group (several readers) is the natural next key.
- **Mail client access and sign-in policy.** IMAP, POP and multi-factor sign-in are set by hand in the provider's console.
- **Creating or rotating DKIM selectors.** The owner generates one in the console, and Jaws publishes and verifies it.
- **More than one domain, a subdomain, or a domain alias.**
- **Other providers, and Zoho's other data centers.**
- **Mail for the agents themselves.** Reading or sending mail from code, and any mailbox credential, stay outside Jaws.
- **The subscription on the cost dashboards.** It needs a fixed-cost source in `terraform-aws-jaws-monitoring` (`docs/monitoring.md`, "Adding a cost provider").
- **A scheduled drift check and alerts.** Every hub pull request's email plan is the drift report for now.
- **Moving mail between providers, deleting mailboxes, and buying licenses.**
- **Application mail:** SES, transactional and marketing mail.

**Alternatives considered**

The providers, at list prices read on 2026-11-30, before tax:

| Provider | Three mailboxes, a year | What an API can provision | Why it isn't the first |
| --- | --- | --- | --- |
| **Zoho Mail**, Mail Lite | US$36 | users, aliases, the domain's checks, DKIM keys | It is the first |
| Migadu, Micro | US$19, flat | mailboxes, aliases, the domain's records | Its API calls itself "early beta", its one key can't be granted without delete, and the plan's 20 outgoing messages a day are shared by every mailbox |
| Purelymail | US$10, flat | users, routing rules, domains | Its API is version 0.0.1, with no display name and no way to disable |
| Exchange Online, Plan 1 | US$144 | users, through Graph | Aliases, lists and DKIM need Exchange PowerShell, not an API |
| Google Workspace, Starter | US$252 | users and aliases | The DKIM key comes from the console only, and its official Terraform provider was archived in November 2026 |
| Fastmail, Proton Mail | US$180, US$252 | nothing | Neither documents an API that creates users |
| Amazon WorkMail | | everything, through IAM | Closed to new customers since 2026-04-30, and ends on 2027-03-31. AWS names Zoho Mail among its replacements |
| ImprovMX | free | aliases | Forwarding only: an address there has no mailbox and no sign-in of its own |
| SES receiving | cents | receipt rules | No mailbox. Mail lands in S3, and it needs a domain or subdomain whose MX is its own |

- **Why Zoho.** It's the cheapest provider whose documented API covers the whole job with a credential that can be granted without delete, and it gives a person a normal mailbox. AWS would have been the default, and WorkMail is ending.
- **The flat-rate providers are the natural second adapter.** Zoho bills a seat for each mailbox. A platform with many automated identities pays less at Migadu or Purelymail, once their APIs settle.
- **An alias in place of a bot's mailbox.** It costs nothing, but then the bot's mail is in a person's mailbox, which is what this feature is for avoiding.
- **Jaws writing the provider's records itself, from the API.** One pull request instead of two, and no key to paste. Rejected for the first version: it puts a second writer in the zone, with records no plan shows and no state holds, and the apex TXT record set would have two owners. Zoho's verification value and DKIM key are copied once, and the plan checks both against the provider on every pull request.
- **A Terraform provider for Zoho Mail.** There is no official one. The two community providers are each one person's, months old, with a few hundred downloads, and one signs in with a bare access token that lasts an hour. A stack would also make deleting a mailbox the default when a line is removed. Rejected: Jaws reconciles in Python, as it does for mirrors.
- **Apply from the owner's shell only**, as `jaws identity` does. It needs no apply role, no write policy and no release job, so it's less to build. Rejected as the default: it adds one more thing a merge doesn't apply, and the release already holds the stronger power, the zone. See the open questions.
- **AWS Secrets Manager.** Rejected: every other Jaws secret is an SSM SecureString, and a secret there costs US$0.40 a month for nothing email needs.
- **Keeping a state file of what Jaws created,** to tell its mailboxes from hand-made ones. Rejected: the section is the list of what's managed, and adoption is declaring a name.

**To confirm before building**

Zoho's documentation doesn't settle these. Step 3 starts by checking them against a real organization on the plan above:

1. That the admin API works on Mail Lite. The documentation says only that plans and permissions "determine the availability of the API".
2. Whether the token response lists the granted scopes, which `credentials set` needs to refuse a `DELETE` scope.
3. How the administrator's own mailbox shows through the API, before and after the domain is verified. The setup creates nothing until a plan has shown it, so a surprise here shows in a plan first.
4. The fields of the subscription endpoint: licenses in use and free, and the renewal date.
5. What Zoho answers past its rate limit: the status code and the body.
6. Whether a DKIM selector can be generated before the domain is verified. If it can, the setup is one pull request.
7. Whether making a verified selector the default is all it takes for mail to be signed. The console has an "Enable DKIM" step that the API doesn't name.
8. Whether Zoho's SPF check accepts `~all`. Its help shows `-all` and says `~all` is accepted.
9. Whether a disabled user still uses a license.
10. That the hub's zone has no MX, apex TXT or `_dmarc` record today. Its configuration creates none, and the check for an existing record answers it on the first pull request.

**Open questions**

1. **Apply at the release, or from the owner's shell first?** The release is proposed. It's also the larger build: `platform-release.yml`'s jobs, their order and their concurrency group are pinned by tests, and the job needs an apply role and a write policy. The other choice is a smaller first version: the same plan on pull requests, and `jaws email apply` by hand until the feature has run for a while.
2. **Should a hub require `Email plan`?** Not requiring it is proposed, as this hub doesn't require the monitoring plan. Requiring it makes the provider's verdict on SPF and DKIM binding before a stricter `dmarc.policy` merges, and makes every hub pull request wait on the provider.
3. **A public hub publishes every managed address.** That's accepted for sites' domains today. For a platform that wants its addresses private, the answer is a private hub, not a second place to keep the list.
4. **Who makes DKIM selectors?** By hand is proposed. `apply` could create one when a verified domain has none, and the plan would print it to paste. That is one less console step, and one more thing Jaws writes.
5. **`~all` or `-all`?** `~all` is proposed, with DMARC carrying the policy. `-all` is what Zoho's help shows.
6. **Should a disabled mailbox still receive mail?** Refusing it is proposed. Keeping delivery on, with only sign-in blocked, suits a person who has left more than a retired bot.
7. **A scheduled check.** Between pull requests nothing looks at the provider. A daily `jaws email plan` that fails on drift, or on a subscription about to lapse, could alert through the monitoring node. It needs a role a schedule can assume: the plan role trusts pull requests only.

Related: Identity Center access from the hub (#349), whose adopt, refuse and report rules this follows; read-only identity plans (#372); and mirror projects (`docs/mirrors.md`), whose plan and sync this reconcile is shaped like.

Checked against Jaws v0.87.1, `jaws-static-site` 0.1.2 and `jaws-ci` 0.8.0.

