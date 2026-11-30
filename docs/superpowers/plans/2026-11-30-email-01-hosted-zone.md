# Mail Records in `hosted-zone` Implementation Plan (01)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `hosted-zone` publish MX records and TXT values longer than 255 characters, and release it as 0.2.0.

**Architecture:** one new input and resource for MX, keyed like `txt_records`; the TXT resource splits a long value into 255-character strings the way the AWS provider expects (`"first255""rest"`), and leaves a value of 255 or fewer unchanged, so no existing record changes.

**Tech Stack:** Terraform `terraform test` with mock providers; `scripts/check.sh`; terraform-docs.

**Spec:** [2026-11-30-organizational-email-design.md](../specs/2026-11-30-organizational-email-design.md), "What the foundation builds".

## Global Constraints

- **Repo:** `/Users/jimmywallace/Projects/Jaws-Platform/terraform-aws-jaws-static-site`. Work in a worktree, `../terraform-aws-jaws-static-site-email`, on `feat/hosted-zone-mail-records` from `origin/main`.
- **Conventions (its AGENTS.md):** one-line commits `type(scope): subject`, the scope from `SCOPES` in `commitlint.config.mjs` for `modules/hosted-zone`; a typed PR template (`gh pr create --template feat.md`), every section filled; squash merge; no organisation's names (`acme`, `example.com`); no cloud calls; regenerate the README with `terraform-docs --config .terraform-docs.yml modules/hosted-zone`; `scripts/check.sh` passes.
- **Values:** MX values are `"<priority> <host>"`, host without a trailing dot. A TXT value is at most 2048 characters (a 4096-bit DKIM key is about 800). Split values join 255-character chunks with `""`, as the AWS provider documents for a value over 255 characters.
- **Release:** the release PR is merged by the agent once checks pass (the roadmap's owner steps); the version is 0.2.0.

## Review Focus

1. **An existing short record doesn't change.** A value of exactly 255 characters is passed through untouched. (Task 1)
2. **A quote in a long value** is still refused: the split relies on none. (Task 1)
3. **A FQDN as an MX key** (`example.com` instead of `@`) is refused, as for TXT. (Task 1)
4. **An MX host with a trailing dot or uppercase** is refused, so Route 53's read-back never differs. (Task 1)
5. **An empty MX list** for a key is refused. (Task 1)

---

### Task 1: MX records and long TXT values

**Files:**
- Modify: `modules/hosted-zone/main.tf`, `variables.tf`, `README.md` (prose and generated table), `examples/basic/main.tf` (an MX entry and an SPF value at `@`)
- Test: `modules/hosted-zone/tests/hosted_zone.tftest.hcl`

**Interfaces:**
- Produces: `mx_records` (`map(list(object({ priority = number, host = string })))`, default `{}`), keyed by `@` or a name relative to the zone, with the same key validation as `txt_records`; `mx_ttl` (`number`, default `300`); resource `aws_route53_record.mx` (`for_each = var.mx_records`, type `MX`, records `"<priority> <host>"`). `txt_records` accepts values of 1 to 2048 characters without a double quote.

- [ ] **Step 1: Write the failing tests** in `hosted_zone.tftest.hcl`:
  - `no_mx_records_by_default`: `length(aws_route53_record.mx) == 0`.
  - `mx_record_at_the_apex`: `mx_records = { "@" = [{ priority = 10, host = "mx.example.net" }, { priority = 20, host = "mx2.example.net" }] }` gives `aws_route53_record.mx["@"]` with `name == "example.com"`, `type == "MX"`, `ttl == 300`, `records == toset(["10 mx.example.net", "20 mx2.example.net"])`.
  - `mx_ttl_is_configurable`.
  - `rejects_mx_with_no_values`, `rejects_mx_priority_out_of_range` (`-1`, `65536`, `1.5`), `rejects_mx_host_with_trailing_dot`, `rejects_uppercase_mx_host`, `rejects_fqdn_mx_key` (each `expect_failures = [var.mx_records]`).
  - `long_txt_value_is_split`: a 600-character value of `a`s under `"mail._domainkey"` gives one record whose single string is the three chunks (255, 255, 90 characters) joined by `""`.
  - `txt_value_of_255_is_unchanged`: a 255-character value passes through as it is.
  - `rejects_txt_value_over_2048` and keep `rejects_txt_value_with_a_quote`.

- [ ] **Step 2: Run them and see the new ones fail**

Run: `scripts/check.sh modules/hosted-zone`
Expected: the new runs fail (unknown variable, or the 255 limit).

- [ ] **Step 3: Implement** the input, its validations, `mx_ttl`, `aws_route53_record.mx`, and the split in `aws_route53_record.txt`'s `records`:

```hcl
records = [for s in each.value : length(s) <= 255 ? s : join("\"\"", [for i in range(0, length(s), 255) : substr(s, i, 255)])]
```

Update `txt_records`' description and validation (1 to 2048 characters, no double quote), and the README prose: MX records, and why a long TXT value is split.

- [ ] **Step 4: Run the checks**

Run: `scripts/check.sh`
Expected: every module passes, the README has no diff after terraform-docs.

- [ ] **Step 5: Commit, PR, merge, release**

```bash
git commit -am "feat(hosted-zone): publish mx records and txt values longer than 255 characters"
gh pr create --template feat.md --title "feat(hosted-zone): publish mx records and txt values longer than 255 characters"
```

Squash merge once checks pass, then merge Release Please's PR; confirm the tag `v0.2.0` and that the registry lists 0.2.0.
