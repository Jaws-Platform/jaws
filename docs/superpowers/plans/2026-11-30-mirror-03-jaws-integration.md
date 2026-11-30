# Mirror Projects in Jaws Implementation Plan (03)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teach Jaws the `mirror` project type end to end: the registry entry, the foundation's bucket and two roles, the project file's `mirror` section, `jaws mirror plan` and `jaws mirror sync`, the two reusable workflows, and the docs.

**Architecture:** the hub's entry is the only source for what the foundation builds, so no hub run reads a mirror project's repository. A mirror project has no stack: its two commands list the bucket, compare it with the checked-out files by MD5 against ETag, and (for `sync`) upload and delete. A new module, `src/jaws/mirror.py`, holds the model and the engine, beside `sync.py`, whose content types and remote listing it reuses.

**Tech Stack:** Python 3.13 (Typer, Pydantic, boto3), Terraform 1.14.7 with `terraform test`, GitHub Actions reusable workflows, pytest.

**Spec:** [docs/superpowers/specs/2026-11-29-mirror-projects-design.md](../specs/2026-11-29-mirror-projects-design.md), everything under "Decided".

## Global Constraints

**Where things live**
- **Repo:** `/Users/jimmywallace/Projects/Jaws-Platform/jaws`. Work in the worktree `../jaws-mirror`, on branch `feat/mirror-projects`, cut from `origin/main` after the design and plans (`docs/mirror-design`) have merged.
- **Module pins this plan moves:** `Jaws-Platform/jaws-ci/aws` to the release plan 01 cut, and `Jaws-Platform/jaws-foundation/aws` to the release plan 02 cut, in every block of each family and in `src/jaws/product.yaml` (`tests/test_versions.py` checks). Both must be published to the Terraform Registry first.

**Names and values, from the spec**
- Type and kind: `mirror`. Bucket: `<name_root>-<project>-mirror`. Roles: `<name_root>-<project>-ci-plan` (the project repository's `pull_request`) and `<name_root>-<project>-ci-sync` (its `ref:refs/heads/main`).
- Hub entry: `type: mirror`, with an optional `mirror: { expire_noncurrent_days: <int ≥ 1> }`. `mirror.readers` is refused, naming it as reserved. A mirror has no `domain`, `instance_types`, `task_profiles`, `datasets`, `max_run_cost_usd` or `databricks`, and only a mirror has `mirror`.
- Project file: `mirror: { paths: [<folder>/, ...] }`, with no `domain`, `site`, `dev`, `preview` or `components`. Each path is relative, ends in `/`, has no `..` or empty segment, is not the root, and overlaps no other.
- A key is the file's path in the repository. A file is unchanged when the object's ETag is its MD5. Uploads carry the content type and the metadata `jaws-commit`. A key outside every declared path is removed. Uploads run first, deletes last.
- A symbolic link and a Git LFS pointer are refused, naming the file.
- The plan comment's sticky header is `mirror-plan`. The sync's concurrency group is `mirror-sync`, never cancelled.
- A run that can't assume its role fails. A sync behind `main`'s head stops as a success with a notice.

**Conventions (AGENTS.md)**
- Never push to `main`. One pull request, rebase merged, so each commit below lands as written. Commits are one line of at most 100 characters, scoped `cli`, `foundation`, `workflows` or `repo`, ending with a blank line and `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- No owner values in product files: fixtures and docs use `example-owner`, `handbook` and `acme` (`tests/test_no_owner_values.py`).
- Never `terraform apply`, and never run `jaws mirror sync` against AWS. Tests use fakes.
- After changing `tests/fixtures/platform/`, regenerate with `uv run python -m tests.test_foundation_fixtures`.
- Before the pull request, the whole list under "Before opening a PR" in AGENTS.md.

## Review Focus

1. **A generic stack command on a mirror project.** `plan`, `apply`, `destroy`, `outputs`, `release` and the bot, task and Databricks commands refuse a mirror project with one clear message, before any AWS call, and never render the bot stack for it. (Task 3)
2. **An empty or missing folder.** A declared path that isn't a directory at the checked-out commit stops the run, naming it. It never plans the removal of everything under it. (Task 4)
3. **A partial failure.** A failed upload stops before any delete. A delete that S3 reports errors for exits non-zero and names the keys. (Task 4)
4. **A file that changes type but not bytes, and bytes but not size.** Unchanged is decided by MD5 alone, so a same-size edit uploads and a renamed file adds one key and removes another. (Task 4)
5. **A hub run that reads a mirror's repository.** The hub's plan matrix, its bot and Databricks applies and the data-access render each leave a mirror project out. (Task 7)
6. **A file name that breaks the comment.** A key with `|`, a backtick or a newline can't break the comment's table, and a plan of thousands of files stays under the comment's byte limit. (Task 5)

---

### Task 1: The registry type

**Files:**
- Modify: `src/jaws/settings.py` (`MirrorSettings`, `ProjectGuardrails.mirror`, `PROJECT_TYPES`, `OnboardedProject`)
- Modify: `src/jaws/cli.py` (`PROJECT_TYPES`, for `config projects mirror`)
- Modify: `tests/fixtures/platform/projects.yaml` (two mirror projects under `example-owner`: `handbook`, and `field-notes` with `mirror: { expire_noncurrent_days: 365 }`), then regenerate `foundation/tests/fixtures/`
- Test: `tests/test_settings.py`, `tests/test_config_projects.py`

**Interfaces:**
- Produces: `settings.MirrorSettings` with `expire_noncurrent_days: int | None = None`; `OnboardedProject.mirror: MirrorSettings | None`; `OnboardedProject.type == "mirror"`; `settings.PROJECT_TYPES` and `cli.PROJECT_TYPES` include `"mirror"`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_settings.py`: a mirror entry loads; `mirror.expire_noncurrent_days: 0` is refused; `mirror.readers` is refused with a message containing `reserved`; a mirror with `domain`, with `datasets`, with `instance_types` or with `databricks` is refused; a `site` or `research` entry with a `mirror` block is refused, naming `only a mirror`. In `tests/test_config_projects.py`: `config projects mirror` lists the two fixture mirrors, and `config projects site bot research databricks` lists neither.
- [ ] **Step 2: Run them to see them fail.** `uv run pytest -q tests/test_settings.py tests/test_config_projects.py`
- [ ] **Step 3: Implement,** then regenerate the foundation fixtures.
- [ ] **Step 4: Run** `uv run pytest -q` and fix any test that enumerated the fixture's projects.
- [ ] **Step 5: Commit** `feat(cli): add the mirror project type to the registry`.

### Task 2: The foundation's bucket and roles

**Files:**
- Create: `foundation/mirrors.tf`
- Modify: every `Jaws-Platform/jaws-ci/aws` and `Jaws-Platform/jaws-foundation/aws` pin, and `src/jaws/product.yaml`
- Modify: `foundation/outputs.tf` (the mirrors, beside the other projects), `foundation/tests/foundation.tftest.hcl`

**Interfaces:**
- Consumes: plan 01's `ci-sync-role`, `mirror/read` and `mirror/sync`; plan 02's nullable `noncurrent_version_expiration_days`.
- Produces, per mirror project `<key>`: `module.mirror_bucket[<key>]` (`private-bucket`, `name = "<name_root>-<key>-mirror"`, `component = "mirror"`, `noncurrent_version_expiration_days` from the entry or null, `access` unset), `module.mirror_ci_plan[<key>]` (`ci-plan-role`, the project's repository, `mirror/read` and the hub image's pull) and `module.mirror_ci_sync[<key>]` (`ci-sync-role`, the same repository, `mirror/sync` and the pull).

- [ ] **Step 1: Bump the two families' pins,** and run `uv run pytest -q tests/test_versions.py` and each root's `terraform init -backend=false && terraform validate`.
- [ ] **Step 2: Write the failing foundation tests:** `a_mirror_gets_its_bucket_and_two_roles` (the bucket's name, `Component = mirror`, versioning on, and only the multipart rule for `handbook`), `a_mirror_can_expire_old_versions` (`field-notes`: `expire-noncurrent-versions` at 365), `a_mirror_s_roles_trust_its_own_repository` (the plan role's subject is the project repository's `pull_request`, with no hub repository beside it; the sync role's is `ref:refs/heads/main` under `StringEquals`), `a_mirror_s_roles_hold_only_the_mirror_policies` (the policy names of each role), and `a_mirror_has_no_state_prefix_and_no_apply_role`.
- [ ] **Step 3: Run them to see them fail.** `(cd foundation && terraform init -backend=false >/dev/null && terraform test)`
- [ ] **Step 4: Write `foundation/mirrors.tf`,** in the shape of `foundation/projects.tf`, with a header comment that says why a mirror has no stack, no state prefix and no apply role.
- [ ] **Step 5: Run** the foundation's tests, `terraform fmt -recursive`, and the tflint line from AGENTS.md.
- [ ] **Step 6: Commit** `feat(foundation): build a mirror project's bucket and its plan and sync roles`.

### Task 3: The project file's kind

**Files:**
- Modify: `src/jaws/site.py` (`MirrorSection`, `SiteConfig.mirror`, `_one_kind`, `kind`)
- Create: `src/jaws/mirror.py` (`Mirror`)
- Modify: `src/jaws/project.py` (`Role`, `kind`, `has_components`, the refusal), `src/jaws/cli.py` (`validate`, and the stack commands' refusal)
- Test: `tests/test_site.py`, `tests/test_mirror.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `site.MirrorSection(paths: tuple[str, ...])`; `SiteConfig.kind` may be `"mirror"`; `mirror.Mirror.from_config(config: SiteConfig, settings: Settings) -> Mirror` with `project`, `bucket`, `region`, `paths`, `expire_noncurrent_days` and `role_name(role: Literal["plan", "sync"]) -> str`; `project.Role` gains `"sync"`; `Run.mirror` in `cli.py`.
- `Mirror.from_config` raises `ConfigError` when the file is not a mirror, when the project is not onboarded, when its entry is not `type: mirror`, when the entry's repository differs from the file's, or when the file states a platform tag.

- [ ] **Step 1: Write the failing tests:** the kind (`mirror` with `paths`; refused with `domain`, `site`, `dev`, `preview` or `components` beside it; refused with no paths); each path rule (absolute, no trailing slash, `..`, `./`, the root, an empty segment, two overlapping paths); `Mirror.from_config`'s five refusals and its derived names (`jaws-handbook-mirror`, `jaws-handbook-ci-plan`, `jaws-handbook-ci-sync`); `validate` on a mirror file exits 0 and logs the bucket; and each of `plan`, `apply`, `destroy --yes`, `outputs`, `release`, `task list` and `bot status` on a mirror file exits 2 with a message containing `mirror plan`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.** The refusal lives where every stack command already passes: `Project.from_config` raises it for a mirror, and `validate` takes `run.mirror` before it asks for `run.project`.
- [ ] **Step 4: Run** `uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest -q`.
- [ ] **Step 5: Commit** `feat(cli): read a mirror project's file`.

### Task 4: The engine

**Files:**
- Modify: `src/jaws/mirror.py`
- Test: `tests/test_mirror.py`

**Interfaces:**
- Produces:
  - `MirrorFile(key: str, path: Path, size: int, md5: str, content_type: str)`
  - `scan(root: Path, paths: Sequence[str]) -> list[MirrorFile]`, sorted by key
  - `MirrorPlan(add: list[MirrorFile], change: list[MirrorFile], unchanged: list[MirrorFile], remove: list[str])`, with `changes: bool`
  - `plan(local: Iterable[MirrorFile], remote: Iterable[sync.RemoteObject]) -> MirrorPlan`, pure
  - `MirrorResult(added: int, changed: int, removed: int, unchanged: int, bytes_uploaded: int)`
  - `execute(s3: S3Client, bucket: str, plan: MirrorPlan, commit: str | None, logger: Logger) -> MirrorResult`
- `scan` raises `PreflightError` for a path that is not a directory, a symbolic link (file or directory) and a Git LFS pointer (a file that starts `version https://git-lfs.github.com/spec/v1`).
- `execute` raises `RunError` naming the key on a failed upload, before any delete, and naming the keys S3 reports in a delete's `Errors`.

- [ ] **Step 1: Write the failing tests,** with a fake S3 client as `tests/test_sync.py` has: the scan (keys are repository paths; two paths; a missing path; a symlinked file; a symlinked directory; an LFS pointer; content types for `.pdf` and `.ics`); the plan (add, change, unchanged, remove; a same-size edit is a change; a rename is one add and one remove; a key outside every path is removed; an ETag that is not an MD5 is a change); the execution (uploads before deletes; `Metadata={"jaws-commit": ...}` and the content type on each `put_object`; no `CacheControl`; a failed upload leaves the deletes undone; reported delete errors raise, naming the keys; more than 1,000 removals go in batches).
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the four checks of Task 3, step 4.
- [ ] **Step 5: Commit** `feat(cli): plan and run a mirror's sync`.

### Task 5: The comment and the summary

**Files:**
- Modify: `src/jaws/report.py`
- Test: `tests/test_report.py`

**Interfaces:**
- Consumes: `mirror.MirrorPlan`, `mirror.MirrorResult`.
- Produces: `mirror_plan_comment(plan: MirrorPlan | None, bucket: str, subject: str, retention: str, max_bytes: int, provenance: Provenance, brand: BrandSection, error: str | None = None) -> str` and `mirror_sync_summary(bucket: str, plan: MirrorPlan, result: MirrorResult, commit: str | None) -> str`.
- The alert follows the spec's table: `NOTE` for no changes, `WARNING` with the counts for adds and changes only, `CAUTION` naming how many files leave the current view for any removal, `CAUTION` with the error for a failure. The table lists at most `MAX_RESOURCE_ROWS` files, removals first, and says how many more there are. The line under it is `Bucket: versioned · <retention>`.

- [ ] **Step 1: Write the failing tests:** one per alert; the 40-row cap with its count; removals listed first; a key holding `|`, a backtick and a newline rendered inside one table cell; a plan of 5,000 files stays within `max_bytes`; sizes read `84 KB`, `1.2 MB` and `512 B`; the retention line for `nothing expires` and for `old versions expire after 365 days`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement,** with `_header`, `_alert`, `_cell` and `_footer` as the other comments use them.
- [ ] **Step 4: Run** the four checks.
- [ ] **Step 5: Commit** `feat(cli): render the mirror plan comment and the sync summary`.

### Task 6: The commands

**Files:**
- Modify: `src/jaws/cli.py` (`mirror_app`, `mirror plan`, `mirror sync`)
- Test: `tests/test_cli_mirror.py`

**Interfaces:**
- Consumes: Tasks 3 to 5.
- Produces: `jaws mirror plan` (role `ci-plan`) writes `.jaws/mirror-plan-comment.md` and the outputs `result` (`no-changes`, `changes` or `failed`) and `changes` (`true` or `false`), and appends a run summary. `jaws mirror sync` (role `ci-sync`) plans the same way, executes with `github.head_sha()` as the commit, appends `mirror_sync_summary`, and writes the same two outputs. Both scan the working directory, which the workflow has checked out.
- A failed listing or scan in `mirror plan` still writes the comment, with the error, then exits with the error's code.

- [ ] **Step 1: Write the failing tests,** with a fake session as `tests/test_cli.py` builds: `mirror plan` on a clean bucket (exit 0, `changes=false`, a `NOTE` comment); with one add and one removal (`changes=true`, `CAUTION`); as the wrong role (exit 3, naming `ci-plan`); with a missing folder (exit 3, a failed comment written); `mirror sync` uploads and deletes and writes the summary; `mirror sync` as the plan role is refused; `mirror plan` on a site file is refused (exit 2).
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the four checks.
- [ ] **Step 5: Commit** `feat(cli): add mirror plan and mirror sync`.

### Task 7: The workflows

**Files:**
- Create: `.github/workflows/mirror-plan.yml`, `.github/workflows/mirror-sync.yml`
- Modify: `.github/actions/platform-role/action.yml` (`sync`), `src/jaws/platform.py` (`IDENTITY_WORKFLOWS`, `CHECK_PREFIX_WORKFLOWS`)
- Test: `tests/test_mirror_workflows.py`, `tests/test_platform_actions.py`, `tests/test_platform_cli.py`

**Interfaces:**
- Consumes: Task 6's commands and outputs.
- Produces: two `workflow_call` workflows with the inputs `platform-image`, `account-id`, `name-root` (required), `check-prefix` (default `jaws`) and `debug`; `mirror-plan.yml` also takes `app-client-id` and the secret `app-private-key`. Job names: `<check-prefix> mirror plan` and `<check-prefix> mirror sync`.

- [ ] **Step 1: Write the failing tests:** each workflow parses, with `permissions: {}` at the top and the job's grants as the spec gives them; `mirror-plan.yml` refuses any event but `pull_request` and `mirror-sync.yml` any but a push to the default branch, in a step before "Assume the role"; the steps come in the spec's order, modelled on `site-plan.yml`; "Assume the role" has no `continue-on-error`; the sync job's concurrency is `{ group: mirror-sync, cancel-in-progress: false }` and the workflow sets none at its top; the stale check compares `github.sha` with the default branch's head and every later step runs only when it isn't stale; the plan's sticky header is `mirror-plan`; `platform-role` accepts `sync`; `jaws platform check` holds a hub's `mirror-plan.yml` and `mirror-sync.yml` callers to the identity and the check prefix; and the three "what the hub never does" tests: `platform-ci.yml`'s project matrix names `site bot research databricks` and not `mirror`, `platform-bot-apply.yml` and `platform-databricks-apply.yml` look a project up among types that exclude `mirror`, and `access.project_repositories` leaves a mirror project out.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q` and `npm test`.
- [ ] **Step 5: Commit** `feat(workflows): add the mirror plan and sync workflows`.

### Task 8: The docs

**Files:**
- Create: `docs/mirrors.md`
- Modify: `README.md`, `docs/platform-workflows.md`, `docs/tagging.md`, `AGENTS.md`, `docs/superpowers/plans/2026-11-29-mirror-00-roadmap.md`

- [ ] **Step 1: Write `docs/mirrors.md`:** the type and how it differs from a site and a dataset; the hub's entry; the project file; the two workflows a project adds; who can do what; onboarding in order; reading the data and recovering a prior version as an administrator; giving a mirror up by hand; and why a private repository works.
- [ ] **Step 2: Add the type where the others are listed:** the README's commands table, kinds and registry sections; `docs/platform-workflows.md`'s project-facing workflows and check names; `docs/tagging.md`'s foundation bullet; AGENTS.md's list of types.
- [ ] **Step 3: Run** `uv run pytest -q` (the docs' own tests and the owner-values test) and `npm test`.
- [ ] **Step 4: Commit** `docs(repo): document mirror projects`.

### Task 9: Review, the pull request and the release

- [ ] **Step 1: Run every check** under "Before opening a PR" in AGENTS.md.
- [ ] **Step 2: Review the whole branch** with a fresh reviewer, against the spec and this plan's Review Focus. Fix what it finds.
- [ ] **Step 3: Open the pull request:** title `feat(cli): add mirror projects`, body from the template with every section filled in and the owner steps listed. Rebase merge it once its checks pass.
- [ ] **Step 4: Merge the Release Please pull request** once it holds these commits, and record the release in the roadmap.
