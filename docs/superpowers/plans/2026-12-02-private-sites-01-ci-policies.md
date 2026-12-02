# Private Site CI Policies Implementation Plan (01)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add three catalog policies to `terraform-aws-jaws-ci`, and release it as 0.12.0:
- `private-site/deploy`, of the `sync` class, which `ci-sync-role` accepts;
- `private-site/read`, for the platform's plan role;
- `private-site/manage`, for the platform's apply role.

**Architecture:** each policy is a folder under `modules/ci-policies/private-site/`, built like `mirror/sync`: a `jsonencode`d document in a local, one `aws_iam_policy`, inputs validated in the folder. The catalog gains three entries and a `private_site` section in `policy_inputs`. `ci-sync-role` widens its allow-list by one name.

**Tech Stack:** Terraform `terraform test` with mock providers; `scripts/check.sh`; terraform-docs.

**Spec:** [docs/superpowers/specs/2026-12-01-private-sites-design.md](../specs/2026-12-01-private-sites-design.md), "Who can do what".

## Global Constraints

- **Repo:** `/Users/jimmywallace/JWall-Engineering/Projects/JAWS/terraform-aws-jaws-ci`. Its checkout is on an older branch. Work in a new worktree, `../terraform-aws-jaws-ci-private-sites`, on branch `feat/private-site-policies` from `origin/main` (0.11.0).
- **Only `modules/ci-policies/` and `modules/ci-sync-role/` change,** with their READMEs.
- **No existing role's policies change.** Every existing test passes unchanged.
- **Region and account.** Lambda@Edge, CloudFront's certificates and the platform's user pool live in `us-east-1`. ARNs name that region and the caller's account, from `data "aws_caller_identity"`.
- **Conventions (AGENTS.md):**
  - never push to `main`;
  - one-line commits of at most 100 characters, scoped `ci-policies`, ending with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - no cloud calls;
  - READMEs regenerated with terraform-docs;
  - the merge and the release are the owner's.

## Review Focus

1. **A pull request reaching a deploy grant.** `ci-plan-role` and `ci-preview-role` refuse `private-site/deploy`, through the catalog's class check. (Task 1)
2. **Listing outside `prod/`.** `private-site/deploy`'s `s3:ListBucket` carries an `s3:prefix` condition of `prod/*`, and its writes stop at `prod/*`. (Task 1)
3. **An invalidation on another site.** `private-site/deploy` names one distribution's exact ARN, and a wildcard ARN is refused. (Task 1)
4. **A wildcard grant in `private-site/manage`.** No action is `*` or `<service>:*`, `iam:PassRole` reaches only `<name_root>-*-sign-in` roles passed to Lambda, and Lambda actions reach only `<name_root>-*` functions. (Task 2)
5. **A write in `private-site/read`.** Every action in it is a `Get`, `List` or `Describe`. (Task 2)

---

### Task 1: `private-site/deploy`, accepted by `ci-sync-role`

**Files:**
- Create: `modules/ci-policies/private-site/deploy/{main.tf,variables.tf,outputs.tf,versions.tf,README.md}`, with the same layout and outputs as `mirror/sync`
- Create: `modules/ci-policies/private-site/deploy/tests/private_site_deploy.tftest.hcl`
- Modify: `modules/ci-policies/main.tf` (catalog entry `"private-site/deploy" = "sync"`, `local.private_site`, `module "private_site_deploy"`)
- Modify: `modules/ci-policies/variables.tf` (`policies` description; `policy_inputs.private_site`; a validation)
- Modify: `modules/ci-policies/tests/ci_policies.tftest.hcl`
- Modify: `modules/ci-sync-role/variables.tf` (`policies` allow-list and description), `modules/ci-sync-role/tests/ci_sync_role.tftest.hcl`

**Interfaces:**
- Produces:
  - `policy_inputs.private_site = optional(object({ bucket_name = optional(string), distribution_arn = optional(string), managed_by = optional(string) }))`. `deploy` needs `bucket_name` and `distribution_arn`; Task 2's policies need `managed_by`.
  - `ci-sync-role` accepts `private-site/deploy`. Plan 05 builds a private site's `<name_root>-<project>-ci-sync` with `policies = ["private-site/deploy", "ecr/pull"]` and `policy_inputs = { private_site = { bucket_name, distribution_arn }, ecr = {...} }`.
- The folder's inputs:
  - `name`, `name_root` and `project`, as `mirror/sync`'s.
  - `bucket_name`, which must equal `<name_root>-<project>`.
  - `distribution_arn`, which must match `^arn:aws:cloudfront::[0-9]{12}:distribution/[A-Z0-9]+$`.

- [ ] **Step 1: Write the failing tests** in `private_site_deploy.tftest.hcl`:
  - `run "statements"`: the document has exactly these three statements, in this order:
    - `ListSiteBucket`: `s3:ListBucket` on `arn:aws:s3:::acme-internal`, with `Condition = { StringLike = { "s3:prefix" = ["prod/*"] } }`.
    - `WriteSiteObjects`: `["s3:PutObject", "s3:DeleteObject"]` on `["arn:aws:s3:::acme-internal/prod/*"]`.
    - `InvalidateSite`: `cloudfront:CreateInvalidation` on `["arn:aws:cloudfront::123456789012:distribution/E1234567890ABC"]`.
  - `run "rejects_another_bucket"`: `bucket_name = "acme-other"` fails `var.bucket_name`.
  - `run "rejects_a_wildcard_distribution"`: `distribution_arn = "arn:aws:cloudfront::123456789012:distribution/*"` fails `var.distribution_arn`.

  In `ci_policies.tftest.hcl`, beside the `mirror/sync` cases:
  - `private-site/deploy` with `role = "sync"` plans;
  - with `role = "plan"` or `"apply"`, it fails the class check;
  - without `policy_inputs.private_site.distribution_arn`, it fails with `private-site/deploy requires policy_inputs.private_site.bucket_name and distribution_arn.`

  In `ci_sync_role.tftest.hcl`:
  - `["private-site/deploy", "ecr/pull"]` plans;
  - `["private-site/manage"]` fails `var.policies`.

- [ ] **Step 2: Run them to see them fail**

Run: `(cd modules/ci-policies/private-site/deploy && terraform init -backend=false >/dev/null && terraform test); (cd modules/ci-policies && terraform init -backend=false >/dev/null && terraform test); (cd modules/ci-sync-role && terraform init -backend=false >/dev/null && terraform test)`
Expected: the new runs FAIL. The folder doesn't exist yet, and the catalog and the role don't know the name.

- [ ] **Step 3: Build the folder, the catalog entry and the role's allow-list**
  - **The folder:** follow `mirror/sync`. The policy description is `CI policy private-site/deploy: list and write the project's private site under prod/, and invalidate its distribution`. The comment above the document says what the role can't do: read an object, delete a version, or change the distribution, the function or any policy.
  - **The catalog** (`ci-policies`):
    - `"private-site/deploy" = "sync"`.
    - `local.private_site = var.policy_inputs.private_site`.
    - The module block passes `bucket_name` and `distribution_arn`.
    - The `allowed_classes` comment on `sync` gains "or deploy that project's private site under `prod/` (`private-site/deploy`)".
  - **`ci-sync-role`:** `policies`' allow-list becomes `["mirror/sync", "private-site/deploy", "ecr/pull", "ecr-public/pull"]`, in the condition, the message and the description.

- [ ] **Step 4: Regenerate the READMEs and run the checks**

Run: `for m in modules/ci-policies/private-site/deploy modules/ci-policies modules/ci-sync-role; do terraform-docs --config .terraform-docs.yml $m; done && scripts/check.sh`
Expected: `All checks passed.`

- [ ] **Step 5: Commit**

```bash
git add modules/ci-policies modules/ci-sync-role
git commit -m "feat(ci-policies): add private-site/deploy for the sync role" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

`ci-sync-role`'s change is one line of allow-list in the same commit: the catalog's class makes it meaningful, and the two can't be reviewed apart.

---

### Task 2: `private-site/read` and `private-site/manage`

**Files:**
- Create: `modules/ci-policies/private-site/read/` and `modules/ci-policies/private-site/manage/`, each with the folder layout and a test file (`private_site_read.tftest.hcl`, `private_site_manage.tftest.hcl`)
- Modify: `modules/ci-policies/main.tf` (catalog entries `"private-site/read" = "read"` and `"private-site/manage" = "write"`, two module blocks), `variables.tf` (description, a validation), `tests/ci_policies.tftest.hcl`

**Interfaces:**
- Consumes: `policy_inputs.private_site.managed_by` (Task 1's shape).
- Produces: plan 05 attaches `private-site/read` to the foundation's plan role and `private-site/manage` to its apply role, with `managed_by = context.managed_by`.
- The folders' inputs:
  - `name` and `name_root`.
  - `managed_by`, matching `^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$`. It is the `ManagedBy` tag every resource the foundation creates carries.

**What `manage` must let the foundation build.** Derive each action list from what the AWS provider calls for these resources:
- `aws_cloudfront_distribution`, `aws_cloudfront_origin_access_control`, `aws_cloudfront_response_headers_policy`, `aws_cloudfront_origin_request_policy`, and the cache policy data source;
- `aws_acm_certificate` and its validation;
- `aws_lambda_function` with `publish = true`, as Lambda@Edge, so with replication;
- `aws_cognito_user_pool`, `aws_cognito_user_pool_domain` (a custom domain), `aws_cognito_user_pool_client`, `aws_cognito_managed_login_branding`, `aws_cognito_user`, `aws_cognito_user_group` and `aws_cognito_user_in_group`.

**Scoping** (Sids fixed; actions within each are the builder's):

| Sid | Resource | Condition |
|---|---|---|
| `CreateTaggedDistributions` | `arn:aws:cloudfront::<account>:distribution/*` | `aws:RequestTag/ManagedBy` = `managed_by` |
| `ManageTaggedDistributions` | the same | `aws:ResourceTag/ManagedBy` = `managed_by` |
| `ManageCloudFrontConfiguration` | `*`: origin access controls, response headers and origin request policies, which take no tag. The README says so. | none |
| `RequestTaggedCertificates` | `*` | `aws:RequestTag/ManagedBy` |
| `ManageTaggedCertificates` | `arn:aws:acm:us-east-1:<account>:certificate/*` | `aws:ResourceTag/ManagedBy` |
| `ManageSignInFunctions` | `arn:aws:lambda:us-east-1:<account>:function:<name_root>-*` and the same with `:*` (its versions) | none |
| `PassSignInRoles` | `arn:aws:iam::<account>:role/<name_root>-*-sign-in` | `iam:PassedToService` = `lambda.amazonaws.com` |
| `CreateTaggedUserPools` | `*` | `aws:RequestTag/ManagedBy` |
| `ManageTaggedUserPools` | `arn:aws:cognito-idp:us-east-1:<account>:userpool/*` | `aws:ResourceTag/ManagedBy` |
| `ManageUserPoolDomains` | whatever the custom-domain calls require, read from AWS's docs for `CreateUserPoolDomain`, and nothing wider | the README names what it can't scope |

`read` holds the `Get`, `List` and `Describe` actions the plan role's refresh of the same resources needs, with the same resources. It needs no tag conditions.

- [ ] **Step 1: Write the failing tests**
  - In `private_site_manage.tftest.hcl`:
    - `run "no_wildcard_actions"`: no action across all statements equals `*` or ends in `:*`.
    - `run "pass_role_is_narrow"`: exactly one statement holds `iam:PassRole`. It is `PassSignInRoles`, with the resource and condition above. No statement holds any other `iam:` action.
    - `run "lambda_is_name_scoped"`: every resource of every statement holding a `lambda:` action starts with `arn:aws:lambda:us-east-1:123456789012:function:acme-`.
    - `run "distributions_and_pools_are_tag_scoped"`: `CreateTaggedDistributions`, `ManageTaggedDistributions`, `RequestTaggedCertificates`, `ManageTaggedCertificates`, `CreateTaggedUserPools` and `ManageTaggedUserPools` each carry their `ManagedBy` condition with the value `JAWS`.
    - `run "rejects_a_bad_managed_by"`: `managed_by = "jaws platform"` fails.
  - In `private_site_read.tftest.hcl`:
    - `run "read_only"`: every action matches `^[a-z0-9-]+:(Get|List|Describe)`.
  - In `ci_policies.tftest.hcl`:
    - `private-site/read` plans for `role = "plan"`, and `private-site/manage` for `role = "apply"`;
    - `private-site/manage` with `role = "plan"` fails the class check;
    - either without `managed_by` fails with `private-site/read and private-site/manage require policy_inputs.private_site.managed_by.`

- [ ] **Step 2: Run them to see them fail**

Run: the three `terraform test` commands of Task 1, plus the two new folders.
Expected: the new runs FAIL.

- [ ] **Step 3: Write the two documents and their catalog entries.** The descriptions:
  - `CI policy private-site/read: read the platform's private sites, sign-in functions and user pool`
  - `CI policy private-site/manage: manage the platform's private sites, sign-in functions and user pool`

- [ ] **Step 4: Regenerate the READMEs and run the checks**

Run: `for m in modules/ci-policies/private-site/read modules/ci-policies/private-site/manage modules/ci-policies; do terraform-docs --config .terraform-docs.yml $m; done && scripts/check.sh`
Expected: `All checks passed.`

- [ ] **Step 5: Commit**

```bash
git add modules/ci-policies
git commit -m "feat(ci-policies): add private-site/read and private-site/manage for the platform's roles" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Review and the pull request

- [ ] **Step 1: Review the branch** with a fresh reviewer, against this plan's Review Focus and the spec's "Who can do what".
- [ ] **Step 2: Run `scripts/check.sh`.** Expected: `All checks passed.`
- [ ] **Step 3: Open the pull request,** with the owner's go-ahead to push. Title: `feat(ci-policies): add the private-site policies`. Body: the repository's pull request template, every section filled in, naming what `private-site/manage` can't scope.
- [ ] **Step 4: Hand to the owner:** the merge, then the Release Please pull request, which cuts 0.12.0. Record the release in the roadmap's Status column.
