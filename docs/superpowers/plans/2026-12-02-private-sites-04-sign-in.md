# The Sign-In, the Root Module and 0.1.0 Implementation Plan (04)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish `jaws-private-site` and release it as 0.1.0, with:
- `user-pool`: the platform's Cognito pool, its sign-in domain, its users and groups;
- `sign-in-function`: one site's edge function, its role and its app client;
- the root module: one private site;
- an example that composes the pool and a site.

**Architecture:**
- **The function** is plain Node.js with no dependencies. It verifies RS256 with `node:crypto` and fetches with the global `fetch`.
- **Its logic** is a pure `createHandler({ config, fetch, now, log })`, unit-tested with `node --test`. `index.mjs` only wires the real config and globals.
- **Terraform** packages the source, plus a `config.json` it renders, with `hashicorp/archive`, and publishes a version.

**Tech Stack:** Node.js 22 on Lambda (`nodejs22.x`) and Node 24 in CI; `node --test`; Terraform with the AWS provider `~> 6.0` and the archive provider `~> 2.0`; `terraform test` with mock providers.

**Spec:** [docs/superpowers/specs/2026-12-01-private-sites-design.md](../specs/2026-12-01-private-sites-design.md): "What a request goes through", "Listing a folder", "What the foundation builds" and "Monitoring and cost".

## Global Constraints

- **The repository** is `terraform-aws-jaws-private-site` (plan 03), with plan 03's pull requests merged. Each task's work is on its own branch, from `main`.
- **Everything runs in `us-east-1`,** with a precondition as in plan 03.
- **Names:**
  - The cookies are `__Host-jaws-id`, `__Host-jaws-refresh` and `__Host-jaws-signin`. Each is `HttpOnly; Secure; SameSite=Lax; Path=/`, with no `Domain`.
  - The paths are `/_auth/callback` and `/_auth/sign-out`.
- **Lengths:** the ID and access tokens last 60 minutes and the refresh token 12 hours. The session cookies have `Max-Age=43200`, and the sign-in cookie `Max-Age=600`.
- **The function never logs** a cookie, a token, a code, a state, a verifier or an email. It logs one JSON line per decision: `{ outcome, path }`.
- **Conventions:** as in plan 03.

## Review Focus

1. **An open redirect after sign-in.** A carried path of `//evil.example/x`, `/\evil.example`, `https://evil.example` or a value without a leading `/` redirects to `/`. Test: `callback_refuses_off_site_paths`. (Task 2)
2. **A token from another site.** A valid token from the same pool, with another `aud` or without the site's group, redirects to sign in. Tests: `rejects_another_client` and `rejects_another_group`. (Task 2)
3. **A forged or downgraded token.** `alg: none`, `HS256`, an unknown `kid`, a bad signature, or the wrong `iss` or `token_use` each redirect to sign in, and an unknown `kid` refetches the JWKS once. Test: `rejects_forged_tokens`. (Task 2)
4. **A listing that escapes its folder.** A listing request carries only the granted folder as `prefix`, whatever the viewer's query says, and drops every query parameter but `continuation-token`. Test: `listing_ignores_viewer_prefix`. (Task 2)
5. **A secret in the logs.** Across every handler test, nothing passed to `log` contains a cookie value, a token or a code. Test: `logs_hold_no_secrets`. (Task 2)

---

### Task 1: `user-pool`

**Files:**
- Create: `modules/user-pool/{main.tf,variables.tf,outputs.tf,versions.tf,README.md}`, `modules/user-pool/examples/basic/`, `modules/user-pool/tests/user_pool.tftest.hcl`

**Interfaces:**
- Inputs:
  - `name`: kebab-case, the pool's name.
  - `domain_name`: the sign-in FQDN, for example `sign-in.example.com`.
  - `zone_id`.
  - `users`: `map(object({ email = string }))`, keyed by user name (1-128 characters of `A-Z a-z 0-9 + = , . @ _ -`), with at least one user and no two emails the same.
  - `groups`: `map(list(string))`, group name (kebab-case) to member user names, each of them a key of `users`.
- Outputs:
  - `user_pool_id` and `user_pool_arn`;
  - `issuer`, which is `https://cognito-idp.us-east-1.amazonaws.com/<id>`;
  - `sign_in_domain`, which is `domain_name`;
  - `group_names`.
- **The pool:**
  - `user_pool_tier = "ESSENTIALS"` and `deletion_protection = "ACTIVE"`, with `prevent_destroy`.
  - `admin_create_user_config { allow_admin_create_user_only = true }`.
  - `mfa_configuration = "ON"`, with software-token MFA enabled.
  - `sign_in_policy { allowed_first_auth_factors = ["PASSWORD", "WEB_AUTHN"] }`.
  - `web_authn_configuration { relying_party_id = var.domain_name, user_verification = "required" }`.
  - Account recovery by verified email only. Usernames are not case sensitive.
- **The domain:** `aws_cognito_user_pool_domain` with `managed_login_version = 2` and its own DNS-validated certificate. A and AAAA alias records point to the domain's CloudFront distribution.
- **Users:** each `aws_cognito_user` has `email` and `email_verified = "true"`, and `desired_delivery_mediums = ["EMAIL"]`, so Cognito sends the invitation.
- **Groups:** an `aws_cognito_user_group` per group, and an `aws_cognito_user_in_group` per member.

- [ ] **Step 1: Read AWS's Cognito documentation on passkeys with required MFA and on a custom domain's relying party ID,** and record what it says in the module's README.
  - If Cognito refuses `WEB_AUTHN` as a first factor while MFA is `ON`, keep MFA `ON` and drop `WEB_AUTHN`. Goal 7 puts MFA first.
  - Then amend the spec's "Not yet proven" in the jaws repository with what was found.
- [ ] **Step 2: Write the failing tests:**
  - `run "pool_is_locked_down"`: the pool settings above, each asserted.
  - `run "domain_and_records"`: the domain, its certificate's validation, and the two alias records.
  - `run "users_and_groups"`: two users and one group with one member give two users, one group and one membership.
  - `run "rejects_an_unknown_member"`, `run "rejects_duplicate_emails"`, `run "rejects_no_users"` and `run "rejects_a_bad_user_name"`.
  - `run "refuses_other_regions"`.
- [ ] **Step 3: Run them to see them fail**

Run: `(cd modules/user-pool && terraform init -backend=false >/dev/null && terraform test)`
Expected: FAIL.

- [ ] **Step 4: Write the module and its README.** The README covers:
  - that the domain can't change without users registering their passkeys again;
  - that a custom domain needs an A record at its parent domain;
  - how to end a session at once, with `aws cognito-idp admin-user-global-sign-out`.
- [ ] **Step 5: Run the checks.** Run: `terraform-docs --config .terraform-docs.yml modules/user-pool && scripts/check.sh modules/user-pool`. Expected: `All checks passed.`
- [ ] **Step 6: Commit and open the pull request** with the owner's go-ahead: `feat(user-pool): add the platform's cognito pool with its sign-in domain, users and groups`.

---

### Task 2: The edge function's code

**Files:**
- Create in `modules/sign-in-function/function/`:
  - `index.mjs`: reads `./config.json` at load and exports `handler`;
  - `handler.mjs`: `createHandler`;
  - `jwt.mjs`: the JWKS cache and `verifyIdToken`;
  - `cookies.mjs`: `parseCookies` and `setCookie`;
  - `pkce.mjs`: `createVerifier` and `challengeFor`;
  - `paths.mjs`: `safeRedirectPath` and `rewrite`;
  - a `*.test.mjs` file for each of the last five.
- Modify: `package.json`. `test` becomes `node --test "tools/**/*.test.mjs" "modules/sign-in-function/function/*.test.mjs" && bash scripts/test-commitlint.sh`.
- Modify: `.github/workflows/ci.yml`, adding a job `sign-in-function` that runs `node --test modules/sign-in-function/function/` on Node 24; and `scripts/apply-repo-settings.sh`, adding that check to the ruleset's required checks.

**Interfaces:**
- `config` (written by Task 3 as `config.json`): `{ region, userPoolId, clientId, issuer, signInDomain, siteDomain, group, mirrors }`. `mirrors` is `{ "<key>": ["<folder>/", ...] }`.
- `createHandler({ config, fetch, now, log }) => async (event) => request | response`:
  - `event` is a Lambda@Edge viewer-request event (`event.Records[0].cf.request`).
  - `now()` returns epoch seconds.
  - `log(object)` writes one line.
- `verifyIdToken(token, { issuer, clientId, group, now, getKey }) => Promise<claims | null>`. `getKey(kid)` returns a `KeyObject`, refetching the JWKS once on a miss.
- `safeRedirectPath(value) => string`: `value` if it starts with exactly one `/` and holds no `\`, else `/`.
- `rewrite(request, config) => request`:
  - **Under a granted folder:** `/files/<key>/<folder>…` becomes `/<folder>…`.
  - **A granted folder itself, ending in `/`:** `uri = "/"` and `querystring = "list-type=2&prefix=<folder, encoded>&delimiter=%2F"`, plus `&continuation-token=<value>` if the viewer sent one.
  - **Anything else:** the index rewrite of `static-site`'s function (`/x/` becomes `/x/index.html`, and `/x` without a `.` becomes `/x/index.html`).

**The handler's order** is the spec's "What a request goes through", steps 1 to 5:
- **The sign-in redirect** is a `302` to `https://<signInDomain>/oauth2/authorize`, with `response_type=code`, `client_id`, `redirect_uri=https://<siteDomain>/_auth/callback`, `scope=openid email`, `code_challenge`, `code_challenge_method=S256` and `state`.
  - `state` is base64url JSON, `{ "n": <nonce>, "p": <path and query> }`.
  - `__Host-jaws-signin` holds `<nonce>.<verifier>`.
- **The callback** checks `state.n` against the cookie, then posts form-encoded to `https://<signInDomain>/oauth2/token` with `grant_type=authorization_code`, `client_id`, `code`, `redirect_uri` and `code_verifier`.
  - Success sets both session cookies, clears `__Host-jaws-signin`, and redirects to `safeRedirectPath(state.p)`.
  - Any failure is a `400` with `content-type: text/plain` and the body `Sign-in failed. Go back to the site and try again.`
- **A refresh** posts `grant_type=refresh_token`, `client_id` and `refresh_token`. Success is a `302` to the same path and query, with the new `__Host-jaws-id`.
- **Sign-out** clears both session cookies with `Max-Age=0` and is a `302` to `https://<signInDomain>/logout?client_id=<id>&logout_uri=https%3A%2F%2F<siteDomain>%2F`.
- **A method other than `GET` or `HEAD`** without a valid session gets a `401` with no `location`.

- [ ] **Step 1: Write the failing tests.** Each test makes an RSA key pair with `node:crypto`, signs its own tokens, and passes a fake `fetch` that serves the JWKS and the token endpoint and records its calls. The handler tests, by name:
  - `redirects_without_a_session`: the location's host, path and every query parameter above, and the sign-in cookie's attributes.
  - `answers_401_to_a_post_without_a_session`.
  - `passes_a_valid_session`: `/docs/` comes back as a request for `/docs/index.html`.
  - `rejects_another_client` and `rejects_another_group`.
  - `rejects_an_expired_token_without_refresh`.
  - `rejects_forged_tokens`: one case each for `alg: none`, `HS256`, an unknown `kid` (the JWKS is fetched twice in total), a bad signature, the wrong `iss` and `token_use: access`.
  - `refreshes_an_expired_token`: the `302`'s location is the same path and query; there is one token-endpoint call with `grant_type=refresh_token`; the new cookie is set.
  - `a_failed_refresh_signs_in_again`.
  - `callback_signs_in`: the token-endpoint form holds `code_verifier`; both cookies are set with `Max-Age=43200`; the sign-in cookie is cleared; the location is the carried path.
  - `callback_rejects_a_state_mismatch`: `400`, the body above, and no token-endpoint call.
  - `callback_refuses_off_site_paths`: the four values in Review Focus 1.
  - `signs_out`.
  - `serves_a_mirror_file`: `/files/paperwork/documents/formation/a.pdf` becomes `/documents/formation/a.pdf` with an empty query.
  - `lists_a_granted_folder`: `/files/paperwork/documents/formation/` with `continuation-token=abc&evil=1` becomes `/` with `list-type=2&prefix=documents%2Fformation%2F&delimiter=%2F&continuation-token=abc`.
  - `listing_ignores_viewer_prefix`: `prefix=documents%2F` in the viewer's query doesn't reach the result.
  - `leaves_an_ungranted_folder_alone`: `/files/paperwork/documents/tax/x.pdf` isn't rewritten as a mirror path.
  - `fetches_the_jwks_once`: two valid requests make one JWKS fetch.
  - `logs_hold_no_secrets`.
- [ ] **Step 2: Run them to see them fail.** Run: `node --test modules/sign-in-function/function/`. Expected: FAIL, because the modules don't exist.
- [ ] **Step 3: Write the five modules and `index.mjs`.** `index.mjs` passes the global `fetch`, `() => Math.floor(Date.now() / 1000)` and `(o) => console.log(JSON.stringify(o))`.
- [ ] **Step 4: Run the tests.** Run: `npm test`. Expected: PASS, the commitlint tests included.
- [ ] **Step 5: Commit** on branch `feat/sign-in-function`: `feat(sign-in-function): add the edge function's sign-in, session and path handling`. It is opened as one pull request with Task 3.

---

### Task 3: `sign-in-function`

**Files:**
- Create: `modules/sign-in-function/{main.tf,variables.tf,outputs.tf,versions.tf,README.md}`, `modules/sign-in-function/examples/basic/`, `modules/sign-in-function/tests/sign_in_function.tftest.hcl`

**Interfaces:**
- Inputs:
  - `name`: kebab-case, at most 64 characters. It names the function, its role and the app client, for example `acme-internal-sign-in`.
  - `user_pool_id`, `issuer` and `sign_in_domain`: `user-pool`'s outputs.
  - `site_domain`: an FQDN.
  - `group`: kebab-case.
  - `mirrors`: `map(list(string))`, default `{}`. Its keys and folders follow `distribution`'s rules.
  - `id_token_minutes` (default `60`) and `refresh_token_hours` (default `12`).
- Outputs: `qualified_arn` (the published version), `client_id`, `function_name`, `role_arn`, and `config` (the rendered JSON, non-sensitive, for tests and debugging).
- **The client:**
  - `generate_secret = false`;
  - `allowed_oauth_flows = ["code"]`, with `allowed_oauth_flows_user_pool_client = true`;
  - `allowed_oauth_scopes = ["openid", "email"]` and `supported_identity_providers = ["COGNITO"]`;
  - `callback_urls = ["https://<site_domain>/_auth/callback"]` and `logout_urls = ["https://<site_domain>/"]`;
  - `explicit_auth_flows = ["ALLOW_USER_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]`;
  - the token lengths in minutes and hours;
  - `prevent_user_existence_errors = "ENABLED"` and `enable_token_revocation = true`.
- **Its branding:** `aws_cognito_managed_login_branding`, with `use_cognito_provided_values = true`.
- **The role,** `<name>`: trusted by `lambda.amazonaws.com` and `edgelambda.amazonaws.com`. Its one inline policy allows `logs:CreateLogGroup`, `logs:CreateLogStream` and `logs:PutLogEvents` on `arn:aws:logs:*:<account>:log-group:/aws/lambda/us-east-1.<name>:*`.
- **The package:** a `data "archive_file"`, with a `source` for each of the six `.mjs` files (tests excluded) and one for `config.json`, holding `jsonencode` of the config.
- **The function:** `runtime = "nodejs22.x"`, `handler = "index.handler"`, `architectures = ["x86_64"]`, `memory_size = 128`, `timeout = 5`, `publish = true`, and `source_code_hash` from the archive.

- [ ] **Step 1: Write the failing tests:**
  - `run "client_is_public_with_code_flow"`: every client setting above.
  - `run "role_trusts_edge_lambda"`.
  - `run "logs_only"`: the inline policy is exactly the one statement.
  - `run "function_settings"`.
  - `run "config"`: `jsondecode(output.config)` equals the expected object for one mirror.
  - `run "rejects_a_root_folder"` and `run "rejects_a_bad_group"`.
  - `run "refuses_other_regions"`.
- [ ] **Step 2: Run them to see them fail.** Run: `(cd modules/sign-in-function && terraform init -backend=false >/dev/null && terraform test)`. Expected: FAIL.
- [ ] **Step 3: Write the module and its README.** The README covers:
  - why there are no environment variables;
  - where the logs land;
  - that deleting the function waits on CloudFront's replicas.
- [ ] **Step 4: Run the checks.** Run: `terraform-docs --config .terraform-docs.yml modules/sign-in-function && scripts/check.sh modules/sign-in-function && npm test`. Expected: `All checks passed.` and PASS.
- [ ] **Step 5: Commit and open the pull request** with Task 2's commit, with the owner's go-ahead: `feat(sign-in-function): add the lambda@edge sign-in function and its app client`.

---

### Task 4: The root module and the example

**Files:**
- Modify: the root `main.tf`, `variables.tf`, `outputs.tf`, `versions.tf`, `README.md` and `tests/private_site.tftest.hcl`
- Create: `examples/complete/`: `user-pool` and one private site with one mirror

**Interfaces:**
- Inputs:
  - `name_root`, `project`, `domain_name` and `zone_id`;
  - `admin_principal_arns` and `writer_principal_arns`;
  - `user_pool = object({ id = string, issuer = string, sign_in_domain = string })`;
  - `group`;
  - `mirrors = map(object({ bucket_regional_domain_name = string, folders = list(string) }))`, default `{}`;
  - `id_token_minutes` and `refresh_token_hours`.
- It composes `site-bucket`, `sign-in-function` (`name = "<name_root>-<project>-sign-in"`) and `distribution`. `mirrors`' folders feed both the function and the distribution.
- Outputs:
  - `bucket_name`, `distribution_id`, `distribution_arn`, `url`, `client_id` and `function_qualified_arn`;
  - `mirror_readers`: `map(object({ distribution_arn = string, prefixes = list(string) }))`, one entry per mirror, exactly an entry of jaws-foundation's `private-bucket` `cloudfront_readers`.

- [ ] **Step 1: Write the failing tests:**
  - `run "composes_one_site"`: the bucket's readers are the distribution's ARN, and the distribution's Lambda ARN is the function's version.
  - `run "one_map_feeds_both"`: the function's config `mirrors` and the distribution's patterns come from the same folders.
  - `run "mirror_readers_output"`.
- [ ] **Step 2: Run them to see them fail.** Run: `terraform init -backend=false >/dev/null && terraform test`. Expected: FAIL.
- [ ] **Step 3: Write the root module, its README and the example.**
- [ ] **Step 4: Run every check.** Run: `scripts/check.sh && npm test`. Expected: `All checks passed.` and PASS.
- [ ] **Step 5: Commit and open the pull request** with the owner's go-ahead: `feat(examples): compose one private site in the root module, with a complete example`.

---

### Task 5: Review and the release

- [ ] **Step 1: Review each pull request** with a fresh reviewer, against this plan's Review Focus and the spec.
- [ ] **Step 2: Hand to the owner:**
  - the merges;
  - the Release Please pull request, which cuts 0.1.0;
  - publishing the repository on the Terraform Registry as `Jaws-Platform/jaws-private-site/aws`.

  Record the release in the roadmap's Status column. Plans 05 to 07 are written next.
