# Mirror CI Policies and the Sync Role Implementation Plan (01)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the two `mirror` policies and a role that only a repository's `main` branch can assume to `terraform-aws-jaws-ci`, so Jaws's foundation can build a mirror project's `ci-plan` and `ci-sync` roles, and release it as 0.8.0.

**Architecture:** two leaves under `modules/ci-policies/mirror/`, in the catalog's existing shape. `mirror/read` is a `read` policy, so the existing `ci-plan-role` takes it. `mirror/sync` is the only policy of a new class, `sync`, which only a new role kind, `sync`, accepts. A new module, `ci-sync-role`, builds that role the way `ci-release-role` builds the release role, trusting one branch where that one trusts tags.

**Tech Stack:** Terraform `terraform test` with mock providers; `scripts/check.sh`; terraform-docs.

**Spec:** [docs/superpowers/specs/2026-11-29-mirror-projects-design.md](../specs/2026-11-29-mirror-projects-design.md), "What the foundation builds" and "Who can do what".

## Global Constraints

**Where things live**
- **Repo:** `/Users/jimmywallace/Projects/Jaws-Platform/terraform-aws-jaws-ci`. Its checkout is behind `origin/main`: work in a new worktree, `../terraform-aws-jaws-ci-mirror`, on branch `feat/mirror-policies` from `origin/main` (0.7.1).
- **Comparing in a test.** Terraform's `==` is false between a list and a tuple, and between a map and an object, even when their elements match. Compare a function's list with `tolist([...])`, and an output map with `jsonencode(...)` on both sides, as `ci_policies.tftest.hcl` already does.
- **Patterns to copy:** `modules/ci-policies/dataset/read/` for a leaf (files, README, test file). `modules/ci-release-role/` for the role module (files, README, `examples/basic/`, tests). Adding a leaf follows "Adding a policy" in `modules/ci-policies/README.md`.

**Names and values, from the spec**
- The bucket is `<name_root>-<project>-mirror`. The role is `<name_root>-<project>-ci-sync`.
- `mirror/read` grants exactly `s3:ListBucket` on the bucket.
- `mirror/sync` grants exactly `s3:ListBucket` on the bucket, and `s3:PutObject` and `s3:DeleteObject` on `<bucket>/*`. It grants no `s3:GetObject`, no `s3:DeleteObjectVersion`, and nothing that writes a bucket's configuration, policy or versioning.
- The sync role trusts `ref:refs/heads/main` and nothing else.

**Conventions (AGENTS.md)**
- Never push to `main`. One pull request, squash merged.
- Commits are one line, at most 100 characters, `type(scope): subject`, scoped to the module touched, ending with a blank line and `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- This plan adds one commit scope, `ci-sync-role`, with its module, as every module has one. A new scope is the owner's to approve (AGENTS.md): Task 3 doesn't start without it.
- No organisation's names: examples and tests use `acme`.
- No cloud calls, and never `terraform apply`.
- Each module's README is regenerated with `terraform-docs --config .terraform-docs.yml modules/<name>` after any input or output change.
- The release and the merge are the owner's.

**Size:** both leaves fit the 6,144-character managed-policy limit. Add both to `every_policy_fits_the_managed_policy_size_limit`.

## Review Focus

1. **Another project's bucket.** A `bucket_name` that isn't `<name_root>-<project>-mirror`, such as another project's mirror or this project's records bucket, is refused at plan. (Task 1)
2. **A pull request that can write.** `mirror/sync` asked of the plan role, or of the apply, release or task role, is refused: only a `sync` role takes it. (Task 2)
3. **An action too many.** `mirror/sync`'s actions are exactly the three above. A test compares the whole set, so a later wildcard or added action fails it. (Task 1)
4. **A branch pattern.** `ci-sync-role` with `branch = "main*"` is refused, and its trust uses `StringEquals`, so a branch named `main-2` can never assume the role. (Task 3)
5. **A name too long.** A `name_root` and `project` whose `<name_root>-<project>-ci-sync` passes IAM's 64 characters is refused at plan, naming the limit. (Task 3)

---

### Task 1: The two leaves

**Files:**
- Create: `modules/ci-policies/mirror/read/{main,variables,outputs,versions}.tf`, `README.md`, `tests/mirror_read.tftest.hcl`
- Create: `modules/ci-policies/mirror/sync/{main,variables,outputs,versions}.tf`, `README.md`, `tests/mirror_sync.tftest.hcl`

**Interfaces:**
- Produces: each leaf takes `name`, `name_root`, `project` and `bucket_name` (all `string`), and outputs `arn`, `name` and `policy`, as `dataset/read` does. One `aws_iam_policy.this`, `tags = { Component = "ci" }`.

- [ ] **Step 1: Write the failing tests**

`modules/ci-policies/mirror/read/tests/mirror_read.tftest.hcl`:

```hcl
mock_provider "aws" {
  override_during = plan
}

variables {
  name        = "acme-handbook-ci-plan-mirror-read"
  name_root   = "acme"
  project     = "handbook"
  bucket_name = "acme-handbook-mirror"
}

run "lists_the_mirror_bucket_and_nothing_else" {
  command = plan

  assert {
    condition = jsondecode(aws_iam_policy.this.policy).Statement == [{
      Sid      = "ListMirrorBucket"
      Effect   = "Allow"
      Action   = ["s3:ListBucket"]
      Resource = ["arn:aws:s3:::acme-handbook-mirror"]
    }]
    error_message = "mirror/read is one statement: s3:ListBucket on the mirror bucket"
  }
}

run "rejects_another_projects_mirror" {
  command = plan
  variables { bucket_name = "acme-other-mirror" }
  expect_failures = [var.bucket_name]
}

run "rejects_a_bucket_that_is_not_the_mirror" {
  command = plan
  variables { bucket_name = "acme-handbook-records" }
  expect_failures = [var.bucket_name]
}
```

`modules/ci-policies/mirror/sync/tests/mirror_sync.tftest.hcl`: the same `mock_provider`, the same variables with `name = "acme-handbook-ci-sync-mirror-sync"`, the same two `rejects_` runs, and:

```hcl
run "grants_exactly_list_put_and_delete" {
  command = plan

  assert {
    condition = sort(distinct(flatten([
      for s in jsondecode(aws_iam_policy.this.policy).Statement : s.Action
    ]))) == tolist(["s3:DeleteObject", "s3:ListBucket", "s3:PutObject"])
    error_message = "mirror/sync grants three actions: no read, no version delete, no bucket configuration"
  }
}

run "objects_under_the_bucket_and_the_bucket_itself" {
  command = plan

  assert {
    condition = {
      for s in jsondecode(aws_iam_policy.this.policy).Statement : s.Sid => s.Resource
      } == {
      ListMirrorBucket   = ["arn:aws:s3:::acme-handbook-mirror"]
      WriteMirrorObjects = ["arn:aws:s3:::acme-handbook-mirror/*"]
    }
    error_message = "listing is on the bucket, and writes are on its objects"
  }

  assert {
    condition = [
      for s in jsondecode(aws_iam_policy.this.policy).Statement : s.Action if s.Sid == "WriteMirrorObjects"
    ][0] == ["s3:PutObject", "s3:DeleteObject"]
    error_message = "the object statement adds, replaces and removes current objects"
  }
}
```

- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/ci-policies/mirror/read && terraform init -backend=false >/dev/null && terraform test)`, and the same in `mirror/sync`.
Expected: FAIL, no configuration files.

- [ ] **Step 3: Write the leaves**

Copy `dataset/read`'s four `.tf` files and README into each folder, then:
- `variables.tf`: keep `name`, `name_root` and `project`. Replace `bucket_names` with `bucket_name` (`string`), valid only when it equals `"${var.name_root}-${var.project}-mirror"`, with the error `bucket_name must be <name_root>-<project>-mirror, the project's mirror bucket.`
- `main.tf`: the statements the tests give, with `Action` and `Resource` as lists.
- Descriptions, frozen:
  - `CI policy mirror/read: list the project's mirror bucket`
  - `CI policy mirror/sync: list the project's mirror bucket, and add, replace and remove its current objects`
- README, above the terraform-docs markers:
  - `mirror/read`: lists a mirror project's bucket, for `jaws mirror plan`. A listing shows key names, sizes and ETags, never an object. Class: **read**.
  - `mirror/sync`: lists the bucket, and adds, replaces and removes its current objects, for `jaws mirror sync`. It reads no object back. It can't delete a version, and on a versioned bucket a delete only adds a delete marker. It can't change the bucket's configuration. Class: **sync**.
  - Both name the request: `policies = ["mirror/read"]` (or `"mirror/sync"`) with `policy_inputs = { mirror = { bucket_name = "..." } }`.

- [ ] **Step 4: Run the tests and the module checks**

Run: `scripts/check-module.sh modules/ci-policies/mirror/read && scripts/check-module.sh modules/ci-policies/mirror/sync`
Expected: every step passes, the terraform-docs check included (run terraform-docs on each folder first).

- [ ] **Step 5: Commit**

```bash
git add modules/ci-policies/mirror
git commit -m "feat(ci-policies): add the mirror read and sync leaves" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task 2: The catalog and the `sync` class

**Files:**
- Modify: `modules/ci-policies/main.tf` (the `catalog`, `allowed_classes`, the family locals, two module blocks)
- Modify: `modules/ci-policies/variables.tf` (`role`, `policies`, `policy_inputs`)
- Modify: `modules/ci-policies/outputs.tf` (`local.created`)
- Modify: `modules/ci-policies/tests/ci_policies.tftest.hcl`
- Modify: `modules/ci-policies/README.md`, `modules/ci-plan-role/variables.tf`, `modules/ci-apply-role/variables.tf`, and those two modules' READMEs

**Interfaces:**
- Consumes: Task 1's leaves.
- Produces: `policies` accepts `mirror/read` (class `read`) and `mirror/sync` (class `sync`). `role` accepts `sync`, whose classes are `sync` and `common`. `policy_inputs.mirror = { bucket_name = string }`. Policy names are `<name_root>-<project>-ci-<role>-mirror-read` and `-mirror-sync`.

- [ ] **Step 1: Write the failing tests**, in `ci_policies.tftest.hcl`. Each run sets `name_root = "acme"` and `project = "handbook"`, and where it asks for a mirror policy, `policy_inputs = { mirror = { bucket_name = "acme-handbook-mirror" } }`.

| Run | Variables | Asserts |
|---|---|---|
| `sync_role_accepts_only_sync_and_common` | `role = "sync"`, `policies = ["mirror/sync"]` | `jsonencode(output.names) == jsonencode({ "mirror/sync" = "acme-handbook-ci-sync-mirror-sync" })` |
| `plan_role_accepts_mirror_read` | `role = "plan"`, `policies = ["mirror/read"]` | `jsonencode(output.names) == jsonencode({ "mirror/read" = "acme-handbook-ci-plan-mirror-read" })` |
| `plan_role_rejects_mirror_sync` | `role = "plan"`, `policies = ["mirror/sync"]` | `expect_failures = [var.policies]` |
| `apply_role_rejects_mirror_sync` | `role = "apply"`, `policies = ["mirror/sync"]` | `expect_failures = [var.policies]` |
| `sync_role_rejects_read_and_write` | `role = "sync"`, `policies = ["mirror/read"]` | `expect_failures = [var.policies]` |
| `rejects_mirror_without_inputs` | `role = "plan"`, `policies = ["mirror/read"]`, no `policy_inputs` | `expect_failures = [var.policies]` |
| `every_role_may_take_ecr_public_pull_sync` | as the other five `every_role_may_take_ecr_public_pull_*` runs, with `role = "sync"` | as they do |

Also add `mirror/read` and `mirror/sync` to `every_policy_fits_the_managed_policy_size_limit`.

- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/ci-policies && terraform init -backend=false >/dev/null && terraform test)`
Expected: the new runs FAIL: `mirror/read` is an unknown policy, and `sync` is not a role.

- [ ] **Step 3: Wire the catalog**

- `main.tf`: `"mirror/read" = "read"` and `"mirror/sync" = "sync"` in `catalog`; `sync = ["sync", "common"]` in `allowed_classes`, with a comment that the sync role trusts one branch of a consumer repository and may only write that project's mirror; `mirror = var.policy_inputs.mirror`; `module "mirror_read"` and `module "mirror_sync"`, shaped like `dataset_read`, passing `bucket_name = local.mirror.bucket_name`.
- `variables.tf`: `sync` in `role`'s validation, description and error; both names in `policies`' description; a validation that `mirror/*` requires `policy_inputs.mirror.bucket_name`, with the error `mirror/* policies require policy_inputs.mirror.bucket_name.`; `mirror = optional(object({ bucket_name = string }))` in `policy_inputs`, described as the project's mirror bucket, `<name_root>-<project>-mirror`.
- `outputs.tf`: both in `local.created`.
- `ci-plan-role` and `ci-apply-role`: add `mirror/read` to the `policies` description, and to any allow-list beside it. `mirror/sync` goes in neither.

- [ ] **Step 4: Update the docs.** In `modules/ci-policies/README.md`: a catalog row for each policy (class, what it grants, its input), `sync` in the roles-and-classes table, and one sentence where the classes are explained: only a sync role may write a mirror, so no pull request can. Regenerate the three READMEs with terraform-docs.

- [ ] **Step 5: Run the checks**

Run: `scripts/check.sh modules/ci-policies modules/ci-plan-role modules/ci-apply-role`
Expected: `All checks passed.`

- [ ] **Step 6: Commit**

```bash
git add modules/ci-policies modules/ci-plan-role modules/ci-apply-role
git commit -m "feat(ci-policies): add the sync class and the mirror policies to the catalog" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task 3: The `ci-sync-role` module

**Files:**
- Create: `modules/ci-sync-role/{main,variables,outputs,versions}.tf`, `README.md`, `examples/basic/{main,versions}.tf`, `tests/ci_sync_role.tftest.hcl`
- Modify: `commitlint.config.mjs` (`SCOPES`), `CONTRIBUTING.md` (the Scopes table), `README.md` (the roles table and the modules table)

**Interfaces:**
- Consumes: Task 2's `role = "sync"` and `mirror/sync`.
- Produces: `module "…" { source = "Jaws-Platform/jaws-ci/aws//modules/ci-sync-role" }` with inputs `name_root`, `project`, `repository`, `owner_id`, `repository_id`, `oidc_provider_arn`, `policies`, `policy_inputs` and `branch` (default `"main"`), and outputs `role_arn`, `role_name` and `policy_arns`, as `ci-release-role` has. Plan 03 calls it from `foundation/mirrors.tf`.

- [ ] **Step 1: Write the failing tests**, in `tests/ci_sync_role.tftest.hcl`, copying `ci_release_role.tftest.hcl`'s mocks and the way it reads the trust policy. File variables: `name_root = "acme"`, `project = "handbook"`, `repository = "acme/handbook"`, `policies = ["mirror/sync"]`, `policy_inputs = { mirror = { bucket_name = "acme-handbook-mirror" } }`.

| Run | Variables | Asserts |
|---|---|---|
| `role_identity` | | the role is named `acme-handbook-ci-sync`, with `Component = "ci"` |
| `trusts_the_main_branch_only` | | the trust's subjects are exactly `["repo:acme/handbook:ref:refs/heads/main"]`, matched with `StringEquals`, and the statement has no `StringLike` |
| `trusts_the_immutable_form_too` | `owner_id = "1"`, `repository_id = "2"` | the subjects also hold `repo:acme@1/handbook@2:ref:refs/heads/main`, and nothing else |
| `custom_branch` | `branch = "trunk"` | the subject ends `ref:refs/heads/trunk` |
| `rejects_a_branch_pattern` | `branch = "main*"` | `expect_failures = [var.branch]` |
| `policies_come_from_the_catalog` | | `keys(output.policy_arns) == tolist(["mirror/sync"])` |
| `rejects_read_and_write_policies` | `policies = ["mirror/read"]` | `expect_failures = [var.policies]` |
| `rejects_a_name_over_64_characters` | `project = "a-project-name-that-is-far-too-long-for-an-iam-role-name"` | `expect_failures = [var.project]` |

- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/ci-sync-role && terraform init -backend=false >/dev/null && terraform test)`
Expected: FAIL, no configuration files.

- [ ] **Step 3: Write the module**, from `ci-release-role`:
- `main.tf`: `local.name = "${var.name_root}-${var.project}-ci-sync"`; `module "policies"` with `role = "sync"`; `module "role"` with `subjects = ["ref:refs/heads/${var.branch}"]`, `trust_statement_sid = "GitHubBranch"` and the description `mirror sync for ${var.repository}'s ${var.branch} branch`.
- `variables.tf`: as `ci-release-role`'s, with:
  - `project`'s length check on `-ci-sync`;
  - `policies` accepting only `mirror/sync`, `ecr/pull` and `ecr-public/pull`, with the error `ci-sync-role accepts only sync and common policies: mirror/sync, ecr/pull, ecr-public/pull.`;
  - `branch` in place of `tag_pattern`: default `"main"`, valid when it matches `^[A-Za-z0-9._/-]+$`, with the error ``branch must be one branch's name, with no `*` or `?`: a pattern would let other branches assume the role.``
- `examples/basic/main.tf`: `ci-release-role`'s example, with `project = "handbook"`, `repository = "acme/handbook"`, `policies = ["mirror/sync"]` and the mirror input.
- `README.md`: what the role is for (a mirror project's sync, from one branch), that no pull request, tag or other branch can assume it, a usage snippet whose version line ends `# x-release-please-version`, and the terraform-docs block.

- [ ] **Step 4: Add the scope and the docs**
- `commitlint.config.mjs`: `"ci-sync-role": "The ci-sync-role module in modules/ci-sync-role"`, after `ci-release-role`. The same row in CONTRIBUTING.md's Scopes table, in the same place.
- Root `README.md`: the row `<name_root>-<project>-ci-sync` | `ci-sync-role` | `ref:refs/heads/<branch>` | sync, common in the roles table, and the module's row in the modules table.

- [ ] **Step 5: Run everything**

Run: `scripts/check.sh`
Expected: `All checks passed.` (the commit-message tooling's scope table test included).

- [ ] **Step 6: Commit**

```bash
git add modules/ci-sync-role commitlint.config.mjs CONTRIBUTING.md README.md
git commit -m "feat(ci-sync-role): add the role a mirror project's main branch assumes" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task 4: Review and the pull request

- [ ] **Step 1: Review the whole branch** against the spec's "What the foundation builds" and this plan's Review Focus, with a fresh reviewer. Fix what it finds, in the task's own style.
- [ ] **Step 2: Run `scripts/check.sh` once more.** Expected: `All checks passed.`
- [ ] **Step 3: Open the pull request,** with the owner's go-ahead to push: title `feat(ci-policies): add the mirror policies and the sync role`, body from `.github/pull_request_template.md` with every section filled in.
- [ ] **Step 4: Hand to the owner:** the merge, then the Release Please pull request, which cuts 0.8.0. Record the release in the roadmap's Status column.
