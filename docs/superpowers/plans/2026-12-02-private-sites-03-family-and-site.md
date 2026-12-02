# The `jaws-private-site` Family, `site-bucket` and `distribution` Implementation Plan (03)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create the module family `Jaws-Platform/jaws-private-site/aws`, with:
- `site-bucket`: a private site's bucket, which only its distribution reads;
- `distribution`: the CloudFront distribution that serves it behind a Lambda@Edge viewer function, with mirror folders as extra origins and private response headers.

**Architecture:** a new repository with the same tooling as `terraform-aws-jaws-static-site`: the root module, `modules/<name>/`, `scripts/check.sh`, commitlint, Release Please and terraform-docs. The two modules start from `jaws-static-site`'s `site-bucket` and `static-site` as references, copied and changed, never sourced across families. Plan 04 adds the sign-in modules, the root module and the example, and the two plans release together as 0.1.0.

**Tech Stack:** Terraform `>= 1.11`, AWS provider `~> 6.0`; `terraform test` with mock providers; tflint; terraform-docs; Node 24 for commitlint.

**Spec:** [docs/superpowers/specs/2026-12-01-private-sites-design.md](../specs/2026-12-01-private-sites-design.md): "What the foundation builds", "Serving a mirror", "Listing a folder", and "What a request goes through" (the response headers).

## Global Constraints

- **The repository:** `Jaws-Platform/terraform-aws-jaws-private-site`, public (the Registry publishes only public repositories), cloned at `/Users/jimmywallace/JWall-Engineering/Projects/JAWS/terraform-aws-jaws-private-site`.
- **The tooling comes from `terraform-aws-jaws-static-site` at `origin/main`,** with every `jaws-static-site` name replaced. Its rules hold here too (its AGENTS.md):
  - modules never configure a provider and never take a tag map;
  - every resource gets `Component = "<module name>"`, and `Name` where it has one;
  - no organisation's names, with examples using `acme` and `example.com`;
  - usage snippets pin with `# x-release-please-version`.
- **Everything runs in `us-east-1`.** Each module fails its plan elsewhere, with a precondition like `static-site`'s.
- **The first commit is pushed to `main` as the initial scaffold,** as every family's was, with the owner's go-ahead. After it, every change is a pull request.
- **Commits:** one line of at most 100 characters, with a scope from this repository's `SCOPES`, ending with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **No cloud calls.** Tests use mock providers. Nothing runs `terraform apply`.
- **The merges, the release, the Registry and the repository settings are the owner's.**

## Review Focus

1. **A reader outside the site's distribution.** Any principal other than the admins and the named distributions is denied `GetObject` on the site's bucket, even with `s3:*` in IAM. Test: `site-bucket`'s `reads_are_fenced`. (Task 2)
2. **A mirror path that falls through.** A path under `/files/<mirror>/` but outside every granted folder matches no mirror behavior, and goes to the default behavior and the site's 404. Test: `distribution`'s `only_granted_folders_route_to_a_mirror`. (Task 3)
3. **A behavior without the sign-in.** Every behavior, the default and each ordered one, has the edge function on viewer request, and none has a CloudFront Function. Test: `every_behavior_is_signed_in`. (Task 3)
4. **A cached sensitive response.** Every behavior uses the private response headers policy, and mirror behaviors use `CachingDisabled`. Test: `private_headers_everywhere`. (Task 3)
5. **The behavior quota.** More than 24 granted folders in total (CloudFront's default is 25 behaviors, one of them the default) fails the plan with a message naming the quota. Test: `rejects_too_many_folders`. (Task 3)

---

### Task 1: The repository

**Files:** every tooling file of `terraform-aws-jaws-static-site` outside `modules/`, `examples/` and `tests/`:
- `.github/` (CODEOWNERS, issue templates, dependabot, pull request template, `ci.yml`, `release-please.yml`);
- `.gitignore`, `.pre-commit-config.yaml`, `.terraform-docs.yml` and `.tflint.hcl`;
- `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `LICENSE` and `README.md`;
- `commitlint.config.mjs`, `package.json`, `package-lock.json`, `release-please-config.json`, `.release-please-manifest.json`, `version.txt` and `CHANGELOG.md`;
- `scripts/`, `tools/commitlint/` and `tests/commitlint/`;
- the root `main.tf`, `variables.tf`, `outputs.tf` and `versions.tf`.

- [ ] **Step 1: Create the repository,** with the owner's go-ahead: `gh repo create Jaws-Platform/terraform-aws-jaws-private-site --public --description "Terraform modules for private static sites behind a sign-in, for Jaws"`, then clone it to the path above.
- [ ] **Step 2: Copy the tooling** and replace `terraform-aws-jaws-static-site` and `jaws-static-site` everywhere they occur. Then:
  - **`SCOPES`:** `site-bucket`, `distribution`, `user-pool`, `sign-in-function`, `examples`, `repo`, `deps`, `release`, with descriptions in `static-site`'s form. `CONTRIBUTING.md`'s Scopes table matches, in the same order.
  - **`version.txt`** is `0.0.0`, the manifest is `{ ".": "0.0.0" }`, and `CHANGELOG.md` is its header alone. `release-please-config.json` keeps `initial-version: 0.1.0`.
  - **`README.md`:**
    - what the family is: a private static site behind a Cognito sign-in checked at the edge, with folders of other buckets served beside it;
    - the four modules, in one table;
    - that the root module is one private site, added by plan 04;
    - the same badges and layout as `jaws-static-site`.
  - **The root module** is a `versions.tf` only, until plan 04. Its README says so.
  - **`AGENTS.md`** gains one rule: `modules/sign-in-function/function/` is JavaScript with no dependencies, tested by `node --test`.
- [ ] **Step 3: Run the checks**

Run: `npm ci && npm test && scripts/check.sh`
Expected: the commitlint tests pass, including `scopes.test.mjs` against the new table, and `All checks passed.`

- [ ] **Step 4: Commit and push the scaffold,** with the owner's go-ahead.

```bash
git add -A
git commit -m "chore(repo): scaffold the jaws-private-site module family" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push origin main
```

- [ ] **Step 5: Hand to the owner:** the release bot's secrets for this repository, as `jaws-static-site` has them, and `scripts/apply-repo-settings.sh` once CI has run on `main`.

---

### Task 2: `site-bucket`

**Files:**
- Create: `modules/site-bucket/{main.tf,variables.tf,outputs.tf,versions.tf,README.md}`, `modules/site-bucket/examples/basic/`, `modules/site-bucket/tests/site_bucket.tftest.hcl`

**Interfaces:**
- Inputs:
  - `name_root` and `project`: kebab-case. The bucket is `<name_root>-<project>`, at most 63 characters.
  - `admin_principal_arns` (`list(string)`, at least one): may do anything.
  - `writer_principal_arns` (`list(string)`, at least one): may write `prod/` (the site's sync role).
  - `reader_distribution_arns` (`list(string)`, at least one): may read `prod/` through CloudFront.
  - Each principal ARN is a full IAM or STS ARN without wildcards. Each distribution ARN matches `^arn:aws:cloudfront::[0-9]{12}:distribution/[A-Z0-9]+$`.
- Outputs: `name`, `arn` and `regional_domain_name`. Task 3 and plan 04's root module consume them.
- The bucket: versioned, SSE-S3 with a bucket key, all public access blocked, `BucketOwnerEnforced`, and noncurrent versions expiring after 30 days, as `jaws-static-site`'s `site-bucket`.

- [ ] **Step 1: Write the failing tests:**
  - `run "bucket_name_and_tags"`: `acme-internal`, `Component = "site-bucket"`.
  - `run "hardening"`: versioning, encryption, the public access block and ownership, as `jaws-static-site`'s `site-bucket` asserts them.
  - `run "policy"`: the statements, in order:
    - `DenyInsecureTransport`;
    - `AllowDistributionsRead`: `Allow`, `Principal = { Service = "cloudfront.amazonaws.com" }`, `s3:GetObject` on `<arn>/prod/*`, `Condition = { StringEquals = { "AWS:SourceArn" = <reader_distribution_arns> } }`;
    - `DenyReadsToOthers`: `Deny`, `Principal = "*"`, `["s3:GetObject", "s3:GetObjectVersion"]` on `<arn>/*`, `Condition = { ArnNotEquals = { "aws:PrincipalArn" = <admins> }, ArnNotEqualsIfExists = { "aws:SourceArn" = <reader_distribution_arns> } }`;
    - `DenyWritesOutsideProd` and `DenyWritesToProd`: `site-bucket`'s two write fences, with `prod/` as the one prefix and `writer_principal_arns` as its writers;
    - `DenyUnmanagedConfiguration`, as `site-bucket`'s.
  - `run "reads_are_fenced"`: `DenyReadsToOthers` exists, and no `Allow` names a principal other than the CloudFront service.
  - `run "rejects_no_admins"`, `run "rejects_no_writers"`, `run "rejects_no_readers"`, `run "rejects_a_wildcard_principal"` and `run "rejects_a_wildcard_distribution"`.
  - `run "refuses_other_regions"`.
- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/site-bucket && terraform init -backend=false >/dev/null && terraform test)`
Expected: FAIL. The module is empty.

- [ ] **Step 3: Write the module.** Policies are `jsonencode`d locals, as `site-bucket`'s comment explains. The README explains:
  - why reads are fenced here and not in a public site's bucket;
  - why the fence uses `ArnNotEqualsIfExists` on `aws:SourceArn`: an IAM principal's request carries none, so it is denied unless it is an admin;
  - the 20 KB policy precondition, kept.
- [ ] **Step 4: Regenerate the README and run the checks**

Run: `terraform-docs --config .terraform-docs.yml modules/site-bucket && scripts/check.sh modules/site-bucket`
Expected: `All checks passed.`

- [ ] **Step 5: Commit, on branch `feat/site-bucket`, and open its pull request** with the owner's go-ahead.

```bash
git add modules/site-bucket
git commit -m "feat(site-bucket): add a private site's bucket that only its distribution reads" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: `distribution`

**Files:**
- Create: `modules/distribution/{main.tf,variables.tf,outputs.tf,versions.tf,README.md}`, `modules/distribution/examples/basic/`, `modules/distribution/tests/distribution.tftest.hcl`

**Interfaces:**
- Inputs:
  - `bucket_name` and `bucket_regional_domain_name`: `site-bucket`'s outputs. The site is served from `/prod`.
  - `domain_name` and `zone_id`: validated as `static-site`'s.
  - `viewer_request_lambda_arn` (required): a published version in `us-east-1`, matching `^arn:aws:lambda:us-east-1:[0-9]{12}:function:[A-Za-z0-9_-]{1,64}:[0-9]+$`. An unqualified ARN and `$LATEST` are refused.
  - `mirrors`: `map(object({ bucket_regional_domain_name = string, folders = list(string) }))`, default `{}`, keyed by the mirror's project key. Keys are kebab-case. Each folder is a key prefix ending in `/`, not the root, with no `..` segment, and no two of one mirror overlap.
- Outputs:
  - `distribution_id`, `distribution_arn` and `url`, as `static-site`'s.
  - `mirror_path_prefixes`: `map(string)`, mirror key to `/files/<key>/`. Plan 04's function config uses the same rule.
- Path patterns: `/files/<key>/<folder>*`, one ordered cache behavior per mirror and folder, sorted by pattern so the plan is stable.

**The distribution:**
- `static-site`'s settings: HTTPS redirect, TLSv1.2_2021, HTTP/2 and 3, `PriceClass_100`, IPv6, `index.html` as the default root object, and 403 and 404 mapped to `/404.html` with status 404.
- **The default behavior:** the site's origin with its OAC, `Managed-CachingOptimized`, and the private headers policy.
- **Each mirror behavior:** its mirror's origin, with an OAC of its own named `<bucket_name>-<key>` (at most 64 characters, by precondition), and no origin path. It uses `Managed-CachingDisabled`, the private headers policy, and a listing origin request policy.
- **Every behavior:** allows `GET`, `HEAD` and `OPTIONS`, and has `lambda_function_association { event_type = "viewer-request", lambda_arn = var.viewer_request_lambda_arn, include_body = false }`.
- **The listing origin request policy,** `<bucket_name>-listing`, created only with at least one mirror: query strings `list-type`, `prefix`, `delimiter` and `continuation-token`, with no headers and no cookies.
- **The private response headers policy,** `<bucket_name>-private`:
  - Its security headers are the values of `Managed-SecurityHeadersPolicy`, copied from AWS's documentation and pinned by the test.
  - Its custom headers, both with `override = true`, are `Cache-Control: private, no-store` and `X-Robots-Tag: noindex`.
- **The certificate, its validation records and the A and AAAA alias records,** as `static-site`'s.

- [ ] **Step 1: Write the failing tests**, with mocks like `static-site`'s plus the two cache policy data sources. The variables are `acme-internal`, `internal.example.com`, a version ARN `...:function:acme-internal-sign-in:3`, and one mirror, `paperwork`, with `["documents/formation/", "documents/compliance/"]`:
  - `run "certificate_and_records"`: as `static-site`'s, with `Component = "distribution"`.
  - `run "every_behavior_is_signed_in"`: the default behavior and both ordered behaviors each have exactly one `lambda_function_association`, with the ARN and `include_body = false`. No behavior has a `function_association`, and the module has no `aws_cloudfront_function`.
  - `run "mirror_behaviors"`: the ordered behaviors' patterns are `["/files/paperwork/documents/compliance/*", "/files/paperwork/documents/formation/*"]`. Each targets `s3-mirror-paperwork`, uses the `CachingDisabled` policy and the listing policy, and the origin has no origin path.
  - `run "only_granted_folders_route_to_a_mirror"`: no ordered behavior's pattern is `/files/*`, `/files/paperwork/*` or anything else wider than a folder.
  - `run "private_headers_everywhere"`: every behavior's `response_headers_policy_id` is the private policy's. Its custom headers are exactly the two above, with `override = true`.
  - `run "listing_policy"`: the query string whitelist is exactly the four names.
  - `run "no_mirrors"`: with `mirrors = {}`, there are no ordered behaviors, no listing policy and one origin.
  - `run "rejects_an_unqualified_lambda"`, `run "rejects_latest"` and `run "rejects_another_region"`.
  - `run "rejects_a_root_folder"`, `run "rejects_overlapping_folders"` and `run "rejects_a_bad_mirror_key"`.
  - `run "rejects_too_many_folders"`: 25 folders across mirrors fail with `A distribution has at most 25 cache behaviors by default: one for the site and 24 for mirror folders.`
  - `run "refuses_other_regions"`.
- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/distribution && terraform init -backend=false >/dev/null && terraform test)`
Expected: FAIL. The module is empty.

- [ ] **Step 3: Write the module.** The README says:
  - why there is no CloudFront Function: a behavior can't have one beside a Lambda@Edge viewer-request function, so the edge function does the index rewrite;
  - that the edge function must strip `/files/<key>/` from mirror paths;
  - that listing goes through the bucket's root, which is what the origin request policy is for.
- [ ] **Step 4: Regenerate the README and run the checks**

Run: `terraform-docs --config .terraform-docs.yml modules/distribution && scripts/check.sh modules/distribution`
Expected: `All checks passed.`

- [ ] **Step 5: Commit, on branch `feat/distribution`, and open its pull request** with the owner's go-ahead.

```bash
git add modules/distribution
git commit -m "feat(distribution): serve a private site and mirror folders behind a lambda@edge viewer function" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Review

- [ ] **Step 1: Review each pull request** with a fresh reviewer, against this plan's Review Focus and the spec.
- [ ] **Step 2: Hand to the owner:** the two merges. The release waits for plan 04.
