# Private Sites in Jaws Implementation Plan (05)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teach Jaws the `private-site` project type end to end: the registry entry with `sign_in` and the mirrors' `readers`, the foundation's sign-in pool, sites and grants, the project file's kind, `jaws private-site deploy`, the reusable workflow, and the docs.

**Architecture:** the hub's entry is the only source for what the foundation builds, as for a mirror. The foundation calls `jaws-private-site`'s `//modules/user-pool` once for the platform and its root module once per private site, and passes each site's `mirror_readers` on to the mirrors' `private-bucket`. A private site has no stack. Its one command finds its distribution by the site's domain, lists `prod/`, syncs the built site with `src/jaws/sync.py`'s engine, and invalidates the paths it changed. A new module, `src/jaws/private_site.py`, holds the model, the distribution lookup, the scan and the invalidation paths.

**Tech Stack:** Python 3.13 (Typer, Pydantic, boto3), Terraform 1.14.7 with `terraform test` and mock providers, GitHub Actions reusable workflows, pytest.

**Spec:** [docs/superpowers/specs/2026-12-01-private-sites-design.md](../specs/2026-12-01-private-sites-design.md), with its 2026-12-02 amendments: everything under "Decided", and "The order of work", step 4.

## Global Constraints

**Where things live**
- **Repo:** `/Users/jimmywallace/JWall-Engineering/Projects/JAWS/jaws`. Work in the worktree `../jaws-private-sites`, on branch `feat/private-sites`, cut from `origin/main` after this plan has merged.
- **Module pins this plan moves:** `Jaws-Platform/jaws-ci/aws` to 0.12.0 (plan 01), `Jaws-Platform/jaws-foundation/aws` to 0.6.0 (plan 02), and the new family `Jaws-Platform/jaws-private-site/aws` at 0.2.0 (plans 03 and 04; 0.1.0 shipped the empty scaffold). Each must be on the Terraform Registry before Task 5. Tasks 1 to 4 need none of them and can start first.
- **The interfaces this plan consumes,** final:
  - `private-bucket` (0.6.0): `cloudfront_readers = list(object({ distribution_arn = string, prefixes = list(string) }))`, `nullable = false`, refused beside `access`. It has no `regional_domain_name` output.
  - `ci-sync-role` accepts `private-site/deploy`, with `policy_inputs.private_site = { bucket_name, distribution_arn }`. Its statements: `ListSiteBucket` (under `prod/`), `WriteSiteObjects`, `FindSiteDistribution` (`cloudfront:ListDistributions` on `*`, added before 0.12.0 is cut) and `InvalidateSite` (the exact distribution ARN). `ci-plan-role` takes `private-site/read` and `ci-apply-role` takes `private-site/read` and `private-site/manage`, each with `policy_inputs.private_site = { managed_by }`.
  - `//modules/user-pool`: `name`, `domain_name`, `zone_id`, `users = map(object({ email }))`, `groups = map(list(string))`; outputs `user_pool_id`, `user_pool_arn`, `issuer`, `sign_in_domain`, `group_names`.
  - The root module, as plan 04's Task 4 gives it: inputs `name_root`, `project`, `domain_name`, `zone_id`, `admin_principal_arns`, `writer_principal_arns`, `user_pool = { id, issuer, sign_in_domain }`, `group`, `mirrors = map(object({ bucket_regional_domain_name, folders }))`; outputs `bucket_name`, `distribution_id`, `distribution_arn`, `url`, `client_id`, `function_qualified_arn` and `mirror_readers`, which is per mirror exactly one `cloudfront_readers` entry. From its review, it also refuses a `<name_root>-<project>/files/<key>` over 64 characters and a `domain_name` equal to the sign-in domain. The registry refuses both first (Task 1), so a hub's configuration check names them before any plan. `site-bucket`'s new `policy` output and `distribution`'s new `mirror_path_patterns` output aren't consumed here.

**Names and values, from the spec**
- Type and kind: `private-site`. Bucket `<name_root>-<project>`, with `prod/` its only prefix. Role `<name_root>-<project>-ci-sync`, trusted for the project repository's `ref:refs/heads/main`, with `private-site/deploy` and the hub image's pull. Edge function and its role `<name_root>-<project>-sign-in`. Pool `<name_root>-sign-in`, sign-in domain `sign-in.<zone>`, and each site's group is its project key.
- Hub entry: `type: private-site`, `domain`, `sign_in: { users: [<key of aws.access.users>, ...] }`. A mirror's entry: `mirror: { readers: { <private-site key>: [<folder>, ...] } }`.
- A folder: segments of `[A-Za-z0-9._-]`, each followed by `/`, none `.` or `..`, not the root, none overlapping another of the same reader. At most 24 per private site, across all its mirrors. Served at `/files/<mirror>/<folder>`.
- Project file: `private_site: {}`, with no `domain`, `site`, `dev`, `preview`, `components` or `mirror`.
- Deploy: finds its distribution as the one whose `Aliases` holds the site's `domain`, and stops before uploading unless exactly one does; lists `prod/` only; uploads first, HTML last, deletes last; refuses a symbolic link and anything under `files/`; invalidates the changed paths, or `/*` past 100; runs at the head of `main` only, in the concurrency group `private-site-deploy`, never cancelled.

**Decided while planning**
- **How `private-site deploy` finds its distribution** (the controller's ruling, 2026-12-02). No role the project can assume reads the foundation's outputs, so `private-site/deploy` gains `FindSiteDistribution`: `cloudfront:ListDistributions`, which takes no resource. The deploy pages through every distribution and takes the one whose `Aliases` holds the site's `domain`. With none or more than one it stops, naming the domain, before it uploads anything. `InvalidateSite` stays pinned to the exact ARN, so a wrong match could never invalidate another site. The hub's entry holds no distribution ID, and the owner records nothing.
- **When the platform's roles get the private-site policies.** Whenever the infra apply role has room for them, with or without a private site, so a hub's upgrade release grants them first. The plan of the pull request that adds the first private site then already reads CloudFront's cache policies, and its apply already holds `private-site/manage`. IAM attaches at most ten managed policies to a role. The infra apply role holds five, one `ecr/push` per image repository, and with a hub one `ecr/pull` per repository. With the old CLI image (`ecr.repository`) beside a hub that is nine, so it takes no grant, and a private site on that platform fails the plan with a message naming `ecr.repository`. It never fails mid-apply with `LimitExceeded`. The Lambda@Edge service-linked roles follow the same rule.
- **The counts.** With a hub and no `ecr.repository`, as the owner's hub is, the infra apply role holds nine of IAM's default ten managed policies: `tfstate/write`, `foundation/read`, `foundation/manage`, `databricks/read`, `ecr-public/pull`, `ecr/push`, `ecr/pull`, `private-site/read` and `private-site/manage`. The infra plan role holds five: `tfstate/read`, `foundation/read`, `databricks/read`, `ecr/pull` and `private-site/read`. Without a hub, beside the old CLI image, the apply role holds eight. A private site's sync role holds `private-site/deploy`, plus `ecr/pull` with a hub.
- **The first private site goes in a release after the upgrade's,** never in the same one: one apply can't both attach a policy and rely on it. `docs/private-sites.md` says so, and plan 06 follows it.
- **The bucket's admins** are the primary account's `admin_role_arn`, which the registry already holds as a full role ARN with its `aws-reserved/sso.amazonaws.com/` path, and the infra apply role. A public site's bucket also lists `arn:aws:iam::<account>:root`, but `site-bucket` refuses that form. The root user can still delete a bucket policy that locks everyone else out.
- **A plan and its apply share one working copy.** `archive_file` writes the function's zip under the working copy's `.terraform/` at plan time. `jaws platform apply foundation` plans to `<workdir>/tfplan` and applies that file in the same working copy, in one process (`src/jaws/platform.py`, `apply`). `platform-release.yml`'s `apply` job is its only caller, and `platform-ci.yml` only plans. Task 6 pins both with tests, so a later change can't split them.
- **A mirror's regional domain name** is built from its bucket's name, `<bucket>.s3.us-east-1.amazonaws.com`, since `private-bucket` has no such output.

**Risks at the hub's first release (plan 06)**
- **Tagging on create.** jaws-ci's `CreateTaggedUserPools` grants `cognito-idp:CreateUserPool` alone, and relies on IAM putting the request's tags in `aws:ResourceTag` for `ManageTaggedUserPools`' `cognito-idp:TagResource`. If Cognito authorizes the tags otherwise, the apply fails at `module.sign_in_pool[0]`'s `aws_cognito_user_pool.this` with `AccessDeniedException` naming `cognito-idp:TagResource`. Read it in the apply's log, in the job's `.jaws/` artifact. The pool is the first private-site resource, so nothing else is half-built. The fix is a jaws-ci patch adding `cognito-idp:TagResource` to `CreateTaggedUserPools` under the same request-tag condition, then a pin bump. `cloudfront:TagResource` on `CreateDistribution` and `acm:AddTagsToCertificate` on `RequestCertificate` would fail the same way, and take the same fix.
- **The zone's apex needs an A record** before the pool's custom domain can be created (spec, Constraints). Without one, the apply fails at `aws_cognito_user_pool_domain.this`. A public site at the apex gives it one.

**Conventions (AGENTS.md)**
- Never push to `main`. One pull request, rebase merged, so each commit below lands as written. Commits are one line of at most 100 characters, scoped `cli`, `foundation`, `workflows` or `repo`, ending with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No owner values in product files: fixtures and docs use `example-owner`, `internal`, `handbook`, `owner-one` and `example.com` (`tests/test_no_owner_values.py`).
- Never `terraform apply`, and never run `jaws private-site deploy` against AWS. Tests use fakes and mock providers.
- After changing `tests/fixtures/platform/`, regenerate with `uv run python -m tests.test_foundation_fixtures`.
- Before the pull request, the whole list under "Before opening a PR" in AGENTS.md.

## Review Focus

1. **A folder that the edge, the routes and the bucket policy would read differently.** A reader folder with a character outside `[A-Za-z0-9._-]`, a `.` or `..` segment, no trailing `/`, the root, an overlap with another of the same reader, or a site's 25th folder across its mirrors is refused by the registry, naming the folder, before any hub plan. (Task 1)
2. **A domain whose record another project owns.** A private site's domain outside the zone, equal to another project's or to `monitoring.domain`, equal to `sign-in.<zone>`, or under a public site's `*.preview.<domain>`, which that site's CI roles may rewrite, is refused. With a private site on the platform, no project and no monitoring node may take `sign-in.<zone>`. (Task 1)
3. **A name a module would refuse deep in the hub's plan.** `<name_root>-<project>-sign-in` over 64 characters, or a mirror's origin access control `<name_root>-<project>/files/<mirror>` over 64, is refused by the registry, naming the limit. (Task 1)
4. **An artifact that reaches past the site.** A file under `files/`, a symbolic link to a file or a folder, and an artifact without `index.html` stop the deploy before any upload, naming the paths. A key with a space or a `*` is invalidated by its percent-encoded path, never as a wildcard. (Task 3)
5. **A partial or stale deploy.** A failed upload stops before any delete or invalidation. A delete that S3 reports errors for exits non-zero, naming the keys. A run behind `main`'s head stops as a success before it assumes its role. A domain that no distribution carries as an alias, or that two do, stops the deploy before any upload. A deploy that changes nothing invalidates nothing. (Tasks 3 and 4)
6. **A platform whose apply role can't take two more policies.** With the old CLI image beside a hub, the private-site policies aren't attached, and a private site fails the plan with a message naming `ecr.repository`, rather than the apply failing mid-way. (Task 5)

---

### Task 1: The registry: the type, `sign_in` and `mirror.readers`

**Files:**
- Modify: `src/jaws/settings.py` (`MIRROR_FOLDER`, `MAX_MIRROR_FOLDERS`, `SignInSettings`, `MirrorSettings.readers`, `OnboardedProject`, `PROJECT_TYPES`, `Settings.sign_in_domain`, a `Settings` validator for private sites, `_mirror_buckets_are_free`)
- Modify: `src/jaws/cli.py` (`PROJECT_TYPES`), `src/jaws/subjects.py` (`TRUSTED_PROJECT_TYPES`), `src/jaws/project.py` (a dataset's reader may not be a private site)
- Modify: `tests/fixtures/platform/projects.yaml`; `tests/test_foundation_fixtures.py` (`_no_access` and a new `_without_private_sites`); then regenerate `foundation/tests/fixtures/`
- Test: `tests/test_settings.py`, `tests/test_config_projects.py`, `tests/test_subjects.py`, and the test file that holds `which is not a bot, research or databricks project`

**Interfaces:**
- Produces:
  - `settings.MIRROR_FOLDER = re.compile(r"^([A-Za-z0-9._-]+/)+$")` and `settings.MAX_MIRROR_FOLDERS = 24`.
  - `settings.SignInSettings(users: tuple[str, ...])`: at least one user, none repeated.
  - `MirrorSettings.readers: dict[str, tuple[str, ...]] = {}`. `_readers_are_reserved` goes.
  - `OnboardedProject.type` gains `"private-site"`, with `sign_in: SignInSettings | None = None`.
  - `Settings.sign_in_domain -> str`, `f"sign-in.{self.dns.zone}"`.
  - `settings.PROJECT_TYPES`, `cli.PROJECT_TYPES` and `subjects.TRUSTED_PROJECT_TYPES` hold `"private-site"`.
  - `tests.test_foundation_fixtures._without_private_sites(config) -> config`: drops every `private-site` project and every mirror's `readers`, and a `mirror` entry left empty.
- The fixture gains, under `example-owner`: `internal` (`type: private-site`, `repository: internal`, `repository_id: '20000015'`, `domain: internal.example.com`, `sign_in: { users: [owner-one] }`). `handbook` gains `mirror: { readers: { internal: [documents/policies/, documents/onboarding/] } }`. `_no_access` applies `_without_private_sites`, since a private site needs `aws.access`.
- **The entry's rules,** in `_fields_fit_the_type`:
  - A private site needs `domain` and `sign_in`.
  - Only a site or a private site has a `domain`, and only a private site has `sign_in`.
  - A private site has no `instance_types`, `task_profiles`, `datasets`, `max_run_cost_usd`, `databricks` or `mirror`.
  - Each folder of `readers` matches `MIRROR_FOLDER`, has no `.` or `..` segment, and doesn't overlap or repeat another of the same reader. A reader has at least one folder.
- **The platform's rules,** in one new `Settings` validator, each naming the project and the value:
  - A private site needs `aws.access`, and each of its users is a key of `aws.access.users`.
  - Its domain is the zone or under it, and isn't `sign_in_domain`, another project's domain, `monitoring.domain`, or under `preview.<domain>` of any site.
  - With any private site, no project's domain and no `monitoring.domain` is `sign_in_domain`.
  - Each key of a mirror's `readers` is a `private-site` project.
  - A private site reads at most `MAX_MIRROR_FOLDERS` folders across all mirrors.
  - `<name_root>-<key>-sign-in` and, for each mirror that reads to it, `<name_root>-<key>/files/<mirror>` are at most 64 characters.
- `_mirror_buckets_are_free` also refuses a private site named `<mirror>-mirror`, whose bucket would be the mirror's.

- [ ] **Step 1: Write the failing tests.** In `tests/test_settings.py`, against the fixture:
  - `test_a_private_site_entry_loads`: `internal`'s type, domain and users, and `settings.sign_in_domain == "sign-in.example.com"`.
  - `test_a_private_site_needs_its_domain_and_sign_in`, and `test_only_a_private_site_has_sign_in` (on `main-site` and `handbook`).
  - `test_a_private_site_runs_no_tasks`, parametrized over `instance_types`, `datasets`, `databricks` and `mirror`.
  - `test_sign_in_users_are_access_users`: an unknown user (message holds `aws.access.users`), no `aws.access` section, an empty list and a repeated user are each refused.
  - `test_a_private_site_s_domain_is_its_own`, parametrized: `internal.example.org`, `guitar.example.com`, `sign-in.example.com`, the monitoring domain, and `docs.preview.guitar.example.com` are each refused.
  - `test_no_project_takes_the_sign_in_domain_beside_a_private_site`: `main-site` at `sign-in.example.com` is refused, and loads once `internal` is gone.
  - `test_mirror_readers_load`.
  - `test_a_reader_folder_is_a_plain_key_prefix`, parametrized over `""`, `/`, `documents`, `/documents/`, `documents//x/`, `./documents/`, `documents/../x/`, `docs/*/`, `docs?/`, `doc s/`, `dokumente/ü/`, `["documents/", "documents/tax/"]` and a repeated folder: each is refused, naming the folder.
  - `test_a_reader_is_a_private_site`: `main-site` and an unknown key are refused as readers.
  - `test_a_private_site_reads_at_most_24_folders`: 24 across `handbook` and `field-notes` load, and 25 are refused, naming 24.
  - `test_a_private_site_s_names_fit`: a key that makes `jaws-<key>-sign-in` 65 characters, and a mirror key that makes the origin access control 65, are each refused, naming 64.
  - `test_a_private_site_may_not_take_a_mirror_s_bucket`: a private site `handbook-mirror`.
  - The old `mirror.readers` refusal test becomes `test_mirror_readers_load`'s counterpart: delete it.

  Elsewhere:
  - `tests/test_config_projects.py`: `config projects private-site` lists `internal`, and `config projects site bot research databricks mirror` doesn't.
  - `tests/test_subjects.py`: the platform's trusted repositories include `example-owner/internal`, trusted as `internal`.
  - A dataset whose reader names `internal` is refused, as one naming a site is.
- [ ] **Step 2: Run them to see them fail.** `uv run pytest -q tests/test_settings.py tests/test_config_projects.py tests/test_subjects.py`
- [ ] **Step 3: Implement,** change the fixture, then regenerate the foundation fixtures.
- [ ] **Step 4: Run** `uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest -q`. Fix any test that enumerated the fixture's projects or mirrors. The foundation's own tests still pass: it ignores `private-site` entries and `readers` until Task 5.
- [ ] **Step 5: Commit** `feat(cli): add the private-site project type and mirror readers to the registry`.

### Task 2: The project file's kind

**Files:**
- Modify: `src/jaws/site.py` (`PrivateSiteSection`, `SiteConfig.private_site`, `_one_kind`, `kind`, `private_site_refusal`, `Site.from_config`)
- Create: `src/jaws/private_site.py` (`PrivateSite`)
- Modify: `src/jaws/project.py` (the refusal), `src/jaws/cli.py` (`Run.private_site`, `validate`)
- Create: `tests/fixtures/private-sites/internal.yaml`
- Test: `tests/test_site.py`, `tests/test_private_site.py`, `tests/test_cli_private_site.py`

**Interfaces:**
- Consumes: Task 1's entry.
- Produces:
  - `site.PrivateSiteSection`: empty, and refusing any key.
  - `SiteConfig.kind` may be `"private-site"`.
  - `site.private_site_refusal(project: str) -> str`: `"<project> is a private site: the foundation builds it, so this command does not apply. Use `jaws private-site deploy`"`.
  - `private_site.PrivateSite.from_config(config: SiteConfig, settings: Settings) -> PrivateSite`, frozen, with `project`, `bucket` (`<name_root>-<project>`), `domain`, `url` (`https://<domain>`), `region`, `sync_role` (`<name_root>-<project>-ci-sync`) and `sync_settings` (the platform's `SyncSection`, `settings.sync`).
  - `from_config` raises `ConfigError`, joining every problem, when the file isn't a private site's, the project isn't onboarded, its entry isn't `type: private-site`, the entry's repository differs from the file's, or the file states a platform tag. It follows `Mirror.from_config`.
  - `Run.private_site` in `cli.py`, as `Run.mirror`.
- The fixture file is `tests/fixtures/mirrors/handbook.yaml`'s shape, for `internal`, with `private_site: {}`.

- [ ] **Step 1: Write the failing tests:**
  - The kind: `private-site` for the fixture file. Refused with `domain`, `site`, `dev`, `preview`, `components` or `mirror` beside it, and with `private_site: { domain: x }`.
  - `from_config`'s five refusals, and the derived values `jaws-internal`, `jaws-internal-ci-sync` and `https://internal.example.com`.
  - `validate` on the fixture file exits 0 and logs the bucket and the domain.
  - Each of `plan`, `apply`, `destroy --yes`, `outputs`, `release` and `publish` on it exits 2, with a message containing `private-site deploy`. `mirror sync` on it exits 2, naming `not a mirror`.
- [ ] **Step 2: Run them to see them fail.** `uv run pytest -q tests/test_site.py tests/test_private_site.py tests/test_cli_private_site.py`
- [ ] **Step 3: Implement.** The refusal lives where the mirror's does: `Project.from_config` and `Site.from_config` raise it, and `validate` takes `run.private_site` when `run.kind == "private-site"`, before it asks for `run.project`.
- [ ] **Step 4: Run** the four checks of Task 1, step 4.
- [ ] **Step 5: Commit** `feat(cli): read a private site's project file`.

### Task 3: `jaws private-site deploy`

**Files:**
- Modify: `src/jaws/private_site.py` (`find_distribution`, `scan`, `MAX_INVALIDATION_PATHS`, `invalidation_paths`), `src/jaws/sync.py` (`execute_sync`), `src/jaws/aws.py` (`invalidate_distribution`), `src/jaws/cli.py` (`private_site_app`, `private-site deploy`)
- Test: `tests/test_private_site.py`, `tests/test_sync.py`, `tests/test_aws.py`, `tests/test_cli_private_site.py`

**Interfaces:**
- Consumes: Task 2's `PrivateSite`; `sync.scan_local`, `sync.list_remote`, `sync.plan_sync`, `sync.execute_sync`; `aws.check_role`; `report.sync_summary`.
- Produces:
  - `private_site.find_distribution(cloudfront: CloudFrontClient, domain: str) -> str`: pages `get_paginator("list_distributions")`, reading `DistributionList.Items` and each one's `Aliases.Items`, either of which may be absent. It returns the `Id` of the one distribution whose aliases hold `domain`. It raises `PreflightError` for none (`no CloudFront distribution serves <domain>`, and that the hub's release builds it), for more than one (naming their IDs), and for a listing that fails (naming `cloudfront:ListDistributions`).
  - `private_site.scan(dist: Path, sync_settings: SyncSection) -> list[sync.LocalFile]`. It walks `dist` without following links, and raises `PreflightError` naming every symbolic link (file or folder) and every file under `files/`, sorted. Then it returns `sync.scan_local(dist, cache_control=sync_settings.cache_control, immutable_cache_control=sync_settings.immutable_cache_control, immutable_paths=(), html_cache_control=sync_settings.html_cache_control)`, which refuses a missing folder and a missing `index.html`.
  - `private_site.MAX_INVALIDATION_PATHS = 100`.
  - `private_site.invalidation_paths(plan: sync.SyncPlan) -> list[str]`: for every uploaded and deleted key, `"/" + urllib.parse.quote(key.removeprefix("prod/"), safe="/")`, sorted and distinct. It returns `[]` when nothing changed, and `["/*"]` past `MAX_INVALIDATION_PATHS`. A page's own key is enough: the edge function rewrites `/docs/` to `/docs/index.html` before the cache, so that is the cache key.
  - `aws.invalidate_distribution(cloudfront, distribution_id: str, reference: str, paths: Sequence[str] = ("/*",)) -> str`. Today's callers don't change.
  - `sync.execute_sync` raises `RunError` naming the keys that a `delete_objects` response lists in `Errors`, as `mirror.execute` does.
  - `jaws private-site deploy DIST` (role `ci-sync`), in this order:
    1. **Preflight:** `run.private_site`, then `aws.check_role` for `sync_role`, then `find_distribution` for the site's `domain`.
    2. **Scan.**
    3. **List** `prod/` only, as a `PreflightError` naming `s3://<bucket>/prod/` if it fails.
    4. **Sync:** `sync.plan_sync("prod/", ...)`, then `sync.execute_sync`.
    5. **Invalidate** `invalidation_paths`, when there are any, with the reference `jaws-<head sha or local>-<epoch seconds>`. CloudFront refuses a reused reference with other paths.
    6. **The summary:** `report.sync_summary("Deployed", url, result, invalidation)`, with `None` when nothing was invalidated.

- [ ] **Step 1: Write the failing tests:**
  - The scan: a symbolic link to a file, one to a folder, `files/a.pdf` with `files/x/y.html` (both named), no `index.html`, and no folder are each refused. A page gets `html_cache_control`, and a stylesheet gets `cache_control`.
  - The paths: `prod/index.html` gives `/index.html`; a deleted `prod/old.css` is included; `prod/a b.html` gives `/a%20b.html`; `prod/x*.js` gives `/x%2A.js`; no change gives `[]`; 101 changes give `["/*"]`.
  - The lookup, with a fake paginator: no distribution at all, none with the alias, and two with it each raise; one match on the second page returns its ID; a distribution without `Aliases.Items` is skipped.
  - `test_sync.py`: a delete whose response lists `Errors` raises, naming the keys.
  - `test_aws.py`: given paths, the batch's `Quantity` and `Items` are those paths. The default is still `["/*"]`.
  - `test_cli_private_site.py`, with a fake session as `tests/test_cli_mirror.py` builds:
    - A deploy finds `E1234567890ABC` by the alias `internal.example.com`, lists with `Prefix="prod/"` only, uploads the changed files under `prod/`, deletes the removed ones, invalidates exactly the changed paths on `E1234567890ABC`, and writes the summary.
    - A deploy with nothing to change makes no `create_invalidation` call.
    - As another role, it exits 3 naming `jaws-internal-ci-sync`, and lists nothing.
    - An artifact holding `files/` exits 3 and uploads nothing.
    - With zero, one and two distributions carrying the alias: zero and two exit 3 naming `internal.example.com`, and list and upload nothing; one deploys.
    - A failed upload exits 1, with no delete and no invalidation.
    - On a mirror's file, it exits 2.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the four checks of Task 1, step 4.
- [ ] **Step 5: Commit** `feat(cli): add private-site deploy`.

### Task 4: The workflow

**Files:**
- Create: `.github/workflows/private-site-deploy.yml`
- Modify: `src/jaws/platform.py` (`IDENTITY_WORKFLOWS`, `CHECK_PREFIX_WORKFLOWS`)
- Test: `tests/test_private_site_workflows.py`

**Interfaces:**
- Consumes: Task 3's command.
- Produces: a `workflow_call` workflow with the inputs `platform-image`, `account-id`, `name-root` and `artifact` (required), `check-prefix` (default `jaws`) and `debug`. Its job, `deploy`, is named `<check-prefix> private-site deploy`. The hub's project-facing caller of the same name is plan 06's.
- Built like `mirror-sync.yml`, step for step:
  1. Check the caller out, with the job's token.
  2. Check Jaws out at `job.workflow_sha`, and check it.
  3. Refuse any event but a push to the default branch.
  4. Check that this commit is the default branch's head. This is `mirror-sync.yml`'s step, verbatim.
  5. Build the role with `platform-role`'s `sync`.
  6. Assume the role, with no `continue-on-error`.
  7. Resolve the platform image.
  8. Download `inputs.artifact` into `.jaws-dist`.
  9. Run `private-site deploy .jaws-dist`, with `head-sha: ${{ github.sha }}`.
  10. Upload `.jaws/`, `if: always()`.
- Every step after the head check runs only when it isn't stale. The workflow has `permissions: {}`, and the job `contents: read` and `id-token: write`. The job's concurrency is `{ group: private-site-deploy, cancel-in-progress: false }`, and the workflow sets none at its top.

- [ ] **Step 1: Write the failing tests:**
  - The workflow parses, with its permissions, inputs and job name.
  - The event refusal comes before "Assume the role".
  - The head check's `run` equals `mirror-sync.yml`'s.
  - The steps come in the order above, gated on the head check.
  - "Assume the role" has no `continue-on-error`.
  - The concurrency is as given.
  - `platform-role` with `sync` and the project `internal` gives `arn:aws:iam::123456789012:role/jaws-internal-ci-sync`, as `tests/test_mirror_workflows.py` runs it.
  - The command is `private-site deploy .jaws-dist`.
  - `IDENTITY_WORKFLOWS` and `CHECK_PREFIX_WORKFLOWS` hold the workflow, and a hub's caller without `check-prefix` fails `check_hub`.
  - What the hub never does: `platform-ci.yml`'s project matrix is still `config projects site bot research databricks)` and names no `private-site`; `platform-bot-apply.yml` and `platform-databricks-apply.yml` look projects up among types without it; `access.REGISTERED_TYPES` lacks it; and `access.project_repositories` leaves `internal` out.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q` and `npm test`.
- [ ] **Step 5: Commit** `feat(workflows): add the private-site deploy workflow`.

### Task 5: The foundation: the platform's grants and the sign-in pool

**Files:**
- Create: `foundation/sign-in.tf`
- Modify: `foundation/ci-roles.tf` (the grants), `foundation/config.tf` (a precondition on `data.aws_caller_identity.current`), `foundation/outputs.tf` (`sign_in`)
- Modify: every `Jaws-Platform/jaws-ci/aws` and `Jaws-Platform/jaws-foundation/aws` pin (`grep -rln 'Jaws-Platform/jaws-\(ci\|foundation\)/aws' --include='*.tf' .`), and `src/jaws/product.yaml`, which also gains `Jaws-Platform/jaws-private-site/aws: 0.2.0`
- Modify: AGENTS.md's and CONTRIBUTING.md's lists of families (nine now), and README.md's families table
- Modify: `tests/test_ci_roles.py` (`KNOWN_POLICIES` gains `private-site/deploy`, `private-site/read` and `private-site/manage`), `tests/test_foundation_fixtures.py`, `foundation/tests/foundation.tftest.hcl`

**Interfaces:**
- Consumes: Task 1's entries; the pins and module interfaces in Global Constraints.
- Produces:
  - `local.private_sites`: per `private-site` key, `{ repository, repository_id, owner_id, trust_name_subject, domain, users }`, from `local.registry`.
  - `local.sign_in_users`: each user named by any private site, `name => { email }` from `aws.access.users`. `local.sign_in_groups`: `key => users`.
  - `module.sign_in_pool`: `//modules/user-pool`, with `count` 1 when any private site exists, `name = "<name_root>-sign-in"`, `domain_name = "sign-in.<zone>"` and `zone_id = module.zone.zone_id`.
  - `local.infra_apply_policy_count`: `5 + length(local.image_repository_arns) * (local.hub == null ? 1 : 2)`. `local.private_site_grants`: `local.infra_apply_policy_count + 2 <= 10`.
  - With `private_site_grants`:
    - the infra plan role adds `private-site/read`;
    - the infra apply role adds `private-site/read` and `private-site/manage`, with `policy_inputs.private_site = { managed_by = local.account.context.managed_by }`;
    - `local.infra_ci.foundation.service_linked_role_services` adds `replicator.lambda.amazonaws.com` and `logger.cloudfront.amazonaws.com` after the Spot entry.
  - The precondition: `length(local.private_sites) == 0 || local.private_site_grants`. Its message says that a private site needs `private-site/read` and `private-site/manage` on the infra apply role, and that beside a hub the old CLI image's repository (`ecr.repository`) leaves that role nine of IAM's ten managed policies, so `ecr.repository` has to go first.
  - The output `sign_in`: `{ user_pool_id, issuer, sign_in_domain }`, or null.
- The fixtures:
  - `_hub` and `_hub_not_trusted` apply `_without_private_sites`. Their docstrings say why: no room beside the old CLI image.
  - `_no_cli_image` builds its hub directly, so it keeps `internal`.
  - A new fixture, `hub-and-cli-image-with-a-private-site.yaml`, has the hub and the old CLI image and keeps `internal`.

- [ ] **Step 1: Bump the pins,** then run `uv run pytest -q tests/test_versions.py` and each root's `terraform init -backend=false -upgrade && terraform validate`.
- [ ] **Step 2: Write the failing foundation tests:**
  - `the_platform_s_roles_may_build_private_sites` (the neutral fixture):
    - the plan role's keys hold `private-site/read`, and the apply role's hold both policies;
    - `local.infra_ci.foundation.service_linked_role_services` holds both Lambda@Edge services;
    - `length(module.infra_ci_apply.policy_arns) == local.infra_apply_policy_count + 2`, and that is at most 10.
  - `the_sign_in_pool`: one pool, `module.sign_in_pool[0].sign_in_domain == "sign-in.example.com"`, `local.sign_in_users == { "owner-one" = { email = "owner@example.com" } }` and `local.sign_in_groups == { internal = ["owner-one"] }`.
  - `no_private_site_no_pool_and_no_room` (`hub.yaml`): no pool, neither role holds a `private-site/*` policy, and neither Lambda@Edge service is listed. The run's existing quota assertion still holds.
  - `a_hub_without_the_cli_image_has_room` (`no-cli-image.yaml`, the owner's shape): the grants are there, the apply role holds exactly 9 policies and the plan role 5.
  - `refuses_a_private_site_without_room` (the new fixture): the precondition fails, as `refuses_a_platform_with_no_image` expects its own.
  - Update the neutral runs that list the infra roles' policies exactly.
- [ ] **Step 3: Run them to see them fail.** `(cd foundation && terraform init -backend=false >/dev/null && terraform test)`
- [ ] **Step 4: Write `foundation/sign-in.tf` and the grants.** The file's header comment says what it builds once for the platform, and why the pool outlives the last private site: deletion protection, and `prevent_destroy`, so removing the last site fails the plan until the owner removes `module.sign_in_pool[0]` from state. The grants' comment in `ci-roles.tf` gives the room rule and the reason for granting before any private site exists, as the comment on `databricks/read` does.
- [ ] **Step 5: Run** the foundation's tests, `uv run python -m tests.test_foundation_fixtures`, `uv run pytest -q tests/test_foundation_fixtures.py tests/test_ci_roles.py`, `terraform fmt -recursive`, and the tflint line from AGENTS.md.
- [ ] **Step 6: Commit** `feat(foundation): build the sign-in pool and the platform roles' private-site grants`.

### Task 6: The foundation: each private site and its mirrors' readers

**Files:**
- Create: `foundation/private-sites.tf`
- Modify: `foundation/mirrors.tf` (`readers`, `local.mirror_cloudfront_readers`, `cloudfront_readers`), `foundation/outputs.tf` (`private_sites`), `foundation/.terraform.lock.hcl` (`hashicorp/archive`, by `terraform init -upgrade`)
- Modify: `foundation/tests/foundation.tftest.hcl` (`mock_provider "archive" {}`, overrides, runs)
- Modify: `tests/fixtures/bin/terraform` (`FAKE_TF_CWD_LOG`: when set, it appends `$PWD` per call), `tests/test_platform_cli.py`, `tests/test_platform_release.py`

**Interfaces:**
- Consumes: Task 5's `local.private_sites` and `module.sign_in_pool[0]`; the root module, `private-bucket`'s `cloudfront_readers` and `ci-sync-role`, as Global Constraints gives them.
- Produces:
  - `local.private_site_admin_principal_arns = [local.account.aws.admin_role_arn, module.infra_ci_apply.role_arn]`.
  - `local.mirrors[<key>].readers`: `try(project.mirror.readers, {})`.
  - `local.private_site_mirrors`: `site => { mirror => { bucket_regional_domain_name = "<name_root>-<mirror>-mirror.s3.us-east-1.amazonaws.com", folders } }`, for each mirror whose `readers` names the site.
  - `module.private_site[<key>]`: the root module, with:
    - `name_root`, `project = <key>`, `domain_name`, `zone_id = module.zone.zone_id`;
    - `admin_principal_arns` from the local above;
    - `writer_principal_arns = [module.private_site_ci_sync[<key>].role_arn]`;
    - `user_pool = { id, issuer, sign_in_domain }` from `module.sign_in_pool[0]`;
    - `group = <key>` and `mirrors = local.private_site_mirrors[<key>]`.

    The role doesn't depend on its policies' inputs, so the bucket policy can name it while its `private-site/deploy` names the distribution, with no cycle. `terraform validate` proves it.
  - `module.private_site_ci_sync[<key>]`: `ci-sync-role`, the project's repository, `policies = concat(["private-site/deploy"], local.hub_image_pull)`, and `policy_inputs = { private_site = { bucket_name = "<name_root>-<key>", distribution_arn = module.private_site[<key>].distribution_arn }, ecr = local.hub_image_ecr }`.
  - `local.mirror_cloudfront_readers`: per mirror, `[for site in sort(keys(readers)) : module.private_site[site].mirror_readers[<mirror>]]`, which is `[]` without readers. `module.mirror_bucket` passes it as `cloudfront_readers`.
  - The output `private_sites`: per key, `{ repository, url, bucket_name, distribution_id, distribution_arn, client_id, sync_role_arn }`.
- A file header in `private-sites.tf` says what each private site gets, why the repository's only role is the sync role, and why the admins aren't `bucket_admin_principal_arns`.

- [ ] **Step 1: Write the failing foundation tests,** overriding `module.private_site["internal"]` with a `distribution_arn` of `arn:aws:cloudfront::222222222222:distribution/E1234567890ABC` and `mirror_readers` for `handbook`:
  - `a_private_site_gets_its_site_and_its_sync_role`: one site and one sync role, and the role's policy keys are `["private-site/deploy"]`.
  - `a_private_site_s_sync_role_trusts_only_its_main`: as `a_mirror_s_plan_role_trusts_its_own_pull_requests` asserts it, for `ref:refs/heads/main` under `StringEquals`, with no hub repository beside it.
  - `a_private_site_s_bucket_admins_are_full_role_arns`: the local holds the fixture's `admin_role_arn` and no `:root`.
  - `a_private_site_reads_the_folders_its_mirrors_grant`: `local.private_site_mirrors["internal"]` is `handbook`'s regional name and two folders.
  - `a_mirror_s_readers_reach_its_bucket_policy`: `local.mirror_cloudfront_readers["handbook"]` is the overridden entry, and `["field-notes"]` is `[]`.
  - The quota run adds `module.private_site_ci_sync`'s roles to its list.
- [ ] **Step 2: Write the failing Python tests:**
  - `test_apply_applies_only_what_its_plan_found` also asserts that the plan and the apply ran in one working directory, through `FAKE_TF_CWD_LOG`.
  - `test_the_release_plans_and_applies_the_foundation_in_one_step`: in `platform-release.yml`, exactly one step runs `platform apply foundation`, no job uploads or downloads a `tfplan`, and `platform-ci.yml` never runs `platform apply`.
- [ ] **Step 3: Run them to see them fail.**
- [ ] **Step 4: Write `foundation/private-sites.tf` and the readers in `mirrors.tf`,** then `terraform init -backend=false -upgrade` for the lock file.
- [ ] **Step 5: Run** the foundation's tests, `uv run pytest -q`, `terraform fmt -recursive`, and the tflint line.
- [ ] **Step 6: Commit** `feat(foundation): build each private site, its sync role and its mirrors' readers`.

### Task 7: The docs

**Files:**
- Create: `docs/private-sites.md`, `tests/test_private_site_docs.py`
- Modify: `README.md`, `docs/mirrors.md`, `docs/identity.md`, `docs/tagging.md`, `docs/platform-workflows.md`, `AGENTS.md`, `tests/test_mirror_docs.py`

- [ ] **Step 1: Write `docs/private-sites.md`.** It covers:
  - **The type,** beside a site, a mirror and a dataset, and the hub's entry and the project's file.
  - **Onboarding, in order:**
    1. the zone's apex has an A record;
    2. the hub's upgrade release, with the room rule for `ecr.repository`;
    3. a later pull request with the entry, its users and the mirror's readers, then its release;
    4. the project's deploy workflow, which finds the distribution by the site's domain.
  - **The sign-in, from the user's side:** the invitation, the first sign-in, and setting up TOTP. Passkeys follow `terraform-aws-jaws-private-site#9`.
  - **Who can do what,** with the spec's corrected "unprotected `main`" paragraph and issue #14, and the sync role's listing of every distribution's metadata.
  - **Granting a mirror folder:** the character set, the 24-folder limit, `/files/<mirror>/<folder>`, and listing a folder: recursive, every key under it in pages of up to 1,000, grouped by path on the site's side.
  - **No custom 404:** a missing page returns S3's error, so a site renders its own 404 client-side.
  - **Ending a session,** in `user-pool`'s README's order: disable the user, then a global sign-out, then remove them at a release. An ID token still verifies until it expires, at most an hour.
  - **Reading the edge function's logs:** `/aws/lambda/us-east-1.<function>`, in each region that served a request.
  - **The runtime:** `nodejs24.x`, supported until 2028-04-30.
  - **Giving a site up:** the function waits on CloudFront's replicas, the bucket leaves state by hand, and removing the last site means removing `module.sign_in_pool[0]` from state.
  - **The first release's risks** from Global Constraints.
- [ ] **Step 2: Add the type where the others are listed.**
  - README: the opening list, the commands table (`private-site deploy`), the workflows table, the kinds, the layout table (`sign-in.tf`, `private-sites.tf`, `src/jaws/private_site.py`, `docs/private-sites.md`), and the registry's types.
  - `docs/mirrors.md`: readers. Drop "`mirror.readers` is reserved" and "nothing reads the copy", and keep role readers under "Not built yet".
  - `docs/identity.md`: `aws.access.users` also feeds the private sites' sign-in, and offboarding a person a private site names starts with its `sign_in.users`.
  - `docs/tagging.md`: the foundation's private-site resources and their `Component` values (`site-bucket`, `distribution`, `user-pool`, `sign-in-function`).
  - `docs/platform-workflows.md`: a `private-site-deploy.yml` section, with its check name `<prefix> private-site deploy`.
  - AGENTS.md: the list of types, and `docs/private-sites.md` beside the other guides.
- [ ] **Step 3: Write the docs' tests:** the docs' project file is the fixture's; the docs' hub entries load as a private site and a mirror with readers; the docs' workflow calls the hub's `private-site-deploy.yml@live` with `contents: read` and `id-token: write`. Update `tests/test_mirror_docs.py` for readers.
- [ ] **Step 4: Run** `uv run pytest -q` and `npm test`.
- [ ] **Step 5: Commit** `docs(repo): document private sites`.

### Task 8: Review, the pull request and the release

- [ ] **Step 1: Run every check** under "Before opening a PR" in AGENTS.md.
- [ ] **Step 2: Review the whole branch** with a fresh reviewer, against the spec, its amendments, and this plan's Review Focus. Fix what it finds.
- [ ] **Step 3: Open the pull request:** title `feat(cli): add private sites`, body from the template with every section filled in. Its owner steps are plan 06's: the apex A record, the upgrade release before any entry, and the room rule. Rebase merge it once its checks pass.
- [ ] **Step 4: Merge the Release Please pull request** once it holds these commits, and record the release in the roadmap's Status column.
