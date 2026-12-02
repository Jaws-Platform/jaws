# `private-bucket` CloudFront Readers Implementation Plan (02)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `private-bucket` grant named CloudFront distributions read and list access to named folders, so a mirror can serve a private site. Release it as 0.5.0.

**Architecture:** one new optional input, `cloudfront_readers`. Each reader adds two `Allow` statements to the bucket policy for the `cloudfront.amazonaws.com` service principal, both conditioned on the distribution's ARN:
- `s3:GetObject` under the reader's folders;
- `s3:ListBucket` with an `s3:prefix` condition limited to those folders.

The default is empty, so no existing caller's policy changes.

**Tech Stack:** Terraform `terraform test` with mock providers; `scripts/check.sh`; terraform-docs.

**Spec:** [docs/superpowers/specs/2026-12-01-private-sites-design.md](../specs/2026-12-01-private-sites-design.md), "Serving a mirror" and "Listing a folder".

## Global Constraints

- **Repo:** `/Users/jimmywallace/JWall-Engineering/Projects/JAWS/terraform-aws-jaws-foundation`. Work in a new worktree, `../terraform-aws-jaws-foundation-private-sites`, on branch `feat/private-bucket-cloudfront-readers` from `origin/main` (0.4.0).
- **Only `modules/private-bucket/` changes,** and its README.
- **No existing caller changes.** With `cloudfront_readers = []`, the policy is the document it is today. `tls_only_policy`, `access_writer_only` and `access_with_readers` pass unchanged.
- **Not with `access` yet.** `access`'s deny fences match `aws:PrincipalArn`, which a CloudFront request doesn't carry, so they would deny every reader. The two are refused together, and the roadmap records the follow-up.
- **Conventions (AGENTS.md):**
  - never push to `main`;
  - one-line commits of at most 100 characters, scoped `private-bucket`, ending with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - no cloud calls;
  - the README regenerated with terraform-docs;
  - the merge and the release are the owner's.

## Review Focus

1. **Block Public Access.** The bucket keeps `block_public_policy = true`. An `Allow` to a service principal conditioned on `AWS:SourceArn` isn't public by S3's rules, and the README says so, citing it. (Task 1)
2. **A folder at the bucket's root.** `""` and `"/"` are refused, so no reader gets the whole mirror. (Task 1)
3. **A sibling that shares a prefix.** `documents/form/` granted must not reach `documents/formation/`. Each resource is `<folder>*` and each folder ends in `/`, so it doesn't, and a test says so. (Task 1)
4. **Two readers.** Each gets its own pair of statements, numbered in list order, and neither's condition names the other. (Task 1)
5. **The 20 KB limit.** The existing precondition still guards the size, with readers included. (Task 1)

---

### Task 1: `cloudfront_readers`

**Files:**
- Modify: `modules/private-bucket/variables.tf` (new `cloudfront_readers`)
- Modify: `modules/private-bucket/main.tf` (reader statements in `local.bucket_policy`)
- Modify: `modules/private-bucket/tests/private_bucket.tftest.hcl`
- Modify: `modules/private-bucket/README.md`

**Interfaces:**
- Produces: `cloudfront_readers = list(object({ distribution_arn = string, prefixes = list(string) }))`, default `[]`. Plan 05 passes, for each mirror, the entries of the private sites that name it in `readers`. Each entry is the jaws-private-site root module's `mirror_readers[<mirror>]` (plan 04).

- [ ] **Step 1: Write the failing tests**, after `access_with_readers`, with one reader `{ distribution_arn = "arn:aws:cloudfront::123456789012:distribution/E1234567890ABC", prefixes = ["documents/formation/", "documents/compliance/"] }` unless stated:
  - `run "cloudfront_reader_statements"`: the policy is `DenyInsecureTransport`, then:
    - `AllowCloudFrontRead0`: `Effect = "Allow"`, `Principal = { Service = "cloudfront.amazonaws.com" }`, `Action = "s3:GetObject"`, `Resource = ["arn:aws:s3:::<bucket>/documents/compliance/*", "arn:aws:s3:::<bucket>/documents/formation/*"]` (sorted), `Condition = { StringEquals = { "AWS:SourceArn" = "<arn>" } }`.
    - `AllowCloudFrontList0`: the same principal, `Action = "s3:ListBucket"`, `Resource = "arn:aws:s3:::<bucket>"`, `Condition = { StringEquals = { "AWS:SourceArn" = "<arn>" }, StringLike = { "s3:prefix" = ["documents/compliance/*", "documents/formation/*"] } }`.
  - `run "two_cloudfront_readers"`: a second reader, `distribution/E0987654321XYZ` with `["equity/"]`, adds `AllowCloudFrontRead1` and `AllowCloudFrontList1`, naming only its own ARN and folder.
  - `run "sibling_prefixes_stay_apart"`: with `["documents/form/"]`, no resource or `s3:prefix` value starts with `documents/formation`.
  - `run "rejects_the_root"`: `prefixes = [""]`, and in another run `["/"]`, each fails `var.cloudfront_readers`.
  - `run "rejects_overlapping_reader_prefixes"`: `["documents/", "documents/tax/"]` fails.
  - `run "rejects_a_wildcard_distribution"`: `distribution/*` fails.
  - `run "rejects_readers_with_access"`: any reader together with `access = { admin_principal_arns = [...] }` fails, with the message `cloudfront_readers can't be combined with access yet: access's fences match aws:PrincipalArn, which a CloudFront request doesn't carry.`

- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/private-bucket && terraform init -backend=false >/dev/null && terraform test)`
Expected: the new runs FAIL on an unknown variable.

- [ ] **Step 3: Add the variable and the statements**
  - **The variable's validations:**
    - each ARN matches `^arn:aws:cloudfront::[0-9]{12}:distribution/[A-Z0-9]+$`, and no two readers share one;
    - each reader has at least one prefix;
    - each prefix matches `access`'s prefix pattern, without its `""` case;
    - no two prefixes of one reader overlap;
    - the combination rule above.
  - **The description:** what a reader gets; that the CloudFront distribution must use an origin access control; and that the statements are allows, so they are the only grant a service principal has.
  - **In `main.tf`:** append the reader statements after `local.insecure_transport`. With `access` null, the hardened statements are absent anyway.

- [ ] **Step 4: Regenerate the README and run the module's checks**

Run: `terraform-docs --config .terraform-docs.yml modules/private-bucket && scripts/check.sh modules/private-bucket`
Expected: `All checks passed.`

- [ ] **Step 5: Commit**

```bash
git add modules/private-bucket
git commit -m "feat(private-bucket): grant cloudfront distributions read and list access to named folders" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Review and the pull request

- [ ] **Step 1: Review the branch** with a fresh reviewer, against this plan's Review Focus.
- [ ] **Step 2: Run `scripts/check.sh`.** Expected: `All checks passed.`
- [ ] **Step 3: Open the pull request,** with the owner's go-ahead to push. Title: the commit's header. Body: the repository's template, every section filled in.
- [ ] **Step 4: Hand to the owner:** the merge, then the Release Please pull request, which cuts 0.5.0. Record the release in the roadmap's Status column.
