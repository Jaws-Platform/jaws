# `private-bucket` Keeps Every Version Implementation Plan (02)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `private-bucket` keep every noncurrent version when `noncurrent_version_expiration_days` is null, so a mirror's bucket can keep its whole history, and release it as 0.4.0.

**Architecture:** one variable becomes nullable, and the lifecycle rule that reads it becomes conditional. The default stays 30, so no existing caller's plan changes.

**Tech Stack:** Terraform `terraform test` with mock providers; `scripts/check.sh`; terraform-docs.

**Spec:** [docs/superpowers/specs/2026-11-29-mirror-projects-design.md](../specs/2026-11-29-mirror-projects-design.md), "What the foundation builds" (the bucket: "Noncurrent versions expire only when the entry sets `expire_noncurrent_days`").

## Global Constraints

- **Repo:** `/Users/jimmywallace/Projects/Jaws-Platform/terraform-aws-jaws-foundation`. Its checkout is on another branch: work in a new worktree, `../terraform-aws-jaws-foundation-mirror`, on branch `feat/private-bucket-keep-versions` from `origin/main` (0.3.0).
- **Only `modules/private-bucket/` changes,** and its README.
- **No existing caller changes.** With the default, the lifecycle configuration is the same three-rule-or-two-rule document it is today, in the same order.
- **Conventions (AGENTS.md):** never push to `main`; one-line commits of at most 100 characters, scoped `private-bucket`, ending with a blank line and `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`; no cloud calls; the README regenerated with terraform-docs; the merge and the release are the owner's.

## Review Focus

1. **An existing bucket's plan.** A caller that sets nothing still gets `expire-noncurrent-versions` as rule 0, at 30 days. (Task 1, `lifecycle_defaults`, unchanged)
2. **Zero and fractions.** `0` and `1.5` are still refused; only null is new. (Task 1)
3. **An empty lifecycle.** With null, the configuration still holds the multipart-abort rule, so S3 never receives a lifecycle with no rules. (Task 1)
4. **Null with a current expiry.** `noncurrent_version_expiration_days = null` with `current_object_expiration_days = 7` keeps the current-expiry rule and drops only the noncurrent one. (Task 1)

---

### Task 1: A null noncurrent expiry

**Files:**
- Modify: `modules/private-bucket/variables.tf` (`noncurrent_version_expiration_days`)
- Modify: `modules/private-bucket/main.tf` (`aws_s3_bucket_lifecycle_configuration.this`)
- Modify: `modules/private-bucket/tests/private_bucket.tftest.hcl`
- Modify: `modules/private-bucket/README.md`

**Interfaces:**
- Produces: `noncurrent_version_expiration_days` is `number`, default `30`, and accepts `null`: every noncurrent version is kept. Plan 03 passes it from a mirror's `expire_noncurrent_days`.

- [ ] **Step 1: Write the failing tests**, beside `lifecycle_custom`:

```hcl
run "keeps_every_version_when_null" {
  command = plan

  variables {
    noncurrent_version_expiration_days = null
  }

  assert {
    condition     = [for r in aws_s3_bucket_lifecycle_configuration.this.rule : r.id] == ["abort-incomplete-multipart-uploads"]
    error_message = "with a null noncurrent expiry, only the multipart-abort rule remains"
  }
}

run "null_noncurrent_expiry_keeps_the_current_expiry" {
  command = plan

  variables {
    noncurrent_version_expiration_days = null
    current_object_expiration_days     = 7
  }

  assert {
    condition = [for r in aws_s3_bucket_lifecycle_configuration.this.rule : r.id] == [
      "expire-current-objects",
      "abort-incomplete-multipart-uploads",
    ]
    error_message = "a null noncurrent expiry drops only the noncurrent rule"
  }
}

run "rejects_fractional_days" {
  command = plan

  variables {
    noncurrent_version_expiration_days = 1.5
  }

  expect_failures = [var.noncurrent_version_expiration_days]
}
```

`lifecycle_defaults`, `lifecycle_custom` and `rejects_zero_days` stay as they are, and must still pass.

- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/private-bucket && terraform init -backend=false >/dev/null && terraform test)`
Expected: `keeps_every_version_when_null` and `null_noncurrent_expiry_keeps_the_current_expiry` FAIL on the variable's validation.

- [ ] **Step 3: Make the variable nullable and the rule conditional**
- `variables.tf`: the validation passes for null, written as `current_object_expiration_days`'s is. The description becomes: `Overwritten and deleted object versions are kept this many days before they expire. `null` keeps every version forever.`
- `main.tf`: the `expire-noncurrent-versions` rule becomes a `dynamic "rule"` over the value when it is not null, first in the resource as today, with the same id, status, filter and content. The comment above it says old versions are a safety net by default, and an archive when the caller passes null.

- [ ] **Step 4: Regenerate the README and run the module's checks**

Run: `terraform-docs --config .terraform-docs.yml modules/private-bucket && scripts/check.sh modules/private-bucket`
Expected: `All checks passed.`

- [ ] **Step 5: Commit**

```bash
git add modules/private-bucket
git commit -m "feat(private-bucket): keep every version when the noncurrent expiry is null" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

### Task 2: Review and the pull request

- [ ] **Step 1: Review the branch** with a fresh reviewer, against this plan's Review Focus.
- [ ] **Step 2: Run `scripts/check.sh`.** Expected: `All checks passed.`
- [ ] **Step 3: Open the pull request,** with the owner's go-ahead to push: title `feat(private-bucket): keep every version when the noncurrent expiry is null`, body from the repository's pull request template with every section filled in.
- [ ] **Step 4: Hand to the owner:** the merge, then the Release Please pull request, which cuts 0.4.0. Record the release in the roadmap's Status column.
