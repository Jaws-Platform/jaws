# Identity Center access from the hub

**Status.**
- Designed on 2026-11-29 from issue #349, with the owner's answers to its open questions.
- It replaces the hub's `owner/owner-access/` folder, the stopgap of the hub split's spec ([2026-11-22-hub-split-design.md](2026-11-22-hub-split-design.md), 6.9), for access. `owner/billing-export/` is untouched.

## Intent

Today a platform's people have one way into its accounts: the `AdministratorAccess` permission set, with one-hour sessions.
- Anyone who only wants to look, at a dashboard, a log or a failed plan, has to take full write access. That is also the session that coding agents and other tools on their machine can use.
- The access lives in the hub's `owner/owner-access/`, a hand-written root that hard-codes one user, one permission set and one session length. A platform that adopts Jaws has to copy and edit it. It can't give a second person access without granting them everything, and a Jaws upgrade can't improve it.

Jaws should manage Identity Center access to the accounts in the registry: who can get in, to which accounts, and as which role. The hub configures it. Two roles ship: **Administrator**, for changes, and **ReadOnly**, for looking. A person signing in to the AWS access portal sees exactly the accounts and roles the hub granted them.

## Goals

1. Access is configured in the hub's `config/aws.yaml`, under `aws.access`, and needs no Terraform in the hub.
2. Two fixed role kinds, `administrator` and `read_only`, whose permissions Jaws owns. The hub chooses only each one's name and session length.
3. Grants are explicit, per user and per account.
4. Nobody can lock the platform out by configuration, and only owners hold admin in the management account.
5. The hardened state bucket policies exempt only owners' sessions, not every session of the admin role.
6. It runs only from the owner's shell with management-account credentials. No CI role or workflow ever reaches it.
7. The existing platform moves onto it in place. Its user keeps its passkeys, and its `AdministratorAccess` permission set keeps its role and the role's ARN.
8. `jaws bootstrap` can later call the same stack, so a new platform gets its owner and both roles on day one.

## Non-goals

- **Groups (teams).** Grants to an Identity Center group come later. Nothing here may rule them out: grants stay a map of account to role kinds, so a group can reuse the shape.
- **A third, custom role kind.** Later.
- **How grants relate to a project's environments** once #294 lets projects choose accounts. Grants are by account, and #294 doesn't change them.
- **Keeping names and emails out of git.** A platform that wants them private keeps its hub private.
- **The person check on other buckets.** Only the state buckets get it (below). Site, records and dataset buckets keep today's role-level exemptions (the designer's call: an admin can already change those buckets' contents through infrastructure, so a person check there protects little).

## Anti-goals

- **A CI role with Identity Center or management-account permissions**, even indirectly. That is the one thing the hub split rules out.
- **An owner value in the product.** No user name, email or account in the stack or the CLI; the owner-value guard (`tests/test_no_owner_values.py`) must pass.
- **A silent deletion.** Removing a user deletes their Identity Center user. The plan, and the apply's confirmation, name every user being deleted.
- **Recreating what exists.** Recreating the owner's user drops its passkeys. Recreating the admin permission set gives its role a new suffix, which breaks `admin_role_arn` and every bucket policy that names it.

## Constraints

- **Identity Center** is enabled once in the console, as an organization instance in the management account. The stack checks that, as `owner-access` does today, and never creates an instance.
- **Session lengths** are whole hours from 1 to 12, Identity Center's limits. Both are also capped by the Identity Center sign-in, a console setting (12 hours in today's runbook).
- **The owner-only state bucket.** It lives in the management account, named `<name_root>-owner-access-state-<management account ID>` (today `jaws-owner-access-state-650503560686`). It was created by hand, because a backend can't create its own bucket, and `owner-access/state.tf` manages it today. It also holds `owner/billing-export/`'s state (`project=billing-export/...`). Its policy, `DenyAllButTheOwner`, denies every S3 action to every principal except the admin role, matched by name, and root.
- **Terraform** `>= 1.11` (the image's is 1.14.7) and the AWS provider `~> 6.0` (6.73.0 today). The provider has the lookups adoption needs: `aws_identitystore_users`, `aws_ssoadmin_permission_sets` and `aws_ssoadmin_permission_set`, but no data source that lists account assignments.
- **Import blocks belong to the root module.** Adoption lives in the stack, not in the module.
- **Shared modules come from the Registry**, pinned to an exact version (jaws AGENTS.md). Every resource in the stack comes from a `jaws-foundation` module, so the owner-only bucket goes through one too.
- **The `aws:userid` of an Identity Center session** is `<role unique ID>:<Identity Center user name>`. Identity Center sets the session name to the user name: `assumed-role/AWSReservedSSO_AdministratorAccess_<suffix>/jwallace145` today.
- **Privacy.** The owner's email will sit in the hub's `config/aws.yaml`. It is already in the public hub's `owner/owner-access/main.tf`, so this adds no new exposure. The owner's privacy hook refuses commands that name a file holding the email beside an ID-like value: builders read that file only through scripts that print key paths and counts. The product's fixtures use `@example.com`.

## Approaches

The owner chose both on 2026-11-29.

**1. How the new stack takes over the existing user and permission set**
- **A. The stack adopts what already exists (chosen).** It looks up users by user name and permission sets by name in Identity Center, and imports any it finds that it doesn't manage yet. Once a resource is in state its import block does nothing. There are no owner values in the product, and the same code serves the migration, `jaws bootstrap` and any platform that set Identity Center up by hand.
- B. A one-time state move by hand, from `owner-access`'s state to the new stack's. Less code, but a fiddly step done by hand, and it gives the next platform nothing.
- `moved` blocks were ruled out: they can't use expressions, so they'd have to name the owner's user in the product.

**2. How the bucket exemptions check the person**
- **A. Keep `admin_role_arn` and add a person check (chosen).** `admin_role_arn` stays in the registry, hand-copied as today. Its permission set keeps its name, so the ARN doesn't change. The state bucket modules gain a second deny: a request from that admin role whose `aws:userid` isn't `*:<an owner's user name>` is refused. The owners come from `aws.access.users`.
- B. Read every account's role ARN, by having the stack assume a role into each member account. That matches the issue's wording, but it hands an owner-shell stack cross-account access, and invited accounts may lack `OrganizationAccountAccessRole`.
- C. Match the admin role by its name pattern plus `aws:userid`. That leaves no ARN to copy, but it loosens the modules' exact-ARN rule and loses the foundation's guard against locking the owner out.

**3. What the read-only role may read**
- **A. `ReadOnlyAccess`, plus an explicit deny on reading secret values (chosen).** It reads logs and metadata but never a secret.
- B. `ViewOnlyAccess`. Safest for an 8-hour session, but it can't read log events, which is most of what "looking" is for.
- C. `ReadOnlyAccess` alone. It can read SecureStrings and secrets wherever a key policy allows.

## Design

### The configuration: `aws.access`

It sits under the existing `aws` section, beside the registry it refers to (`src/jaws/settings.py`, `AwsSection`). It is optional: without it, `jaws identity` refuses to run, and the foundation's state bucket keeps today's role-only exemption.

```yaml
aws:
  primary: production
  access:
    region: us-east-1             # optional: the Identity Center instance's region (default below)
    roles:                        # optional: every key has a default
      administrator:
        name: AdministratorAccess # the permission set's name, and the role in the portal
        session_duration: 1h
      read_only:
        name: ReadOnlyAccess
        session_duration: 8h
    users:
      <user name>:                # the Identity Center user name: what they sign in with
        given_name: <given name>
        family_name: <family name>
        email: <email>
        display_name: <optional; defaults to "<given> <family>">
        owner: true               # default false
        grants:                   # default {}: the user exists but has no access
          management: [administrator, read_only]
          production: [administrator, read_only]
          development: [administrator, read_only]
  accounts:
    ...
```

**Keys and defaults:**
- `roles.administrator`: `name` defaults to `AdministratorAccess`, `session_duration` to `1h`. The default name is today's on purpose: renaming the existing set changes its role's suffix.
- `roles.read_only`: `name` defaults to `ReadOnlyAccess`, `session_duration` to `8h`, a working day.
- A partial `roles` keeps the defaults for whatever it leaves out.
- `region` defaults to `state.region` (the designer's call: the registry records no region today, and Identity Center sits beside the state on today's platform).
- User names follow Identity Center: 1–128 characters from `A-Z a-z 0-9 + = , . @ _ -`.

**Jaws refuses:**
- a `session_duration` that isn't whole hours from `1h` to `12h`, written as the rest of the configuration writes durations (`parse_duration`'s style, in hours only). Jaws converts it to ISO 8601 (`PT1H`).
- a role `name` outside `A-Z a-z 0-9 _ -`, or longer than 32 characters (Identity Center's limit).
- two roles with the same name.
- an `administrator.session_duration` longer than `read_only.session_duration`. The role that can mutate the environment expires first.
- a grant to an account that isn't in `aws.accounts`, a role kind other than `administrator` or `read_only`, or a role listed twice for one account.
- `administrator` in the account of type `management` for a user without `owner: true`. Admin there controls Organizations, Identity Center and billing, so it can grant anything or take the owner's access away.
- a configuration with no user that is `owner: true` and holds `administrator` in the management account.
- an empty `given_name`, `family_name` or `email`, an email that isn't an address, or two users with the same email (the designer's call: two users sharing an inbox share its one-time passwords).
- an `admin_role_arn`, on any account, whose role name doesn't start with `AWSReservedSSO_<administrator name>_`. This catches a renamed administrator role before it drops the owner from the bucket exemptions.

The product's fixture (`tests/fixtures/platform/aws.yaml`) gains an `access` block with neutral values (`owner@example.com`, made-up user names).

### The identity stack

A new platform-level root module in jaws, `identity/`, beside `foundation/`, `monitoring/` and `data-access/`. The image ships it at `/opt/jaws/stacks/identity` (the designer's call on the folder: it is a platform stack, not one rendered per project, like the other three).

- **Its variables are rendered by the CLI** from `aws.access`, `aws.accounts` and `context`, as data access's are (`jaws access render`). The defaults and refusals then live only in the schema, and the stack holds no owner value. This replaces an earlier draft's "it reads the configuration itself", changed while planning.
- **It runs in the management account,** in `aws.access.region`, and checks, as `owner-access` does today:
  - Identity Center has exactly one instance there;
  - the caller's account is its organization's management account, and is the registry's `management` account.
- **It manages, through the reworked `identity-center-access` module:**
  - every user in `aws.access.users`;
  - two permission sets:
    - administrator: `AdministratorAccess`, with the configured name and session length;
    - read_only: `ReadOnlyAccess`, with its name and session length, plus an inline policy denying `secretsmanager:GetSecretValue` and `kms:Decrypt`. That stops Secrets Manager values and SSM SecureString decryption whatever a key policy allows. The builder may add actions that read other secret values;
  - one account assignment per user, role kind and granted account.
- **It manages its own state bucket,** the owner-only bucket above, through `jaws-foundation`'s `tfstate-bucket` module and its new owners-only mode (below). That replaces `owner-access/state.tf`. The bucket's policy keeps today's meaning:
  - TLS only;
  - every statement a deny;
  - every S3 action denied to every principal except root and the owners' admin sessions.

  The read-only role, any other admin and every other principal in the account are denied, so neither the identity state, with every user's email, nor billing-export's state is readable by them. The policy names the management account's admin role by its exact ARN, which the stack can read in its own account, and adds the person check. It must never leave the owner without access, so the stack refuses to write it without the admin role's ARN.
- **Adoption (approach 1A).** The stack has import blocks with `for_each`, driven by lookups:
  - every configured user that already exists in the identity store, found by user name;
  - every permission set that already exists with a configured name, with its managed-policy attachments;
  - every existing account assignment of an adopted user and an adopted permission set to a granted account;
  - its state bucket and the bucket's configuration, which always exist because the backend needs them.

  Adoption must never fail a plan because something doesn't exist yet. A new grant for an adopted user, for example, is created, not imported. The provider has no data source listing assignments, so the builder chooses how existing ones are found. One option is for the CLI to list them with the SDK (`ListAccountAssignmentsForPrincipal`) and pass them to the stack as a variable.
- **Access the configuration doesn't describe** (the owner's choice, 2026-11-29: refuse the dangerous case, report the rest):
  - **Refused:** adopting an existing user whose primary email differs from the configuration's. It may be a different person with that user name, and adopting would hand their account, passkeys and all, to the configured grants. The plan fails and names the user. The fix is by hand: correct the configuration, or rename or remove the user in the console.
  - **Reported and left alone:** these appear as warnings in the plan's summary and the apply's confirmation, and Jaws neither imports nor removes them:
    - on an adopted permission set, any policy Jaws doesn't define: another managed policy, a customer-managed policy, an inline policy or a permissions boundary;
    - any account assignment of a managed user or permission set that no grant names, whether made before adoption or in the console since.
  - Users and permission sets Jaws doesn't manage at all, such as an app's, are not Jaws's business and aren't reported.
  - So "a person sees exactly the accounts and roles the hub granted them" holds for what Jaws manages, and any drift from it is shown at every plan.
- **Its state** is in that bucket, at a new key, `project=identity/env=prod/identity-prod.tfstate`. The CLI writes the backend, as `jaws platform` does for the platform stacks (`jaws.platform.platform_backend`).
- **Its outputs:**
  - the access portal URL;
  - the identity store ID;
  - each role kind's permission set ARN and name;
  - each permission set's role ARN in the management account;
  - each user's ID.

### The module: `identity-center-access` in `terraform-aws-jaws-foundation`

Today it creates one user and one permission set together, so a second role or a second person can't be a second call. It is reworked into one call that takes:
- `users`: a map keyed by user name of `{given_name, family_name, email, display_name}`;
- `permission_sets`: a map keyed by a caller's key of `{name, description, session_duration, managed_policy_arns, inline_policy}` (the inline policy is optional);
- `assignments`: a list of `{user, permission_set, account_id}`, referring to the maps' keys.

**Changes beyond the inputs:**
- Resources are keyed by user name, by permission-set key and by `<user>/<set>/<account>`. Adding or removing one touches only it.
- **Outputs:**
  - each user's ID;
  - each permission set's ARN, name and session duration;
  - each set's role ARN in the provider's account, null until IAM lists it, as today;
  - each set's role path and name pattern, so a caller in another account can match its role.

  The issue asked for each set's role ARN in every account. That is dropped (approach 2A): a module can only read roles where its provider runs.
- **Lifecycle:**
  - The user's `prevent_destroy` goes, so offboarding can delete a user.
  - The permission sets keep theirs. Renaming a role recreates its set, which breaks the role ARN, so it stays a deliberate act, done with `terraform state rm`.
- The input validations stay, applied per element: names, emails, ISO 8601 hours, policy ARNs.
- **`terraform test` covers:**
  - two users;
  - two sets;
  - assignments across accounts;
  - every refused input;
  - that removing a user plans a destroy.

It is a breaking change, released as `jaws-foundation` 0.3.0. The hub's `owner-access` pins 0.2.0 and is unaffected until it retires.

**`tfstate-bucket` gains an owners-only mode,** in the same release. Today it builds one of two policies: TLS-only (an empty `prefix_access`, which ignores `admin_principal_arns`) or the hardened, prefix-by-prefix one. The new mode builds today's owner-only bucket policy: the TLS deny, plus a deny of every S3 action, on the bucket and its objects, to every principal not in `admin_principal_arns`. It is exclusive with `prefix_access`, and tests cover it.

**`tfstate-bucket` also gains the person check,** in the same release, working in both the hardened and the owners-only modes. Its new input maps an exempt principal's ARN to the session names allowed to use it, for example `admin_sessions = { "<admin role ARN>" = ["<owner>", ...] }`. For each entry the policy adds a deny on every action:
- whose principal is that ARN (`ArnEquals aws:PrincipalArn`), and
- whose `aws:userid` matches none of `*:<session name>` (`StringNotLike`).

Principals not in the map, such as the CI roles and root, are unaffected. An empty map produces exactly today's policy, so the pin bump alone changes nothing. Tests cover both cases.

### The foundation

`foundation/state.tf` passes the person check to the production state bucket. The admin role is the primary account's `admin_role_arn`, and the session names are every user with `owner: true`. Without `aws.access` the map is empty and nothing changes. With it, the state bucket exempts only owners' sessions of the admin role, and a non-owner admin is denied there, even for `s3:PutBucketPolicy`. The foundation's guard on `admin_role_arn` stays.

### The CLI: `jaws identity`

`jaws access` is taken by datasets (`jaws access render`), so the commands are `jaws identity` (the designer's call).

- **`jaws identity plan`:**
  - copies the stack to a working directory and writes its backend;
  - finds what adoption needs;
  - plans and prints a summary that names every user, assignment and permission set it creates, imports, changes or deletes.
- **`jaws identity apply`:** the same plan, then a typed confirmation, then an apply of exactly that saved plan. Every deleted user and every replacement is named in the prompt.
- **`jaws identity profiles [<user>]`:**
  - prints the `~/.aws/config` blocks for that user's grants: one `[sso-session <name_root>]` with the portal URL and region, then one profile per account and role;
  - without a user, prints the caller's own, from the session name (the designer's call);
  - profiles are named `<account>-admin` and `<account>-readonly` (the designer's call, with no new registry key). Today's `jwall-admin`, `jaws-prod` and `jaws-dev` get these names, and the migration docs say so;
  - replaces `terraform output -raw aws_config`.
- **Credentials.**
  - Every command refuses to run unless the caller is in the registry's management account.
  - It also refuses when it detects CI (`GITHUB_ACTIONS` or `CI` set) or a `<name_root>-*-ci-*` role.
  - It has no `JAWS_SKIP_ROLE_CHECK` override.
- **Where it runs:** where the other owner-shell commands run, `uv run jaws` from a checkout with `JAWS_CONFIG` at the hub's `config/`, or the hub's image with the owner's AWS credentials mounted. The builder documents both, or picks one.
- **Guards, as tests:**
  - jaws: no workflow or action names `jaws identity` or the `identity` stack, and `PLATFORM_STACKS` doesn't hold it, so `jaws platform plan|apply` refuses it;
  - the hub: the guard that `owner-access` has today moves to `identity`;
  - `tests/test_ci_roles.py` already keeps every CI role off Identity Center and Organizations, and stays.

### Migration of the existing platform

The order holds. The owner merges each hub PR and runs the shell steps, 08:00–24:00 MT.

1. **`jaws-foundation` 0.3.0:** the reworked `identity-center-access` and the `tfstate-bucket` person check, with tests.
2. **A jaws release** with:
   - the `aws.access` schema;
   - the `identity/` stack in the image;
   - `jaws identity`;
   - the foundation wired for the person check;
   - the foundation pin moved to 0.3.0;
   - the guards and the docs.

   With no `aws.access` in the hub, its foundation plan is unchanged.
3. **Hub PR: upgrade to that release.** Every plan shows no changes.
4. **Hub PR: add `aws.access`,** the owner only, with `owner: true` and both roles in every registry account.
   - Its foundation plan changes only the production state bucket's policy, which gains the person check. The release applies it.
   - Afterwards, check by hand that the owner can still read the state with the admin profile.
5. **The owner runs `jaws identity plan`.** The expected first plan:
   - **imports** the owner's user, the `AdministratorAccess` set, its policy attachment, its three assignments, and the state bucket with its configuration;
   - **creates** the `ReadOnlyAccess` set, its managed attachment, its inline deny, and its three assignments;
   - **updates in place** only the state bucket's policy, and descriptions or tags Jaws now sets. The policy's statements are rewritten: the admin role by its exact ARN instead of its name, plus the person check;
   - **refuses nothing:** the owner's email matches;
   - **reports** any extra policies or unlisted assignments it finds, which the owner reviews before applying;
   - destroys nothing and replaces nothing.

   Then the owner runs `jaws identity apply`.
6. **The owner retires `owner-access`.**
   - Right after the apply, they `terraform state rm` every resource from `owner-access`'s state, so nothing can destroy them, and never apply it again.
   - A hub PR then deletes `owner/owner-access/` and `owner/owner-access.md`, and moves its guards to `identity`.
   - The old state object stays in the versioned bucket as history.
7. **Checks by hand:**
   - The owner's portal shows `AdministratorAccess` and `ReadOnlyAccess` under every registry account, with 1-hour and 8-hour sessions.
   - **A second test user**, under another of the owner's addresses:
     - a hub PR adds them with `read_only` in one account, followed by an apply;
     - they see only that account and role;
     - a hub PR removes them, and the next apply deletes their user.
   - **A non-owner admin** (the test user, briefly granted `administrator` in production) is denied on the production state bucket.
   - **The read-only role** can't write, is denied reads on the hardened state and records buckets, and can't read a SecureString or a secret value.

### Docs

`docs/identity.md` in jaws replaces the hub's `owner/owner-access.md` runbook. It covers:
- the one-time console setup;
- the `aws.access` keys and defaults;
- the grant, owner and duration rules;
- onboarding and offboarding a person;
- daily use of both profiles;
- the emergency path through each account's root user;
- the migration off `owner/owner-access/`.

The README's command table and the configuration section gain `jaws identity` and `aws.access`.

## Done when

The issue's list, with this design's changes:
- `aws.access` is in the schema with the defaults and refusals above.
- `identity-center-access` takes several users and permission sets with per-account assignments, in `jaws-foundation` 0.3.0, with `terraform test` coverage. Its role ARN output is per set, in the provider's account.
- The identity stack ships in the image, and the owner-value guard passes.
- `jaws identity plan|apply|profiles` exist and run only with management-account credentials. No workflow or CI role names them, and a test checks.
- Adoption refuses a user whose email differs, and reports extra policies and unlisted assignments without touching them. Tests cover all three.
- `tfstate-bucket`'s owners-only mode keeps the owner-only bucket denied to every principal except root and the owners' admin sessions.
- The migration's first plan is as in step 5: nothing replaced or destroyed.
- The checks in step 7 pass.
- The docs above exist.

## Left to the builder

- Variable, output and resource names in the module and the stack.
- How existing account assignments are found for adoption, within the constraint above.
- The working-directory, backend and summary mechanics of `jaws identity`, reusing `jaws.platform` and `jaws.stack` where they fit.
- Whether `tfstate-bucket`'s resources match the hand-made bucket's. A difference must show in the first plan as an in-place change and be named in the PR, never as a replacement.
- Exactly which actions the read-only inline deny lists, at least the two above.
- Where `jaws identity` runs (a checkout, the image, or both) and how the docs show it.
- How the plans split this into PRs across the three repositories.
