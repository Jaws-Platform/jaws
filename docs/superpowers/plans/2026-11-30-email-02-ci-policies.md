# The Email Policies Implementation Plan (02)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `email/read` and `email/manage` to the CI policy catalog, limit `static-site/deploy` to the record types a site creates, and release `terraform-aws-jaws-ci` as 0.9.0.

**Architecture:** two leaves in the catalog's existing shape, each reading one SSM SecureString: `email/read` is a `read` policy, so a plan role may hold it; `email/manage` is a `write` policy, so only an apply role may. `static-site/deploy`'s record statement gains a record-type condition.

**Tech Stack:** Terraform `terraform test` with mock providers; `scripts/check.sh`; terraform-docs.

**Spec:** [2026-11-30-organizational-email-design.md](../specs/2026-11-30-organizational-email-design.md), "What the foundation builds", "Credentials" and "Security".

## Global Constraints

- **Repo:** `/Users/jimmywallace/Projects/Jaws-Platform/terraform-aws-jaws-ci`. Work in a worktree, `../terraform-aws-jaws-ci-email`, on `feat/email-policies` from `origin/main` (0.8.0).
- **Patterns to copy:** `modules/ci-policies/databricks/read/` for reading and decrypting one SSM parameter (the `ReadSecret` and `DecryptSecretThroughSsm` statements); `modules/ci-policies/mirror/read/` for a recent leaf's files, README and tests; "Adding a policy" in `modules/ci-policies/README.md`.
- **Values:** the credentials are `arn:aws:ssm:us-east-1:<account>:parameter/<name_root>/email/credentials/read` and `.../write`. `email/read` accepts only an ARN ending `/email/credentials/read`, `email/manage` only one ending `/email/credentials/write`; neither accepts a wildcard. Each grants exactly `ssm:GetParameter` on its ARN and `kms:Decrypt` with `kms:EncryptionContext:PARAMETER_ARN` equal to it and `kms:ViaService` `ssm.us-east-1.amazonaws.com`, and nothing else.
- **`static-site/deploy`:** its `ChangeProjectRecords` statement adds `"ForAllValues:StringEquals" = { "route53:ChangeResourceRecordSetsRecordTypes" = ["A", "AAAA", "CNAME"] }` beside the name condition. A site creates A and AAAA aliases and CNAME certificate validation records, nothing else.
- **Conventions (its AGENTS.md):** one-line commits scoped `ci-policies`; typed PR template; squash merge; `acme` in examples and tests; no cloud calls; READMEs regenerated with terraform-docs; `scripts/check.sh` passes. Both leaves join `every_policy_fits_the_managed_policy_size_limit`.
- **Release:** the agent merges the release PR once checks pass; the version is 0.9.0.

## Review Focus

1. **The write credential on a pull request.** `email/manage` asked of `ci-plan-role` is refused, as every `write` policy is. (Task 1)
2. **The wrong credential.** `email/read` given the `.../write` ARN, or `email/manage` the `.../read` one, is refused at plan. (Task 1)
3. **A wildcard ARN** (`parameter/acme/email/*`) is refused by both. (Task 1)
4. **An action too many.** Each leaf's statement set is compared whole. (Task 1)
5. **A site writing an MX or TXT record.** The deploy policy's condition is asserted exactly, so dropping it fails a test. (Task 2)

---

### Task 1: `email/read` and `email/manage`

**Files:**
- Create: `modules/ci-policies/email/read/{main,variables,outputs,versions}.tf`, `README.md`, `tests/email_read.tftest.hcl`
- Create: `modules/ci-policies/email/manage/{main,variables,outputs,versions}.tf`, `README.md`, `tests/email_manage.tftest.hcl`
- Modify: `modules/ci-policies/main.tf` (catalog `"email/read" = "read"`, `"email/manage" = "write"`, two module blocks), `outputs.tf` (`local.created`), `variables.tf` (`policy_inputs.email`, and a validation on `policies` requiring the matching attribute), `README.md`, `tests/ci_policies.tftest.hcl`; the role modules' `policies` descriptions (`ci-plan-role` lists `email/read`, `ci-apply-role` both) and their READMEs.

**Interfaces:**
- Produces: each leaf takes `name` and `credential_parameter_arn` (`string`) and outputs `arn`, `name` and `policy`, with one `aws_iam_policy.this` tagged `Component = "ci"`. `policy_inputs.email = optional(object({ read_parameter_arn = optional(string), write_parameter_arn = optional(string) }))`: `email/read` takes `read_parameter_arn`, `email/manage` takes `write_parameter_arn`.

- [ ] **Step 1: Write the failing tests:** each leaf's statements compared whole (`ReadEmailCredential`, `DecryptEmailCredentialThroughSsm`); the ARN validations (wrong kind, wildcard, another region); in `ci_policies.tftest.hcl`, a plan role with `email/read`, an apply role with `email/manage`, a plan role refusing `email/manage`, and each refusing a missing `policy_inputs.email` attribute; both leaves in the size test.
- [ ] **Step 2: Run** `scripts/check.sh modules/ci-policies modules/ci-policies/email/read modules/ci-policies/email/manage` and see them fail.
- [ ] **Step 3: Implement** the leaves, the catalog entries and the input section.
- [ ] **Step 4: Run** `scripts/check.sh`; every module passes and no README differs.
- [ ] **Step 5: Commit** `feat(ci-policies): add the email policies, each reading one credential`

### Task 2: `static-site/deploy` writes only a site's record types

**Files:**
- Modify: `modules/ci-policies/static-site/deploy/main.tf`, its `README.md` and `tests/`

- [ ] **Step 1: Write the failing test** `records_are_limited_to_a_site_s_types`: the `ChangeProjectRecords` condition equals the name condition plus `ForAllValues:StringEquals` on `route53:ChangeResourceRecordSetsRecordTypes` = `["A", "AAAA", "CNAME"]`.
- [ ] **Step 2: Run** it and see it fail.
- [ ] **Step 3: Implement** the condition; say in the README why (a site at the zone's apex would otherwise reach its MX, SPF and `_dmarc`).
- [ ] **Step 4: Run** `scripts/check.sh`.
- [ ] **Step 5: Commit** `feat(ci-policies): limit a site's deploy role to a, aaaa and cname records`, then one PR titled `feat(ci-policies): add the email policies and limit a site's record types`; squash merge once checks pass, merge the release PR, and confirm `v0.9.0`.
