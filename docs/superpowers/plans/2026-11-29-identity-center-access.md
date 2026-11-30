# Identity Center Access Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Jaws manages IAM Identity Center access from the hub's `aws.access` configuration, with an Administrator and a ReadOnly role, and the existing platform moves onto it in place, retiring the hub's `owner/owner-access/`.

**Architecture:** Three repositories, in order.
- `terraform-aws-jaws-foundation` 0.3.0 reworks `identity-center-access` into maps of users, permission sets and assignments. It also gives `tfstate-bucket` an owners-only mode and a person check on `aws:userid`.
- `jaws` adds:
  - the `aws.access` schema;
  - a platform-level `identity/` stack, whose variables the CLI renders, as it renders data access's;
  - adoption by data-driven `import` blocks;
  - `jaws identity plan|apply|profiles`, run only from the owner's shell;
  - the foundation's person check on the production state bucket.
- The hub upgrades, adds `aws.access`, and the owner applies from their shell. Then `owner/owner-access/` retires.

**Tech Stack:** Terraform 1.14.7, AWS provider `~> 6.0` (6.73.0), `terraform test` with mock providers; Python 3.13, `uv`, Typer, Pydantic, boto3 with botocore `Stubber` in tests.

**Spec:** [`docs/superpowers/specs/2026-11-29-identity-center-access-design.md`](../specs/2026-11-29-identity-center-access-design.md). Read it before any task.

## Global Constraints

- **Repositories:**
  - `/Users/jimmywallace/Projects/Jaws-Platform/terraform-aws-jaws-foundation` (Part A);
  - `/Users/jimmywallace/Projects/Jaws-Platform/jaws` (Part B);
  - `/Users/jimmywallace/Projects/JWall-Engineering/platform`, the hub (Part C).

  Each repository's AGENTS.md rules apply in it.
- **Commits** are one line, `type(scope): subject`, at most 100 characters, lowercase imperative, with a scope from that repository's `commitlint.config.mjs`, then only `Co-Authored-By:` trailers. Every PR body uses the template's sections. Merges are squash or rebase.
- **Never** run `terraform apply`, `jaws identity apply`, `aws sso login` or `jaws platform apply`, and never plan against real state. Owner steps (`O1`…`O7`) are the owner's. List them in the PR, and stop.
- **Privacy:**
  - The owner's email never appears in a command, a test, the product or a transcript. Product fixtures use `@example.com`.
  - In the hub, never open or name `config/aws.yaml` after Task 11 adds the email, `config/projects.yaml`, `config/databricks.yaml` or `owner/owner-access/main.tf` in a shell command. Edit them only with the Edit tool, or leave the edit to the owner.
  - If the privacy hook refuses a command, stop and hand the step to the owner.
- **No owner value in jaws:** `tests/test_no_owner_values.py` must pass. The identity stack and `src/jaws/identity.py` hold no user name, email or account ID.
- **No CI role or workflow** reaches the identity stack or `jaws identity` (spec anti-goal).
- **Durations** are whole hours `1h`–`12h`, rendered as `PT<n>H`. The defaults are `AdministratorAccess`/`1h` and `ReadOnlyAccess`/`8h`.
- **Role names** are `^[A-Za-z0-9_-]{1,32}$`. **User names** are `^[A-Za-z0-9+=,.@_-]{1,128}$`.
- **The owner-only state bucket** is `<name_root>-owner-access-state-<management account ID>`. The identity state key is `project=identity/env=prod/identity-prod.tfstate`.
- **Profiles** are named `<account>-admin` and `<account>-readonly`, with one `[sso-session <name_root>]`.
- **Hub merges and applies** happen 08:00–24:00 America/Denver only.
- **Reading CI:** agents may read CI logs. Account IDs and ARNs aren't secret, but emails are.

## Review Focus

1. **User names differing only in case.** Identity Center user names are unique without regard to case. A configuration listing `Jane` and `jane` is refused. If adoption finds an existing user whose name differs from the configured one only in case, it refuses and names both, rather than creating a duplicate or importing silently. Tests: Task 3 and Task 6.
2. **`jaws identity apply` with no terminal, or piped stdin.** It refuses before planning ("apply needs an interactive terminal to confirm"). It never auto-confirms or hangs. Test: Task 7.
3. **`apply` when the plan has no changes.** It says "No changes." and exits 0 without prompting or applying. Test: Task 7.
4. **Running with the read-only profile, or as a non-owner admin, in the management account.** It refuses up front, naming the profile to use (`<management>-admin`), instead of failing later with S3 AccessDenied on the state bucket. Test: Task 7.
5. **`jaws identity profiles` for an unknown user, or one with no grants.** An unknown user gets `ConfigError` naming the configured users. A user with no grants gets `ConfigError` "<user> has no grants". Neither prints a partial file. Test: Task 8.

---

# Part A: `terraform-aws-jaws-foundation` 0.3.0

Run every check with `scripts/check.sh modules/<name>`, and regenerate the module README with `terraform-docs --config .terraform-docs.yml modules/<name>` after any change to an input or output.

### Task 1: `tfstate-bucket`: owners-only mode and the person check

**Files:**
- Modify: `modules/tfstate-bucket/variables.tf` (new `owners_only`, `admin_sessions`)
- Modify: `modules/tfstate-bucket/main.tf` (the policy's statements)
- Modify: `modules/tfstate-bucket/README.md` (terraform-docs, and a section on both modes)
- Test: `modules/tfstate-bucket/tests/tfstate_bucket.tftest.hcl`

**Interfaces:**
- Produces:
  - `variable "owners_only" { type = bool, default = false }`;
  - `variable "admin_sessions" { type = map(list(string)), default = {} }`, which maps an admin principal ARN to the session names that may use it.
  - Statement Sids `DenyAllButTheAdmins` and `DenyOtherSessionsOf<i>`, where `<i>` is the index in `sort(keys(var.admin_sessions))`.

- [ ] **Step 1: Write the failing tests.** Add these runs (`command = plan`), and keep every existing run unchanged:
  - `owners_only_policy`: `owners_only = true`, `admin_principal_arns = [root, "arn:aws:iam::123456789012:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef"]`. Assert:
    - the decoded policy has exactly two statements, `DenyInsecureTransport` and `DenyAllButTheAdmins`;
    - the second is `Action = "s3:*"`, `Resource = [bucket_arn, "${bucket_arn}/*"]`, `Condition.ArnNotEquals["aws:PrincipalArn"] == var.admin_principal_arns`.
  - `person_check_in_owners_only_mode`: as above, plus `admin_sessions = { "<that role ARN>" = ["owner-one", "owner-two"] }`. Assert a third statement `DenyOtherSessionsOf0` with `Action = "s3:*"`, both resources, and the condition:

    ```hcl
    { ArnEquals = { "aws:PrincipalArn" = "<role ARN>" }, StringNotLike = { "aws:userid" = ["*:owner-one", "*:owner-two"] } }
    ```
  - `person_check_in_hardened_mode`: the existing hardened fixture plus `admin_sessions` for one admin ARN. Assert that `DenyOtherSessionsOf0` exists, and that every other statement equals the `hardened_policy` run's.
  - `empty_admin_sessions_changes_nothing`: the hardened fixture with `admin_sessions = {}`. Assert the policy JSON equals the policy built without the variable, so the jaws pin bump is a no-op.
  - Refusals, each with `expect_failures`:
    - `rejects_owners_only_with_prefix_access`;
    - `rejects_owners_only_without_admins`;
    - `rejects_session_for_a_non_admin` (an `admin_sessions` key not in `admin_principal_arns`);
    - `rejects_wildcard_session` (a name containing `*` or `?`);
    - `rejects_empty_session_list`;
    - `rejects_sessions_in_tls_only_mode` (`admin_sessions` set with neither `prefix_access` nor `owners_only`).

- [ ] **Step 2: Run them and see them fail.** Run `terraform -chdir=modules/tfstate-bucket init -backend=false && terraform -chdir=modules/tfstate-bucket test`. Expected: the new runs FAIL with unknown variables `owners_only` and `admin_sessions`.

- [ ] **Step 3: Implement it.**
  - **Variables:** declare both, with the validations the refusals name. In `admin_principal_arns`'s description, say it is used in the hardened and owners-only modes.
  - **`main.tf`:**
    - `local.owners_only_statements` holds `DenyAllButTheAdmins` when `var.owners_only`.
    - `local.session_statements` holds one `DenyOtherSessionsOf<i>` per sorted key.
    - `bucket_policy.Statement` becomes `concat([insecure_transport], hardened ? hardened_statements : [], owners_only ? owners_only_statements : [], session_statements)`.
    - The 20 KB precondition stays.
  - **README:** describe the three modes (TLS-only, hardened, owners-only) and the person check. The person check matches `aws:userid`, which for an Identity Center session is `<role ID>:<user name>`.

- [ ] **Step 4: Run the checks.** Run `scripts/check.sh modules/tfstate-bucket`. Expected: PASS, with the README unchanged after terraform-docs.

- [ ] **Step 5: Commit.** `git commit -m "feat(tfstate-bucket): add an owners-only mode and a person check on aws:userid"`

### Task 2: `identity-center-access`: several users, permission sets and assignments

**Files:**
- Modify: `modules/identity-center-access/{main.tf,variables.tf,outputs.tf,README.md}`
- Modify: `modules/identity-center-access/examples/basic/main.tf` (two users, both sets, three assignments, `acme`/`example.com` values)
- Test: `modules/identity-center-access/tests/identity_center_access.tftest.hcl` (rewritten)

**Interfaces:**
- Produces, consumed by jaws's `identity/` stack in Task 5:
  - **Inputs:**
    - `instance_arn` and `identity_store_id`, unchanged;
    - `users`: `map(object({ given_name = string, family_name = string, email = string, display_name = optional(string) }))`, keyed by user name;
    - `permission_sets`: `map(object({ name = string, description = optional(string, ""), session_duration = optional(string, "PT1H"), managed_policy_arns = list(string), inline_policy = optional(string) }))`, keyed by the caller's key (jaws uses `administrator` and `read_only`);
    - `assignments`: `list(object({ user = string, permission_set = string, account_id = string }))`.
  - **Resource addresses**, which the stack's import blocks target:
    - `aws_identitystore_user.this["<user>"]`;
    - `aws_ssoadmin_permission_set.this["<set>"]`;
    - `aws_ssoadmin_managed_policy_attachment.this["<set>|<policy ARN>"]`;
    - `aws_ssoadmin_permission_set_inline_policy.this["<set>"]`;
    - `aws_ssoadmin_account_assignment.this["<user>|<set>|<account>"]`;
    - `data.aws_iam_roles.provisioned["<set>"]`.
  - **Outputs:**
    - `user_ids` (map user to ID);
    - `permission_sets` (map set to `{ arn, name, session_duration }`);
    - `role_arns` (map set to the role ARN in the provider's account, or null);
    - `role_path_prefix` (`"/aws-reserved/sso.amazonaws.com/"`);
    - `role_name_patterns` (map set to `"^AWSReservedSSO_<name>_[0-9a-f]+$"`).
  - The old inputs `account_id`, `additional_account_ids`, `user`, `permission_set_name`, `permission_set_description`, `session_duration` and `managed_policy_arns`, and the old outputs, are removed: a breaking change.

- [ ] **Step 1: Write the failing tests.** Rewrite the test file with a mock provider (as today's, plus a `mock_data "aws_iam_roles"` per set via `override_data` with `for_each` addresses), and these runs:
  - `two_users_two_sets_assignments_across_accounts`: the keys of `aws_ssoadmin_account_assignment.this` are exactly `["alice|administrator|111111111111", "alice|read_only|222222222222", "bob|read_only|222222222222"]`, and each assignment's `principal_id` is its user's ID.
  - `each_set_takes_its_name_duration_and_policies`: `read_only` has `name = "ReadOnlyAccess"`, `session_duration = "PT8H"` and attachment key `"read_only|arn:aws:iam::aws:policy/ReadOnlyAccess"`.
  - `inline_policy_only_where_given`: `aws_ssoadmin_permission_set_inline_policy.this` has only the `read_only` key.
  - `outputs`: `role_arns["administrator"]` is the mocked ARN; `role_name_patterns["read_only"] == "^AWSReservedSSO_ReadOnlyAccess_[0-9a-f]+$"`; `user_ids` has both keys.
  - `removing_a_user_plans_its_destroy`: a second `run` without `bob` plans with no error (no `prevent_destroy` on users).
  - Refusals (`expect_failures`):
    - `rejects_bad_user_name`;
    - `rejects_empty_names`;
    - `rejects_bad_email`;
    - `rejects_bad_set_name` (more than 32 characters, or a bad character);
    - `rejects_duplicate_set_names` (two keys with one `name`);
    - `rejects_bad_session_duration` (`PT13H`, `PT0H`, `PT1H30M`);
    - `rejects_wildcard_policy_arn`;
    - `rejects_assignment_to_unknown_user`;
    - `rejects_assignment_to_unknown_set`;
    - `rejects_bad_account_id`;
    - `rejects_duplicate_assignment`.

- [ ] **Step 2: Run them and see them fail.** Run `terraform -chdir=modules/identity-center-access test`. Expected: FAIL on unknown variables `users`, `permission_sets` and `assignments`.

- [ ] **Step 3: Implement it.**
  - Users use `for_each = var.users` with no `prevent_destroy`.
  - Permission sets use `for_each = var.permission_sets` and keep `prevent_destroy`, with a comment that renaming a set recreates its role. Their tags stay `{ Component = "identity-center-access" }`.
  - Attachments and assignments use flattened maps with the `|`-joined keys above. The inline policy uses `for_each` over the sets that have `inline_policy`.
  - Every assignment `depends_on` the attachments and inline policies.
  - The role lookup is `data "aws_iam_roles" "provisioned"`, with `for_each` over the sets, `depends_on` the assignments, and `name_regex` from `role_name_patterns`.
  - The header comment describes the new shape and the deliberate deletion of users.

- [ ] **Step 4: Run the checks.** Run `scripts/check.sh modules/identity-center-access`. Expected: PASS. The example validates, and the README is regenerated.

- [ ] **Step 5: Commit.** `git commit -m "feat(identity-center-access)!: take maps of users, permission sets and assignments"`

- [ ] **Step 6: Open the PR** with both commits (title `feat(identity-center-access)!: take several users and permission sets, and harden owner-only state buckets`). Under Why, explain the breaking change. List O1.

**O1 (owner):** merge the PR, then the Release Please PR, so `jaws-foundation` 0.3.0 is on the Registry. Check with `curl -s https://registry.terraform.io/v1/modules/Jaws-Platform/jaws-foundation/aws | jq -r .version`, expecting `0.3.0`.

---

# Part B: `jaws`

Every task in this part goes on one branch and one PR (Task 9 Step 3), so the release is atomic. Each task's commit passes commitlint on its own.

### Task 3: The `aws.access` schema

**Files:**
- Modify: `src/jaws/settings.py` (after `AwsSection`'s helpers; `AwsSection.access`)
- Modify: `tests/fixtures/platform/aws.yaml` (an `access` block)
- Create: `tests/test_settings_access.py`
- Modify: `tests/test_foundation_fixtures.py` only if its regeneration needs it (`uv run python -m tests.test_foundation_fixtures`)

**Interfaces:**
- Produces, in `jaws.settings`:
  - `ROLE_KINDS: tuple[str, ...] = ("administrator", "read_only")`.
  - `class AccessRole(_Section)`: `name: str` and `session_duration: str`. Its properties are `hours -> int` and `iso_duration -> str` (`"PT8H"`).
  - `class AdministratorRole(AccessRole)` defaults to `AdministratorAccess`/`1h`. `class ReadOnlyRole(AccessRole)` defaults to `ReadOnlyAccess`/`8h`.
  - `class AccessRoles(_Section)`: `administrator: AdministratorRole = AdministratorRole()` and `read_only: ReadOnlyRole = ReadOnlyRole()`. Its method is `by_kind(kind: str) -> AccessRole`.
  - `class AccessUser(_Section)`:
    - `given_name: str`, `family_name: str`, `email: str`;
    - `display_name: str | None = None`, `owner: bool = False`;
    - `grants: dict[str, tuple[Literal["administrator", "read_only"], ...]] = {}`.
  - `class AccessSection(_Section)`:
    - `region: str | None = None` (the `StateSection.region` pattern);
    - `roles: AccessRoles = AccessRoles()`;
    - `users: dict[str, AccessUser] = Field(min_length=1)`;
    - the property `owners -> tuple[str, ...]` (user names with `owner: true`, in file order).
  - `AwsSection.access: AccessSection | None = None`, and `AwsSection.management -> tuple[str, Account] | None` (name and account of type `management`).

- [ ] **Step 1: Write the failing tests** in `tests/test_settings_access.py`. Use a `_load(tmp_path, access: dict) -> Settings` helper built on `repo_config()`, as `tests/test_settings.py::_load_aws` is. Each refusal test asserts `pytest.raises(ConfigError, match=...)` with these fragments:
  - `test_roles_default_when_absent`: the administrator is `AdministratorAccess`, `1h`, `PT1H`; read_only is `ReadOnlyAccess`, `8h`, `PT8H`.
  - `test_a_partial_role_keeps_the_other_defaults`: `roles: {read_only: {session_duration: 4h}}` gives `ReadOnlyAccess`, `PT4H`, with the admin defaults.
  - `test_duration_out_of_range` for `0h`, `13h`, `30m`, `1h30m`, `PT1H`: `whole hours from 1h to 12h`.
  - `test_role_name_characters` for `Read Only` and 33 `A`s: `A-Z a-z 0-9 _ -`.
  - `test_two_roles_with_one_name`: `both named ReadOnlyAccess`.
  - `test_administrator_outlasting_read_only` (`2h` vs `1h`): `administrator.session_duration 2h is longer than read_only.session_duration 1h`.
  - `test_grant_to_unknown_account`: `grants an account not in aws.accounts: staging-x`.
  - `test_grant_of_unknown_role_kind`: the pydantic path `grants`, with `administrator` and `read_only` named.
  - `test_role_granted_twice`: `lists read_only twice for production`.
  - `test_management_admin_needs_owner`: `bob holds administrator in the management account (management) but is not owner: true`.
  - `test_no_owner_holding_management_admin`: `no user with owner: true holds administrator in the management account`.
  - `test_user_name_characters`: `jane doe` is refused.
  - `test_user_names_differing_only_in_case`: `Jane` and `jane` are refused (`differ only in case`) (Review Focus 1).
  - `test_duplicate_email`: `alice and bob share the email`.
  - `test_bad_email` and `test_empty_names`.
  - `test_admin_role_arn_must_name_the_administrator_role`: `roles.administrator.name: Admin` with the fixture's `AWSReservedSSO_AdministratorAccess_…` gives `admin_role_arn of production is not a role of the administrator permission set Admin`.
  - `test_access_is_optional`: the fixture without `access` loads, and `settings.aws.access is None`.
  - `test_owners_in_file_order`: `owners == ("owner-one",)` for the fixture.

- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest -o addopts="" tests/test_settings_access.py -q`. Expected: FAIL (`access` is an unexpected key).

- [ ] **Step 3: Implement the models in `src/jaws/settings.py`.**
  - The per-field checks are field validators. `session_duration` reuses `parse_duration` and accepts only `<n>h` with `1 <= n <= 12`.
  - `AccessSection` has a model validator for the unique role names, the duration rule, the case-folded user names and the unique emails.
  - `AwsSection` has a model validator, `_access_fits_the_registry`, for what needs the accounts: unknown accounts, management admin only for owners, at least one owner holding it, and every account's `admin_role_arn` starting with `AWSReservedSSO_<administrator name>_` after the reserved path.

- [ ] **Step 4: Add the fixture block** to `tests/fixtures/platform/aws.yaml`:

  ```yaml
  access:
    users:
      owner-one:
        given_name: Owner
        family_name: One
        email: owner@example.com
        owner: true
        grants:
          management: [administrator, read_only]
          production: [administrator, read_only]
          development: [administrator, read_only]
  ```

  Then run `uv run python -m tests.test_foundation_fixtures`.

- [ ] **Step 5: Run the suite.** Run `uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest -o addopts="" -q`. Expected: PASS, including `tests/test_no_owner_values.py`.

- [ ] **Step 6: Commit.** `git commit -m "feat(cli): add aws.access, the identity center users, roles and grants"`

### Task 4: The foundation: the person check, and `jaws-foundation` 0.3.0

**Files:**
- Modify:
  - `foundation/config.tf` (`local.account.aws.owners`);
  - `foundation/state.tf` (`admin_sessions`);
  - every `Jaws-Platform/jaws-foundation/aws` pin, `0.2.0` to `0.3.0`, in `foundation/context.tf`, `foundation/spot_service_linked_role.tf`, `foundation/state.tf`, `monitoring/config.tf`, `release-infra/main.tf` and `stacks/bot/main.tf` (both);
  - `src/jaws/product.yaml`.
- Test: `foundation/tests/foundation.tftest.hcl`

**Interfaces:**
- Consumes: `tfstate-bucket`'s `admin_sessions` (Task 1), and `aws.access.users.<name>.owner` from the YAML (Task 3's shape).
- Produces: `local.owner_sessions: map(list(string))`, which is `{ (admin_role_arn) = owners }` when `aws.access` names an owner, and `{}` otherwise.

- [ ] **Step 1: Write the failing test.** In `foundation/tests/foundation.tftest.hcl`, add run `state_bucket_exempts_only_owner_sessions`. With the fixture (which now has `access`), it asserts `module.state_bucket` has a statement `DenyOtherSessionsOf0` whose `ArnEquals` is the fixture's `admin_role_arn`, with `aws:userid` `["*:owner-one"]`. Add run `no_access_no_person_check`: a variables override pointing `config_path` at a copy of the fixture without `access`, under `tests/fixtures/` (the builder picks the path, and `test_foundation_fixtures` regenerates it). It asserts no `DenyOtherSessionsOf` statement.

- [ ] **Step 2: Run it and see it fail.** Run `(cd foundation && terraform init -backend=false && terraform test)`. Expected: FAIL. On 0.2.0 the variable is unknown; after the pin bump the statement is missing.

- [ ] **Step 3: Implement it.**
  - Bump every pin and `product.yaml`.
  - In `config.tf`: `owners = [for name, user in try(local.tool_config.aws.access.users, {}) : name if try(user.owner, false)]`.
  - In `state.tf`: `admin_sessions = length(local.account.aws.owners) > 0 ? { (local.account.aws.admin_role_arn) = local.account.aws.owners } : {}`, with a comment citing the spec.

- [ ] **Step 4: Run the checks.** Run `(cd foundation && terraform test)`, `uv run pytest -o addopts="" tests/test_versions.py tests/test_product.py -q`, `scripts/test-stack-plans.sh`, and the tflint line from AGENTS.md. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat(foundation): exempt only owners' sessions of the admin role on the state bucket"`

### Task 5: The `identity/` stack

**Files:**
- Create: `identity/{versions.tf,providers.tf,variables.tf,main.tf,imports.tf,state.tf,outputs.tf}`
- Create: `identity/tests/identity.tftest.hcl`
- Modify:
  - `Dockerfile` (`COPY identity /opt/jaws/stacks/identity`, beside data-access);
  - `.dockerignore` (its backend and tests, as for the others);
  - `.github/workflows/ci.yml` (job `identity-stack`, modelled on `data-access-stack`: init without a backend, validate, test, tflint);
  - `tests/test_versions.py` (`_stack_files` includes `identity/*.tf`);
  - `tests/test_product_tree.py` (`identity/backend` in `BACKENDS`);
  - `commitlint.config.mjs` and `CONTRIBUTING.md`'s Scopes table (a new scope, `identity: "The identity/ stack and jaws identity"`, which the owner approves with this plan).

**Interfaces:**
- Consumes: Task 2's module inputs, addresses and outputs; Task 1's `owners_only`.
- Produces the stack's variables, all rendered by the CLI in Task 6 (`terraform.tfvars.json`):

  ```hcl
  variable "region"                { type = string }
  variable "management_account_id" { type = string }
  variable "state_bucket"          { type = string }
  variable "context"               { type = object({ name_root = string, organization = string, owner = string, repository = string }) }
  variable "users"                 { type = map(object({ given_name = string, family_name = string, email = string, display_name = optional(string) })) }
  variable "permission_sets"       { type = map(object({ name = string, description = string, session_duration = string, managed_policy_arns = list(string), inline_policy = optional(string) })) }
  variable "assignments"           { type = list(object({ user = string, permission_set = string, account_id = string })) }
  variable "owners"                { type = list(string) }
  variable "adopt"                 { type = object({
                                       users           = map(string)  # user name -> user ID
                                       permission_sets = map(string)  # set key -> permission set ARN
                                       managed_policies = list(object({ permission_set = string, policy_arn = string }))
                                       inline_policies = list(string) # set keys with an inline policy to import
                                       assignments     = list(object({ user = string, permission_set = string, account_id = string }))
                                     }) }
  ```

  It also produces the outputs `access_portal_url`, `identity_store_id`, `permission_sets` and `role_arns` (management account) and `user_ids`.

- [ ] **Step 1: Write the failing test** in `identity/tests/identity.tftest.hcl`. Use a mock AWS provider:
  - `aws_ssoadmin_instances` returns one instance;
  - `aws_organizations_organization.master_account_id` returns `111111111111`;
  - `aws_iam_roles` returns an `AWSReservedSSO_AdministratorAccess_…` ARN;
  - `override_resource` covers each imported address, since a mock provider can't import.

  Use neutral variables: two users, both sets, the three-account grants. The runs:
  - `plans_both_sets`: the read_only set's inline policy JSON denies exactly `secretsmanager:GetSecretValue` and `kms:Decrypt`, on `*`, at least.
  - `state_bucket_is_owners_only`: `module.state_bucket` has `owners_only = true`, and its `admin_sessions` maps the mocked admin role ARN to `var.owners`.
  - `refuses_a_non_management_account`: with `management_account_id = "999999999999"`, `expect_failures = [data.aws_organizations_organization.this]`.
  - `refuses_no_identity_center`: `arns = []`, and `expect_failures` on the instances data source.
  - `outputs`: `access_portal_url == "https://d-0123456789.awsapps.com/start"`.

- [ ] **Step 2: Run it and see it fail.** Run `(cd identity && terraform init -backend=false && terraform test)`. Expected: FAIL, because the directory has no configuration yet.

- [ ] **Step 3: Implement the stack.**
  - **`versions.tf`:** Terraform `>= 1.11, < 2.0`, aws `~> 6.0`, and `backend "s3" {}`.
  - **`providers.tf`:** `region = var.region`, with `default_tags` from `module "context"` (`jaws-foundation//modules/context` 0.3.0, project `var.context.name_root`, environment `prod`, repository `var.context.repository`).
  - **`main.tf`:**
    - the two data sources with `owner-access`'s postconditions, re-worded without owner values, the organization's management account having to equal `var.management_account_id`;
    - `module "access"` (`identity-center-access` 0.3.0).
  - **`state.tf`:** `module "state_bucket"` (`tfstate-bucket` 0.3.0), with:
    - `name = var.state_bucket`, `owners_only = true`;
    - `admin_principal_arns = [module.access.role_arns["administrator"], "arn:aws:iam::${var.management_account_id}:root"]`;
    - `admin_sessions = { (module.access.role_arns["administrator"]) = var.owners }`;
    - a `terraform_data` precondition refusing a null admin role ARN ("the administrator role is not listed by IAM yet: run `jaws identity apply` again in a minute", so the owner is never locked out).
  - **`imports.tf`:** `import` blocks with `for_each` over `var.adopt`, one per address of Task 2 plus the bucket's six resources. The import IDs, which the builder checks against the provider's docs for 6.73.0 (Step 4):
    - user: `"<identity_store_id>/<user_id>"`;
    - permission set: `"<arn>,<instance_arn>"`;
    - managed policy attachment: `"<policy_arn>,<set_arn>,<instance_arn>"`;
    - inline policy: `"<set_arn>,<instance_arn>"`;
    - assignment: `"<user_id>,USER,<account_id>,AWS_ACCOUNT,<set_arn>,<instance_arn>"`;
    - the bucket and its configuration: the bucket name.

    The bucket's imports aren't conditional: the backend needs the bucket. An import block whose target is already in state is ignored, which was checked on 2026-11-29 with `random_id`, so all of them stay.
  - **`outputs.tf`:** the outputs listed above.
  - **Images and CI:** add the Dockerfile line, the `.dockerignore` entries and the CI job, with tflint run with `TF_VAR_*` unset (the stack reads no configuration).

- [ ] **Step 4: Verify the import IDs.** Check each against `https://registry.terraform.io/providers/hashicorp/aws/6.73.0/docs/resources/<resource>#import` and record the URLs in a comment in `imports.tf`. Expected: every format matches. Correct any that doesn't, and say so in the PR.

- [ ] **Step 5: Run the checks.** Run `(cd identity && terraform test)`, `terraform fmt -recursive -check`, `uv run pytest -o addopts="" tests/test_versions.py tests/test_product_tree.py -q`, and `npm run test:commitlint`. Expected: PASS.

- [ ] **Step 6: Commit.** First `git commit -m "chore(repo): add the identity scope"` (`commitlint.config.mjs` and `CONTRIBUTING.md`), then `git commit -m "feat(identity): add the identity stack, adopting what identity center already has"`.

### Task 6: Discovery, drift and the stack's variables (`src/jaws/identity.py`)

**Files:**
- Create: `src/jaws/identity.py`
- Modify: `pyproject.toml` (boto3-stubs extras `identitystore`, `sso-admin`, `organizations`, then `uv lock`)
- Create: `tests/test_identity.py`

**Interfaces:**
- Consumes: Task 3's models; the variable shapes of Task 5.
- Produces, in `jaws.identity`:
  - `STACK = "identity"` and `STATE_KEY = "project=identity/env=prod/identity-prod.tfstate"`;
  - `READ_ONLY_DENY_ACTIONS = ("secretsmanager:GetSecretValue", "kms:Decrypt")`;
  - `def access(settings: Settings) -> AccessSection`, which raises `ConfigError("no aws.access in the configuration: …")` when absent;
  - `def region(settings: Settings) -> str` (`access.region or state.region`);
  - `def management_account_id(settings: Settings) -> str`;
  - `def state_bucket(settings: Settings) -> str` (`f"{name_root}-owner-access-state-{management id}"`);
  - `def backend(settings: Settings) -> str` (as `platform_backend`, with that bucket, `STATE_KEY` and `region`);
  - `@dataclass(frozen=True) class Instance`: `arn: str`, `identity_store_id: str`, and the property `portal_url -> str`;
  - `def instance(sso_admin) -> Instance`, which raises `PreflightError` unless there's exactly one;
  - `@dataclass(frozen=True) class Grant`: `user: str`, `permission_set: str`, `account_id: str`;
  - `def grants(settings: Settings) -> list[Grant]`, in file order, administrator before read_only;
  - `@dataclass class Discovery`:
    - `users: dict[str, str]`, `permission_sets: dict[str, str]`;
    - `managed_policies: list[tuple[str, str]]`, `inline_policies: list[str]`;
    - `assignments: list[Grant]`;
    - `warnings: list[str]`;
  - `def discover(settings: Settings, inst: Instance, sso_admin, identitystore) -> Discovery`;
  - `def render_tfvars(settings: Settings, inst: Instance, found: Discovery) -> dict[str, Any]`, matching Task 5's variables.

- [ ] **Step 1: Write the failing tests** in `tests/test_identity.py`. Use botocore `Stubber`s on real `boto3.client("sso-admin" | "identitystore", region_name="us-east-1")`, and the fixture settings with a test-local second user where needed:
  - `test_state_bucket_and_backend`: `state_bucket == "<fixture name_root>-owner-access-state-111111111111"`, and the backend text has `key          = "project=identity/env=prod/identity-prod.tfstate"`.
  - `test_grants_follow_the_configuration`: the fixture gives six grants. The order is management, production, development; within each, administrator then read_only.
  - `test_discover_adopts_an_existing_user_and_set`: `GetUserId` returns an ID for `owner-one`, and `DescribeUser` returns the matching email. `ListPermissionSets`/`DescribePermissionSet` return `AdministratorAccess` only. `ListManagedPoliciesInPermissionSet` returns AdministratorAccess. There's no customer-managed policy, no inline policy and no boundary (`ResourceNotFoundException`). `ListAccountAssignmentsForPrincipal` returns the three admin assignments. Expect `users == {"owner-one": id}`, `permission_sets == {"administrator": arn}`, three assignments, and `warnings == []`.
  - `test_discover_creates_what_does_not_exist`: `GetUserId` gives `ResourceNotFoundException`. Expect empty `users` and no error.
  - `test_discover_refuses_a_user_whose_email_differs`: `ConfigError` matching `owner-one exists in Identity Center with another email`. The message must not contain either email.
  - `test_discover_refuses_a_user_name_differing_in_case`: `DescribeUser.UserName == "Owner-One"`, which gives `ConfigError` matching `differs only in case` (Review Focus 1).
  - `test_discover_warns_on_extra_policies`: the adopted admin set also has a customer-managed policy and an inline policy. Expect two warnings naming the set and the policy kind. Neither is in `managed_policies` or `inline_policies`.
  - `test_discover_warns_on_unlisted_assignments`: the user also has `read_only` in an account with no such grant. A group holds `administrator` in production, from `ListAccountAssignments` per account of `ListAccountsForProvisionedPermissionSet`. Expect two warnings, and neither is imported.
  - `test_render_tfvars`:
    - `permission_sets["read_only"]` has `session_duration == "PT8H"`, `managed_policy_arns == ["arn:aws:iam::aws:policy/ReadOnlyAccess"]`, and an `inline_policy` whose JSON denies `READ_ONLY_DENY_ACTIONS`;
    - `administrator` has no inline policy;
    - `owners == ["owner-one"]`;
    - `adopt` mirrors the `Discovery`;
    - no value of the rendered dict contains `@` except the users' emails.

- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest -o addopts="" tests/test_identity.py -q`. Expected: FAIL (`ModuleNotFoundError: jaws.identity`).

- [ ] **Step 3: Implement `jaws.identity`** with these calls:
  - `sso-admin`: `list_instances`, the `list_permission_sets` paginator, `describe_permission_set`, `list_managed_policies_in_permission_set`, `list_customer_managed_policy_references_in_permission_set`, `get_inline_policy_for_permission_set` (an empty `InlinePolicy` means none), `get_permissions_boundary_for_permission_set` (`ResourceNotFoundException` means none), `list_account_assignments_for_principal`, `list_accounts_for_provisioned_permission_set` and `list_account_assignments`;
  - `identitystore`: `get_user_id`, with `AlternateIdentifier={"UniqueAttribute": {"AttributePath": "userName", "AttributeValue": name}}`, and `describe_user`.

  The rules:
  - Only users and sets the configuration names are looked at. The user-email comparison folds case.
  - The context for `render_tfvars` comes from `settings.context` and the first of `platform.repositories`, as the foundation's `Repository` tag does.

- [ ] **Step 4: Run the suite.** Run `uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest -o addopts="" -q`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat(identity): discover what identity center has, refuse a changed email and report drift"`

### Task 7: `jaws identity plan` and `jaws identity apply`

**Files:**
- Modify: `src/jaws/identity.py` (the credentials check, the summary and the runner)
- Modify: `src/jaws/stack.py` (`Terraform.show_json(planfile: Path) -> dict[str, Any]`, running `terraform show -json <planfile>`)
- Modify: `src/jaws/cli.py` (`identity_app = typer.Typer(help="IAM Identity Center access: who can sign in to which accounts, as which role (aws.access). Run only from the owner's shell.")`, registered as `identity`)
- Create: `tests/test_identity_cli.py`, `tests/test_identity_guards.py`

**Interfaces:**
- Consumes: Task 6's functions; `PlatformTerraform` and `_working_copy` from `jaws.platform`.
- Produces:
  - `def check_owner_shell(sts, settings: Settings, environ: Mapping[str, str]) -> str`, which returns the caller ARN. It raises `PreflightError` when:
    - `GITHUB_ACTIONS` or `CI` is set;
    - the account isn't the management account;
    - the caller is neither root nor a session of `AWSReservedSSO_<administrator name>_*` whose session name is an owner.

    The message names the profile `<management account name>-admin` (Review Focus 4). It has no `JAWS_SKIP_ROLE_CHECK`.
  - `class IdentityTerraform(PlatformTerraform)`: it takes `settings`, `logger` and `tfvars`. It uses `PlatformStack("identity", state_project="identity", databricks=False)`, which is never added to `PLATFORM_STACKS`. It overrides `backend()` to `identity.backend(settings)`, and the region in `_environment` to `identity.region(settings)`.
  - `@dataclass class Summary`:
    - `imports`, `creates`, `updates`, `deletes`, `replaces`: each `list[str]` of resource addresses;
    - the properties `deleted_users -> list[str]` and `has_changes -> bool`;
    - `def summarize(plan: dict[str, Any]) -> Summary`, from `resource_changes[].change.actions` and `change.importing`;
    - `def render_summary(summary: Summary, warnings: list[str]) -> str`.
  - The CLI commands `identity plan` and `identity apply`.

- [ ] **Step 1: Write the failing tests.**
  - **In `tests/test_identity_cli.py`:**
    - `check_owner_shell` with a Stubber on STS:
      - `test_refuses_ci_environment` (`GITHUB_ACTIONS=true`);
      - `test_refuses_another_account`;
      - `test_refuses_the_read_only_role` (`assumed-role/AWSReservedSSO_ReadOnlyAccess_abc/owner-one`: `use the management-admin profile`);
      - `test_refuses_a_non_owner_admin` (`…/AdministratorAccess_abc/bob`);
      - `test_refuses_a_ci_role` (`assumed-role/jaws-infra-ci-apply/x`);
      - `test_accepts_an_owner_admin_session`;
      - `test_accepts_root`.
    - `summarize` on a hand-written plan JSON:
      - one import (`change.importing`), one create, one update, one delete of `module.access.aws_identitystore_user.this["bob"]`, and one `["delete","create"]`. Expect the lists, with `deleted_users == ["bob"]`;
      - `render_summary` names `bob` under "Deletes the Identity Center user", and lists warnings under "Not managed by Jaws".
    - `apply`, with `typer.testing.CliRunner` and `IdentityTerraform` monkeypatched with a fake whose `plan`/`show_json`/`apply` record calls:
      - `test_apply_refuses_without_a_terminal` (stdin not a TTY: `apply needs an interactive terminal to confirm`; `plan` is never called) (Review Focus 2);
      - `test_apply_with_no_changes_does_not_prompt` (prints `No changes.`, exit 0, `apply` never called) (Review Focus 3);
      - `test_apply_applies_only_after_yes` (input `yes`: `apply` is called with the same planfile that `show_json` read);
      - `test_apply_stops_on_anything_else` (input `y`: `apply` is not called, exit 1);
      - `test_apply_names_deleted_users_in_the_prompt`.
  - **In `tests/test_identity_guards.py`:**
    - `test_no_workflow_or_action_names_jaws_identity`: no file under `.github/` contains `identity plan`, `identity apply`, `identity profiles` or `stacks/identity`, and the assertion message names only the file;
    - `test_identity_is_not_a_platform_stack`: `"identity" not in PLATFORM_STACKS`, and `platform_stack("identity")` raises `ConfigError`.

- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest -o addopts="" tests/test_identity_cli.py tests/test_identity_guards.py -q`. Expected: FAIL on the missing names.

- [ ] **Step 3: Implement it.**
  - **`plan`:** `access()`, then `check_owner_shell`, then `instance`, then `discover` (inside `phase("discover")`). Then `IdentityTerraform(tfvars=render_tfvars(...))`, in `_working_copy`: `init`, `plan(out=planfile)`, `show_json`. Then print `render_summary`. The exit code is 0 with no changes and 2 with changes, matching `PLAN_CHANGES`.
  - **`apply`:** first refuse a non-TTY stdin. Then do as `plan`, and with changes, prompt:

    ```
    Apply these changes to Identity Center? This deletes: <users or "nobody">. Type yes:
    ```

    Only `yes` applies, and it applies the same planfile.
  - Both commands use `_command(body)(ctx)` and boto3 sessions in `identity.region(settings)`.

- [ ] **Step 4: Run the suite.** Run `uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest -o addopts="" -q`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat(identity): add jaws identity plan and apply, from the owner's shell only"`

### Task 8: `jaws identity profiles`

**Files:**
- Modify: `src/jaws/identity.py` and `src/jaws/cli.py`
- Test: `tests/test_identity_profiles.py`

**Interfaces:**
- Consumes: `grants`, `instance`, `region` and `check_owner_shell`'s STS caller lookup (`aws.caller_identity`).
- Produces: `def profiles(settings: Settings, user: str, portal_url: str) -> str`, and the command `jaws identity profiles [USER]`.

- [ ] **Step 1: Write the failing tests.**
  - `test_profiles_for_the_owner`: on the fixture, with portal `https://d-0123456789.awsapps.com/start`, the output is exactly, in order:

    ```
    [sso-session <name_root>]
    sso_start_url = https://d-0123456789.awsapps.com/start
    sso_region = us-east-1
    sso_registration_scopes = sso:account:access

    [profile management-admin]
    sso_session = <name_root>
    sso_account_id = 111111111111
    sso_role_name = AdministratorAccess
    region = us-east-1

    [profile management-readonly]
    …
    ```

    It continues through `production-admin`, `production-readonly`, `development-admin` and `development-readonly`, ending in one newline, with no indentation.
  - `test_profiles_only_for_grants`: a user with `production: [read_only]` gets the session and `production-readonly` only.
  - `test_unknown_user`: `ConfigError` naming the configured users (Review Focus 5).
  - `test_user_without_grants`: `ConfigError` matching `bob has no grants` (Review Focus 5).
  - `test_profiles_defaults_to_the_caller`: the CLI with no argument and STS ARN `…/AWSReservedSSO_AdministratorAccess_abc/owner-one` prints owner-one's blocks. A non-SSO caller gets `name the user`.

- [ ] **Step 2: Run them and see them fail.** Run `uv run pytest -o addopts="" tests/test_identity_profiles.py -q`. Expected: FAIL.

- [ ] **Step 3: Implement `profiles`** and the command. `profiles` needs only management-account credentials, for `list_instances` and STS. It doesn't run `check_owner_shell`'s owner rule, so the read-only profile can print it. It still refuses CI and other accounts.

- [ ] **Step 4: Run the suite.** Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat(identity): print a user's aws config profiles for their grants"`

### Task 9: Docs, and the PR

**Files:**
- Create: `docs/identity.md`
- Modify:
  - `README.md` (the command table rows for `identity plan|apply|profiles`, all "the owner's shell"; the configuration section's `aws.access`; the Owner hand-off);
  - `AGENTS.md` (the `jaws identity` commands join the never-run list beside `jaws apply`; the identity stack joins the "never plan against real state" rule);
  - `docs/tagging.md` only if it names `owner-access`'s tags.

- [ ] **Step 1: Write `docs/identity.md`** with these sections:
  - **One-time console setup:** carried over from the hub's `owner/owner-access.md`, with "Send email OTP" and MFA at every sign-in. The owner gives the builder its text or a path, because the runbook holds the email.
  - **The `aws.access` keys:** a table of key, default and rule.
  - **The rules:** grants, owners, durations, and the refusals.
  - **Running it:** the hub's image, with credentials from `aws configure export-credentials --profile <management>-admin --format env` passed with `--env-file`, and `docker run -it` for `apply`. Also from a checkout, with `JAWS_CONFIG` and `JAWS_STACKS_ROOT=$PWD`.
  - **Onboarding a person:** the five steps of the spec's user story.
  - **Offboarding.**
  - **Daily use:** `<account>-readonly` by default, and `<account>-admin` for changes.
  - **What Jaws refuses and what it reports:** adoption.
  - **The emergency path:** each account's root user.
  - **Migrating off `owner/owner-access/`:** Part C's steps O4–O6, with the exact `terraform state rm` addresses.

- [ ] **Step 2: Verify.** Run `uv run pytest -o addopts="" -q` (the doc and README tests). Then `rg -n "owner-access" README.md AGENTS.md docs/identity.md`; expected: only the migration section and history.

- [ ] **Step 3: Commit, push, open the PR.** Commit `git commit -m "docs(identity): document identity center access, onboarding and the migration"`. Open the PR titled `feat(identity): manage identity center access from aws.access`. Under Why, cite #349 and the spec. List the owner steps O2–O7.

**O2 (owner):** merge the PR, then the release PR, 08:00–24:00 MT.

---

# Part C: The hub (`JWall-Engineering/platform`)

### Task 10: Upgrade the hub to the new Jaws

- [ ] **Step 1:** Wait for, or let the owner dispatch, `upgrade.yml`. Its PR bumps the image's `FROM`.
- [ ] **Step 2:** Read the PR's plans by conclusion and comment. Expected: no changes in every stack. The foundation family's pin moves from 0.2.0 to 0.3.0, but `admin_sessions` is empty while there's no `aws.access`. An output-only `public_ip` change in Monitoring is the known drift.
- [ ] **O3 (owner):** merge it, then its release PR.

### Task 11: Add `aws.access` to the hub

**Files:**
- Modify: `config/aws.yaml`, with the Edit tool only. Update the header comment: `admin_role_arn` now points at `docs/identity.md`, and `access` is documented.

- [ ] **Step 1:** Add the `access` block:
  - the owner's user name is `context.owner`'s value, today's Identity Center user name;
  - `given_name` and `family_name` as in `owner-access`;
  - `email: OWNER-FILLS-IN`;
  - `owner: true`;
  - `grants` for `management`, `production` and `development`, each `[administrator, read_only]`.

  Commit on a branch, `feat(config): grant identity center access from aws.access`. Do not push.
- [ ] **O4 (owner):** replace `OWNER-FILLS-IN` with their email, amend, push, and open the PR, or ask the agent to open it after the push.
- [ ] **Step 2:** Read the PR's foundation plan. Expected: one in-place update, `module.state_bucket.aws_s3_bucket_policy.this`, adding `DenyOtherSessionsOf0`, and nothing else.
- [ ] **O4, continued (owner):** merge it and its release. Then check that the owner can still read the state: `aws s3 ls s3://<state bucket>/ --profile jaws-prod`.

### O5 (owner): The first identity apply

- [ ] Run `jaws identity plan` from the owner's shell (`docs/identity.md`, "Running it"). Expected, exactly as in the spec's migration step 5:
  - **imports:**
    - the user;
    - the `AdministratorAccess` set and its policy attachment;
    - three admin assignments;
    - the bucket's six resources;
  - **creates:**
    - the `ReadOnlyAccess` set, its managed attachment and its inline policy;
    - three read-only assignments;
  - **updates in place:** only the bucket policy (exact role ARN plus person check), descriptions and tags. The policy shows as `(known after apply)`: the role lookup waits for the new read-only assignments. After the apply, `aws s3api get-bucket-policy` shows the exact role ARN and `*:<owner>`;
  - **no** deletes or replacements, and no refusal;
  - **warnings:** reviewed.
- [ ] Run `jaws identity apply`, and type `yes`.
- [ ] Run `jaws identity profiles` and replace the `~/.aws/config` blocks. The profile names change from `jwall-admin`/`jaws-prod`/`jaws-dev` to `management-admin`/`production-admin`/`development-admin`, plus the `-readonly` ones.

### O6 (owner) and Task 12: Retire `owner/owner-access/`

- [ ] **O6:** from the hub's root, run `terraform -chdir=owner/owner-access init -backend-config=backend/prod.hcl`. Then run `terraform state rm` for every address that `terraform -chdir=owner/owner-access state list` prints, in one command. Expected: `state list` then prints nothing. Never run `apply` there again.
- [ ] **Task 12, Step 1:** on a hub branch:
  - delete `owner/owner-access/` and `owner/owner-access.md`;
  - remove the `owner-access` job from `.github/workflows/ci.yml` and its entry from `.github/dependabot.yml`;
  - update `owner/README.md`;
  - in `tests/platform/test_owner_folders.py`, drop owner-access, and keep billing-export and its owner-only bucket test;
  - add `test_no_workflow_names_jaws_identity`, mirroring jaws's guard.
- [ ] **Step 2:** Run the hub's test suite (per its AGENTS.md). Expected: PASS.
- [ ] **Step 3:** Commit `refactor(owner)!: retire owner-access for jaws identity` and open the PR. Its plans show no changes.
- [ ] **O6, continued (owner):** merge.

### O7 (owner) and Tasks 13–14: The checks by hand

- [ ] **Task 13:** a hub PR adding a test user (the owner fills in the email) with `production: [read_only]`. The owner merges it, then runs `jaws identity apply`.
- [ ] **O7, the test user:**
  - Sign in as them, and expect only `production` / `ReadOnlyAccess`.
  - With that role: `aws s3 cp` into any bucket fails, `aws s3 ls s3://<production state bucket>/` is denied, reading a records bucket object is denied, `aws ssm get-parameter --with-decryption` on a SecureString is denied, and `aws secretsmanager get-secret-value` is denied.
  - Briefly grant them `administrator` in `production` by PR and apply. Their `aws s3 ls` of the production state bucket is denied. Then revert by PR and apply.
- [ ] **O7, the owner's portal:** both roles under all three accounts, with 1-hour and 8-hour sessions.
- [ ] **Task 14:** a hub PR removing the test user. `jaws identity plan` names them under "Deletes the Identity Center user"; the owner applies, and the user is gone from the console.
- [ ] Close #349 with the results.
