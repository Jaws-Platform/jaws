# Organizational Email: Jaws Integration Implementation Plan (03)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship organizational email in Jaws: the `email` section, the mail records and two CI roles in the foundation, the check for a record that already exists, a provider interface with a Zoho Mail adapter, the stateless reconcile behind `jaws email plan|apply|status|credentials`, the hub workflows' `Email plan` and `Email apply` jobs, and the docs, released as the next minor version.

**Architecture:** the section is validated in `settings.py`, with the provider's fixed facts in a dependency-free catalog. The foundation derives every record in HCL from the configuration and its own copy of the catalog, which a test holds equal. The live side is a small `jaws.email` package: a `Provider` protocol with no delete, a pure planner and an applier over it, and a Zoho adapter on the standard library's HTTP client, with an injectable transport so every test runs offline.

**Tech Stack:** Python 3.13, Typer, Pydantic, boto3 (SSM, Route 53), `urllib.request`; Terraform 1.14 with `terraform test`; GitHub Actions reusable workflows; pytest, moto.

**Spec:** [2026-11-30-organizational-email-design.md](../specs/2026-11-30-organizational-email-design.md). Read it all: every refusal, rule and value below comes from it, and its "Decided" section answers the issue's open questions.

## Global Constraints

**Where things live**
- **Repo:** `/Users/jimmywallace/Projects/Jaws-Platform/jaws`. Work in a worktree, `../jaws-email`, on `feat/organizational-email` from `origin/main`. One pull request, titled `feat(cli): add organizational email`, squash merged.
- **Before starting:** plans 01 and 02 are released: `jaws-static-site` 0.2.0 and `jaws-ci` 0.9.0 are on the Terraform Registry.

**Rules from AGENTS.md that bite here**
- Commits are one line, `type(scope): subject`, scope one of `cli`, `foundation`, `workflows`, `repo`, `deps`, with only `Co-Authored-By:` trailers. No new scope.
- Never run `terraform apply`, `jaws email apply`, `jaws email credentials set` or anything that reaches AWS or Zoho. Tests use moto, mock providers and recorded responses.
- `tests/test_no_owner_values.py` holds for every new file: `example.com` addresses, no 12-digit numbers (Zoho IDs in recordings are 9 digits), no owner brand.
- "Before opening a PR" in AGENTS.md runs in full before the PR; after changing the fixture, `uv run python -m tests.test_foundation_fixtures` regenerates the foundation's fixtures.
- Every module family pin is bumped together, with its entry in `src/jaws/product.yaml` (`tests/test_versions.py`).

**Names and values, from the spec**
- Section `email`, file `config/email.yaml`, gate `email=configured|absent` from `config env --email`.
- Roles `<name_root>-email-ci-plan` (trusted for the platform's pull requests, policies `email/read` + the hub image pull) and `<name_root>-email-ci-apply` (trusted for `environment:prod`, policies `email/manage` + the hub image pull), built only with an `email` section.
- Credentials `/<name_root>/email/credentials/read` and `/<name_root>/email/credentials/write`, each one SecureString holding JSON `{"client_id", "client_secret", "refresh_token", "scopes"}` (`scopes` a list, or `null` when Zoho didn't say).
- Scopes. Read: `ZohoMail.organization.accounts.READ`, `ZohoMail.organization.domains.READ`, `ZohoMail.organization.subscriptions.READ`. Write: those three plus `ZohoMail.organization.accounts.CREATE`, `ZohoMail.organization.accounts.UPDATE`, `ZohoMail.organization.domains.UPDATE`. Anything with `DELETE` or `.ALL`, or any scope outside the kind's list, is refused.
- Zoho's US data center: API `https://mail.zoho.com`, accounts `https://accounts.zoho.com`, admin `https://mailadmin.zoho.com`; MX `10 mx.zoho.com`, `20 mx2.zoho.com`, `50 mx3.zoho.com`; SPF include `zohomail.com`. Header `Authorization: Zoho-oauthtoken <token>`.
- Records: MX at the apex; one apex TXT set = `dns.txt_records["@"]` + `v=spf1 include:zohomail.com[ include:<each spf.include>] ~all` + `zoho.verification`; `<selector>._domainkey` = the selector's value; `_dmarc` = `v=DMARC1; p=<policy>` plus `; rua=mailto:<reports>@<domain>` when `reports` is set.
- Zoho limits: at most 29 aliases on a mailbox; `abuse` and `postmaster` refused as names; 30 requests a minute (the adapter keeps 2.1 s between requests); 10 access tokens in 10 minutes (one token a run). An apply retries a throttled token 3 times, 60 s apart; a plan fails at once, saying to re-run.
- An apply waits at most 180 s, polling every 20 s, for the domain's checks after asking Zoho to verify, then stops with "re-run the job".

## Review Focus

1. **A mailbox that moves an alias.** `support: owner` becoming `support: agent` removes it from `owner` before adding it to `agent` (Zoho holds an address once), even though other removals run last. (Task 6)
2. **A second run after a partial apply** creates nothing twice: the planner reads what exists, and the applier treats Zoho's "already exists" for a create or an alias add as done. (Tasks 6 and 7)
3. **A secret in an exception.** An HTTP error body that echoes the request (Zoho's `moreInfo`) never carries the token or the client secret: the adapter's errors are built from status and `moreInfo` only, and redacted. (Task 7)
4. **Paging.** An organization with more users than one page (Zoho's default page is 10) lists all of them. (Task 7)
5. **A disabled administrator** is refused even when the administrator is the only mailbox. (Task 6)

---

### Task 1: Pin the new module releases

**Files:**
- Modify: every `source = "Jaws-Platform/jaws-static-site/aws..."` and `"Jaws-Platform/jaws-ci/aws..."` pin (`foundation/`, `stacks/`, `monitoring/`, `data-access/`, `release-infra/`), `src/jaws/product.yaml`; the pins `tests/` asserts.

- [ ] **Step 1:** bump `jaws-static-site` to `0.2.0` and `jaws-ci` to `0.9.0` everywhere (`git grep -n 'jaws-static-site/aws\|jaws-ci/aws'`).
- [ ] **Step 2:** run `uv run pytest -o addopts="" -q tests/test_versions.py` and every `terraform init -backend=false && terraform validate` in AGENTS.md; both pass.
- [ ] **Step 3:** commit `build(deps): take jaws-static-site 0.2.0 and jaws-ci 0.9.0`.

### Task 2: Refuse a repeated key in the configuration

**Files:**
- Modify: `src/jaws/settings.py` (`_ConfigLoader`)
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces: loading any config file with a repeated mapping key raises `ConfigError` naming the file, the key and its line.

- [ ] **Step 1: Write the failing tests** `test_a_repeated_key_is_refused` (a section with `agent:` twice under one mapping: `ConfigError` whose message has the key, `line`, and the file name) and `test_a_repeated_key_in_another_section_is_refused` (two `zone:` under `dns`).
- [ ] **Step 2: Run** `uv run pytest -o addopts="" -q tests/test_settings.py -k repeated`; they fail.
- [ ] **Step 3: Implement** `_ConfigLoader.construct_mapping` checking keys before building the mapping, raising `yaml.constructor.ConstructorError`, which `_load_document_with_origin` already turns into `ConfigError`.
- [ ] **Step 4: Run** the whole suite; the fixtures have no repeated key.
- [ ] **Step 5: Commit** `feat(cli): refuse a repeated key in the tool configuration`.

### Task 3: The `email` section

**Files:**
- Create: `src/jaws/email/__init__.py` (package docstring), `src/jaws/email/catalog.py`
- Modify: `src/jaws/settings.py`
- Test: `tests/test_settings_email.py`

**Interfaces:**
- Produces, in `jaws.email.catalog` (imports nothing from Jaws):
  - `@dataclass(frozen=True) class Capabilities: mailboxes: bool; max_aliases: int | None; reserved_names: frozenset[str]; can_disable: bool; sells_seats: bool`
  - `@dataclass(frozen=True) class Datacenter: api: str; accounts: str; admin: str; mx: tuple[tuple[int, str], ...]; spf_include: str`
  - `ZOHO_CAPABILITIES = Capabilities(True, 29, frozenset({"abuse", "postmaster"}), True, True)`; `ZOHO_DATACENTERS: Mapping[str, Datacenter] = {"us": ...}` with the Global Constraints' values; `CAPABILITIES: Mapping[str, Capabilities] = {"zoho": ZOHO_CAPABILITIES}`.
- Produces, in `jaws.settings`: `EmailMailbox(display_name: str, disabled: StrictBool = False)`, `EmailSpf(include: tuple[str, ...] = ())`, `EmailDmarc(policy: Literal["none", "quarantine", "reject"] = "none", reports: str | None = None)`, `ZohoSettings(datacenter: Literal["us"], organization_id: str, verification: str, dkim: dict[str, str] = {})`, `EmailSection(provider: Literal["zoho"], domain: str, mailboxes: dict[str, EmailMailbox] = {}, aliases: dict[str, str] = {}, spf: EmailSpf, dmarc: EmailDmarc, zoho: ZohoSettings | None = None)` with `address(name) -> str` (`<name>@<domain>`); `Settings.email: EmailSection | None = None`; `RESERVED_PROJECT_KEYS = ("email",)`.

- [ ] **Step 1: Write the failing tests**, one per rule, each asserting `ConfigError` (through `load_settings` on the fixture plus an `email` section written to `tmp_path`) and a phrase of its message:
  - accepted: the spec's example section (on `example.com`, with the fixture's zone); no `email` section gives `settings.email is None`; a section with no mailboxes.
  - refused: `zoho` block missing; `domain` not `dns.zone`; a name with an uppercase letter or a space; a name in `{"y", "n", "yes", "no", "on", "off", "true", "false"}`; a name both a mailbox and an alias; an alias to an alias, or to an undeclared name; `abuse` or `postmaster`; 30 aliases on one mailbox; `dmarc.reports` not a declared name; `dmarc.policy: quarantine` without a `zoho.dkim` selector; `organization_id` not digits; `verification` not `zoho-verification=zb….zmverify.zoho.com`; a DKIM selector name not a DNS label; a DKIM value not starting `v=DKIM1;`, with a double quote, or over 2048 characters; an `spf.include` that isn't a lowercase domain; `dns.txt_records` with an `@` value starting `v=spf1`, a `_dmarc` key, or a declared `<selector>._domainkey` key; a project keyed `email` (with or without an `email` section).
- [ ] **Step 2: Run** `uv run pytest -o addopts="" -q tests/test_settings_email.py`; they fail.
- [ ] **Step 3: Implement** the catalog, the models and validators (names `^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$`; capability checks read `CAPABILITIES[provider]`), the cross-section checks in `Settings`, and the reserved key in `GithubOwner._keys_are_kebab_case`.
- [ ] **Step 4: Run** the whole suite.
- [ ] **Step 5: Commit** `feat(cli): add the email section to the tool configuration`.

### Task 4: The records and the roles in the foundation

**Files:**
- Create: `foundation/email.tf`, `tests/fixtures/platform/email.yaml`, `tests/test_email_catalog.py`
- Modify: `foundation/dns.tf` (the zone module's `txt_records` and new `mx_records`), `foundation/tests/foundation.tftest.hcl`, the generated foundation fixtures, `tests/test_ci_roles.py` (`KNOWN_POLICIES`), `tests/test_repository_trust.py` (`TOOL_ROLES`), `README.md`'s config table

**Interfaces:**
- Produces: `local.email` (the section or `null`), `local.email_mx_records` (`{"@" = [{priority, host}, ...]}` or `{}`), `local.email_txt_records` (the map merged into the zone's TXT records, the apex list concatenated after `dns.txt_records["@"]`), `module.email_ci_plan[0]` and `module.email_ci_apply[0]` (`count` on `local.email`), with `policy_inputs.email = { read_parameter_arn | write_parameter_arn }` built from the account, region `us-east-1` and `context.name_root`.

- [ ] **Step 1: Write the fixture and the failing tests.** `tests/fixtures/platform/email.yaml` holds the spec's example section with one DKIM selector `mail1` whose value is `v=DKIM1; k=rsa; p=` followed by 392 `A`s (over 255 characters) and `reports: admin`. Foundation `run`s: without the section (a fixture variant with the file left out) the zone has no MX and no email roles; with it, `module.zone`'s inputs carry the MX list, the apex TXT list (the fixture's `@` values, the SPF value, the verification value, in that order), `mail1._domainkey`, and `_dmarc` = `v=DMARC1; p=none; rua=mailto:admin@example.com`; the plan role holds exactly `email/read` and the hub image pull, the apply role `email/manage` and the hub image pull, trusted for `environment:prod`. `tests/test_email_catalog.py` asserts each `ZOHO_DATACENTERS["us"]` MX host, priority and the SPF include appears in `foundation/email.tf`'s datacenter table, and nowhere else in the foundation, as `databricks_defaults` is held to `foundation/config.tf`.
- [ ] **Step 2: Run** `(cd foundation && terraform init -backend=false && terraform test)` and the new pytest; they fail.
- [ ] **Step 3: Implement** `foundation/email.tf` (the HCL datacenter table, the record locals, the two role modules modelled on `monitoring_ci_plan` and `monitoring_ci_apply`) and pass the records through `foundation/dns.tf`. Regenerate the foundation fixtures with `uv run python -m tests.test_foundation_fixtures`.
- [ ] **Step 4: Run** the foundation tests, tflint with the fixture, and the whole pytest suite.
- [ ] **Step 5: Commit** `feat(foundation): publish the email records and build its two roles`.

### Task 5: Refuse a record that already exists

**Files:**
- Modify: `src/jaws/platform.py` (`plan`), `src/jaws/cli.py` (`platform_plan`), `Dockerfile` (keep `route53` in the pruned botocore), `pyproject.toml` (`boto3-stubs[route53]`, `moto[route53]`), `uv.lock`, `tests/test_cli_image.py`
- Create: `src/jaws/records.py`
- Test: `tests/test_records.py`, `tests/test_platform_cli.py`

**Interfaces:**
- Produces: `records.planned_creates(plan_json: Mapping[str, Any]) -> list[tuple[str, str]]` (each `aws_route53_record` whose actions are exactly `["create"]`, as `(name, type)`, the name lowercased without a trailing dot); `records.existing(route53: Route53Client, zone_id: str) -> set[tuple[str, str]]` (paginated, names normalized the same way, `\052` read as `*`); `records.conflicts(planned, existing) -> list[str]` (one message per clash, and for `MX` "mail for <name> is hosted elsewhere; Jaws doesn't move mail between providers"); `platform.plan(..., record_check: Callable[[Mapping[str, Any]], list[str]] | None = None)`, which saves the planfile, reads `show -json` when given a check, appends a `> [!CAUTION]` block listing the problems to the comment, writes `result=failed`, and raises `PreflightError` naming them.

- [ ] **Step 1: Write the failing tests:** the three functions on a hand-written plan JSON and a moto zone (a clash, an update that isn't a create, a wildcard name, a name with a trailing dot); `platform plan foundation` with a stubbed Terraform whose plan creates an existing MX record exits 3 and its comment has the CAUTION block; `platform plan monitoring` never calls Route 53; `route53` is among the image's services.
- [ ] **Step 2: Run** them; they fail.
- [ ] **Step 3: Implement** the module, the hook (only for the foundation, with the plan role's session and `dns.zone_id`) and the dependency changes (`uv lock`).
- [ ] **Step 4: Run** the whole suite.
- [ ] **Step 5: Commit** `feat(cli): refuse a foundation plan that would create a record the zone already has`.

### Task 6: The provider interface and the reconcile

**Files:**
- Create: `src/jaws/email/provider.py`, `src/jaws/email/reconcile.py`
- Test: `tests/test_email_reconcile.py` (with an in-memory `FakeProvider` in `tests/email_fakes.py`)

**Interfaces:**
- Produces, in `jaws.email.provider`:
  - `@dataclass(frozen=True) class DkimSelector: id: str; selector: str; public_key: str; verified: bool; default: bool`
  - `@dataclass(frozen=True) class DomainState: name: str; verification: str; ownership_verified: bool; hosting_enabled: bool; mx_verified: bool; spf_verified: bool; dkim: tuple[DkimSelector, ...]` (`verification` is the TXT value the provider expects)
  - `@dataclass(frozen=True) class Mailbox: address: str; id: str; account_id: str; display_name: str; aliases: frozenset[str]; enabled: bool; administrator: bool`
  - `@dataclass(frozen=True) class Licenses: used: int; total: int`
  - `class AlreadyDone(RunError)`: raised by a write that finds its result already there
  - `class Provider(Protocol)`: `capabilities: Capabilities`; `domain(name) -> DomainState | None`; `mailboxes(domain) -> list[Mailbox]` (every user whose primary address is on the domain); `licenses() -> Licenses | None`; `create_mailbox(address, display_name, password) -> Mailbox`; `set_display_name(mailbox, display_name)`; `add_alias(mailbox, address)`; `remove_alias(mailbox, address)`; `disable(mailbox)`; `enable(mailbox)`; `verify_ownership(domain) -> bool`; `enable_hosting(domain)`; `verify_mx(domain) -> bool`; `verify_spf(domain) -> bool`; `verify_dkim(domain, selector: DkimSelector) -> bool`; `make_dkim_default(domain, selector: DkimSelector)`. No delete of any kind.
- Produces, in `jaws.email.reconcile`:
  - `ChangeKind = Literal["verify-ownership", "enable-hosting", "verify-mx", "verify-spf", "verify-dkim", "default-dkim", "create", "display-name", "move-alias", "add-alias", "enable", "disable", "remove-alias"]`
  - `@dataclass(frozen=True) class Change: kind: ChangeKind; address: str; detail: str = ""` (`address` is the mailbox's, or the domain's for domain steps; `detail` is the alias, the new display name, the selector, or for `move-alias` the alias and its old mailbox as `"<alias> from <old>"`)
  - `@dataclass(frozen=True) class EmailPlan: domain: str; state: DomainState | None; changes: tuple[Change, ...]; refusals: tuple[str, ...]; unmanaged: tuple[str, ...]; licenses: Licenses | None; missing_dkim: tuple[DkimSelector, ...]; observed: Mapping[str, Mailbox]`, with properties `has_changes` and `destructive` (any `remove-alias` or `disable`)
  - `plan(section: EmailSection, provider: Provider) -> EmailPlan` and `apply(plan: EmailPlan, section: EmailSection, provider: Provider, logger: Logger, sleep: Callable[[float], None] = time.sleep) -> list[Change]` (the changes made; raises `RunError` when the plan has refusals, or the domain isn't verified 180 s after asking)

- [ ] **Step 1: Write the failing tests** against `FakeProvider`:
  - plan: an empty provider plans the domain steps, then `create` for each mailbox, then aliases, in the order `ChangeKind` lists; an organization that matches plans nothing; a declared mailbox that exists is adopted (no `create`, its display name and aliases reconciled); an undeclared alias on a declared mailbox is a `remove-alias`; an alias on another declared mailbox is one `move-alias`; an undeclared mailbox is in `unmanaged` and in no change; `disabled: true` plans `disable`, and back to false plans `enable`.
  - refusals: the domain missing from the organization; `verification` differing from `state.verification`; a declared selector missing at the provider, or with a different key (compared without whitespace differences); a declared address that is an undeclared mailbox's alias; more creates than `licenses.total - licenses.used`; `dmarc.policy` above `none` while SPF or DKIM isn't verified; `disabled: true` on an administrator; a mailbox section on a provider whose capabilities say `mailboxes=False`.
  - `missing_dkim` lists provider selectors the section lacks.
  - apply: makes the changes in order, removals last, a `move-alias` as remove-then-add; refuses to start with refusals; waits for verification with the injected `sleep` and stops with "re-run" after 180 s; a create or alias add that raises `AlreadyDone` counts as done; created mailboxes get a 24-character random password with a digit and a special character, never logged.
- [ ] **Step 2: Run** `uv run pytest -o addopts="" -q tests/test_email_reconcile.py`; they fail.
- [ ] **Step 3: Implement** the two modules.
- [ ] **Step 4: Run** them and the whole suite.
- [ ] **Step 5: Commit** `feat(cli): plan and apply email mailboxes and aliases against a provider`.

### Task 7: The Zoho adapter and the credentials

**Files:**
- Create: `src/jaws/email/http.py`, `src/jaws/email/zoho.py`, `src/jaws/email/credentials.py`, `tests/fixtures/zoho/*.json` (responses shaped as Zoho's API reference samples, scrubbed)
- Test: `tests/test_email_zoho.py`, `tests/test_email_credentials.py`

**Interfaces:**
- Produces, in `jaws.email.http`: `@dataclass(frozen=True) class Request: method: str; url: str; headers: Mapping[str, str]; body: bytes | None`; `@dataclass(frozen=True) class Response: status: int; body: bytes`; `Transport = Callable[[Request], Response]`; `urllib_transport(request) -> Response` (30 s timeout; an HTTP error status is returned, not raised).
- Produces, in `jaws.email.credentials`: `KINDS = ("read", "write")`; `SCOPES: Mapping[str, tuple[str, ...]]`; `@dataclass(frozen=True) class Credential: client_id: str; client_secret: str; refresh_token: str; scopes: tuple[str, ...] | None`, whose `repr` shows only the client ID; `parameter(name_root, kind) -> str`; `load(ssm, parameter) -> Credential` and `store(ssm, parameter, credential)` (as `databricks_auth.load_secret` treats a missing or unreadable parameter, never with a value in a message); `check_scopes(kind, granted: tuple[str, ...] | None) -> list[str]` (problems; `None` gives none, and `credentials set` warns instead); `secret_values(credential) -> list[str]`.
- Produces, in `jaws.email.zoho`: `class Zoho` implementing `Provider`, `__init__(self, settings: ZohoSettings, credential: Credential, transport: Transport = urllib_transport, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic, throttle_retries: int = 0)`; `secrets: list[str]` (the access token once minted, plus the credential's); `exchange_code(datacenter: str, client_id: str, client_secret: str, code: str, transport: Transport = urllib_transport) -> Credential`; `class ZohoError(RunError)` and `class ZohoThrottled(ZohoError)`.

- [ ] **Step 1: Write the failing tests** with a scripted transport that records each `Request`:
  - token: one refresh per `Zoho` instance however many calls; the token request goes to the accounts server's `/oauth/v2/token` with `grant_type=refresh_token`; a throttled answer raises `ZohoThrottled` with "re-run" when `throttle_retries=0`, and with `throttle_retries=3` sleeps 60 s between attempts.
  - pacing: consecutive requests are at least 2.1 s apart on the injected clock.
  - reads: `domain` maps a recorded domain response (`verificationStatus`, `mailHostingEnabled`, `mxstatus` as a boolean or a string, `spfstatus`, `dkimstatus`, `CNAMEVerificationCode`, `dkimDetailList`) to `DomainState`, with `verification` `zoho-verification=<code>.zmverify.zoho.com`; an unknown domain gives `None`; `mailboxes` pages with `start` and `limit=50` until a short page, keeps users on the domain only, and maps aliases (`emailAddress` entries with `isAlias`), `role` and the enabled state; `licenses` gives `None` when the response lacks the counts.
  - writes: each sends the documented method, path and `mode` (`addEmailAlias` and `deleteEmailAlias` on `/accounts/{zuid}`; `updateDisplayName`, `disableUser` with `blockIncoming: true` and every `remove…` flag `false`, `enableUser` with `unblockIncoming: true` on `/accounts/{accountId}`; the domain modes on `/domains/{domain}`); `create_mailbox` posts `primaryEmailAddress`, `password`, `displayName`, `role: member`, `oneTimePassword: true`; an "already exists" answer raises `AlreadyDone`.
  - errors: a `200` whose `data.status` is `false` is a failed verification (`False`), not success; a `4xx` raises `ZohoError` with the status and `moreInfo`, and a planted token or client secret in the response never appears in the message.
  - credentials: `load` and `store` round-trip on moto's SSM; `check_scopes("write", ...)` refuses `ZohoMail.organization.accounts.DELETE`, `.ALL` and a scope outside the list; `repr` hides the secrets; `exchange_code` posts `grant_type=authorization_code` and reads `refresh_token` and `scope`.
- [ ] **Step 2: Run** them; they fail.
- [ ] **Step 3: Implement** the three modules. The adapter reads the body of every answer, and isolates each response's parsing in one function per call, so a field Zoho spells differently in production is one change.
- [ ] **Step 4: Run** them and the whole suite.
- [ ] **Step 5: Commit** `feat(cli): add the zoho mail adapter and the email credentials`.

### Task 8: The commands and the plan comment

**Files:**
- Modify: `src/jaws/cli.py` (an `email` group, `config env --email`), `src/jaws/report.py`
- Test: `tests/test_cli_email.py`, `tests/test_report.py`

**Interfaces:**
- Consumes: Tasks 3, 6 and 7.
- Produces: `report.email_plan_comment(plan: EmailPlan | None, provenance: Provenance, brand: BrandSection, error: str | None = None) -> str` (the alert per the spec's table, a row per change, the domain's state, the licenses, the unmanaged count, and the `missing_dkim` lines to paste); commands `jaws email plan`, `apply`, `status`, `credentials set read|write`, `credentials check`; `config env --email` prints `email=configured|absent`.

- [ ] **Step 1: Write the failing tests:**
  - the comment: one test per row of the spec's alert table, the paste lines for a missing selector, and no address outside the section's own.
  - `email plan`: refuses without the section (exit 2); expects the role `<name_root>-email-ci-plan` (`aws.check_role`); reads the read credential; writes `.jaws/plan-comment.md`, `changes`, `result` and the step summary; exits 1 after writing the comment when there are refusals; masks every value of `Zoho.secrets` with `::add-mask::` and the logger's redaction, as `_load_databricks_secret` does.
  - `email apply`: expects `<name_root>-email-ci-apply`, reads the write credential, uses `throttle_retries=3`, plans, applies and summarizes what it changed.
  - `status` and `credentials check`: the owner's session (`_owner_session`); `check` never prints a value and exits 3 when a credential is missing or its refresh fails.
  - `credentials set write`: prompts for the client ID, then the secret and the code without echo; prints the scopes to grant; refuses a granted `DELETE` scope before storing; warns when Zoho didn't list the scopes.
  - `config env --email`.
- [ ] **Step 2: Run** them; they fail.
- [ ] **Step 3: Implement** the comment and the commands (Zoho through `jaws.email.zoho.Zoho`, made by one factory the tests patch).
- [ ] **Step 4: Run** the whole suite.
- [ ] **Step 5: Commit** `feat(cli): add jaws email plan, apply, status and credentials`.

### Task 9: The hub workflows' jobs

**Files:**
- Modify: `.github/workflows/platform-ci.yml`, `.github/workflows/platform-release.yml`
- Test: `tests/test_platform_ci.py`, `tests/test_platform_release.py`

**Interfaces:**
- Produces: in `platform-ci.yml`, the candidate's output `email` (from `config env --email`) and a job `email`, named `Email plan`, built like the `monitoring` job: same-repository pull requests only, `needs.candidate.outputs.email == 'configured'`, the plan role from `platform-role` with `project: email`, a skip with a notice while the role can't be assumed, `command: email plan`, the sticky comment under the header `email-plan`. In `platform-release.yml`, the `image` job's output `email` and a job `email-apply`, named `Email apply (<tag>)`, last: `needs` includes `monitoring-apply`, `if: ${{ !cancelled() && needs.apply.result == 'success' && needs.image.outputs.email == 'configured' }}`, the `prod` environment, the concurrency group `platform-release`, the same stale-release guard as `monitoring-apply`, the apply role with `project: email`, `command: email apply`.

- [ ] **Step 1: Write the failing tests** by extending the existing pins: the job lists and names, the group's holders and their order (`email-apply` after `monitoring-apply`), the gates, the roles and commands, the comment header, and that a skipped or failed `monitoring-apply` doesn't skip `email-apply`.
- [ ] **Step 2: Run** `uv run pytest -o addopts="" -q tests/test_platform_ci.py tests/test_platform_release.py`; they fail.
- [ ] **Step 3: Implement** both jobs and outputs, and the workflows' header comments.
- [ ] **Step 4: Run** the whole suite and `actionlint` if installed.
- [ ] **Step 5: Commit** `feat(workflows): plan email on hub pull requests and apply it last in a release`.

### Task 10: The docs

**Files:**
- Create: `docs/email.md`
- Modify: `README.md` (the opening list, the commands table, the config table, the layout table), `docs/platform-workflows.md` (the CI jobs table, the release jobs table), `AGENTS.md` (the never-run list gains `jaws email apply` and `jaws email credentials set`; the CLI paragraph names `email`), `CHANGELOG.md` untouched

- [ ] **Step 1:** write `docs/email.md` from the spec: what it is and isn't, turning it on (the setup by hand and the two hub pull requests), every key, the records, the commands, the plan comment, adopt / refuse / report / never, credentials and scopes, security, costs, giving it up, and Zoho's facts and the open "to confirm" list.
- [ ] **Step 2:** update the other files; keep the README's tables in their existing column shapes.
- [ ] **Step 3: Run** the whole "Before opening a PR" list in AGENTS.md; everything passes, `test_no_owner_values.py` included.
- [ ] **Step 4: Commit** `docs(repo): document organizational email`, push, open the PR with the template's sections filled, and squash merge it once its checks pass; then merge Release Please's PR and confirm the release and its public image.
