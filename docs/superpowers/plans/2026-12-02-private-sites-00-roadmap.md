# Private sites: plan series

**Spec:** [2026-12-01-private-sites-design.md](../specs/2026-12-01-private-sites-design.md)

**Issues:** the epic is Jaws-Platform/jaws#414, and plan 05 is Jaws-Platform/jaws#415.

The design spans five repositories, one of them new. It is built as a series of
plans, each of which produces working, tested software on its own and ends in a
release. Plans 05 to 07 are written once 01 to 04 are released, as the mirror's
plans 03 and 04 were: they consume the modules' final inputs and outputs. Plan 05
was written on 2026-12-02, after the overnight build, against the modules' final
interfaces. Its foundation tasks start once their releases are on the Registry.

| # | Plan | Repository | Depends on | Spec sections | Status |
|---|---|---|---|---|---|
| 01 | [CI policies](2026-12-02-private-sites-01-ci-policies.md): `private-site/deploy` for `ci-sync-role`, and `private-site/read` and `private-site/manage` for the platform's roles | `terraform-aws-jaws-ci` | none | Who can do what | built; release pending (expected 0.12.0) |
| 02 | [`private-bucket` CloudFront readers](2026-12-02-private-sites-02-private-bucket.md): folder-scoped reads and prefix-scoped listing for named distributions | `terraform-aws-jaws-foundation` | none | Serving a mirror; Listing a folder | released as jaws-foundation v0.6.0 |
| 03 | [The family and the site](2026-12-02-private-sites-03-family-and-site.md): the new repository, `site-bucket` and `distribution` | `terraform-aws-jaws-private-site` (new) | the owner creates the repository | What the foundation builds; Serving a mirror | merged (`site-bucket` #11, `distribution` #15) |
| 04 | [The sign-in](2026-12-02-private-sites-04-sign-in.md): `user-pool`, `sign-in-function` (the edge function, its role, the app client), the root module and the example | `terraform-aws-jaws-private-site` | 03 merged; released with it as 0.2.0 (0.1.0 shipped the empty scaffold) | What a request goes through; What the foundation builds | `user-pool` merged (#13); `sign-in-function` and the root module in progress |
| 05 | [Jaws integration](2026-12-02-private-sites-05-jaws-integration.md): the new family in the pins and AGENTS.md; the registry's type, `sign_in` and `mirror.readers`; `foundation/sign-in.tf`, `foundation/private-sites.tf` and readers in `foundation/mirrors.tf`; the project file's kind; `private-site deploy`; the workflow; the docs and the tests | `jaws` | 01 to 04 released | everything else under Decided | planned |
| 06 | The hub: the upgrade, the caller, the counts its AGENTS.md and tests hold, and the owner's entries | the platform's hub | 05 released | The order of work, steps 5 and 6 | to be written |
| 07 | The first consumer: the internal site | a new private repository | 06 released | its own design | to be designed |

**Plans 01, 02 and 03 + 04 are independent** and can be built in any order, or
together. `jaws-static-site` doesn't change, so no public site's plan can.

**Owner steps.**
- **Creating the new family's repository:** a public `Jaws-Platform/terraform-aws-jaws-private-site`, since the Registry publishes only public repositories. The agent can run `gh repo create` with the owner's go-ahead.
- **Its release bot's secrets,** as `jaws-static-site` has them.
- **Publishing it on the Terraform Registry** after its first tag.
- **Running its `scripts/apply-repo-settings.sh`** once CI has run, to apply its ruleset.
- **Merging** every pull request and every Release Please pull request.
- **Spending:** nothing in plans 01 to 05 runs `terraform apply` or spends anything. Spending starts at plan 06's release, which builds the user pool, the site and its edge function, once the owner adds the entries to the hub's `config/`. After that release, the owner accepts the Cognito invitation and registers TOTP. A passkey follows `terraform-aws-jaws-private-site#9`.

**Pins in plan 05.**
- jaws-ci moves to plan 01's release (expected 0.12.0), and jaws-foundation to plan 02's (0.6.0).
- jaws-private-site is a new family at 0.2.0 (0.1.0 shipped the empty scaffold). It joins AGENTS.md's family list, `src/jaws/product.yaml` and `tests/test_versions.py`.

**What plan 05 must remember** (decided while planning 01 to 04):
- The foundation's apply role needs `replicator.lambda.amazonaws.com` and `logger.cloudfront.amazonaws.com` in `foundation/manage`'s `service_linked_role_services`, for Lambda@Edge. `private-site/manage` doesn't grant `iam:CreateServiceLinkedRole`.
- `private-site deploy` lists the bucket with the prefix `prod/`, because `private-site/deploy` allows `s3:ListBucket` only under it.
- The root module's `mirror_readers` output is, per mirror, exactly an entry of `private-bucket`'s `cloudfront_readers`. `foundation/mirrors.tf` passes it on, so the bucket policy, the distribution's behaviors and the function's config come from one map.

## Follow-ups

- **A deny fence on a mirror that has readers.** `private-bucket` refuses `cloudfront_readers` together with `access` (plan 02), because `access`'s fences match `aws:PrincipalArn`, which a CloudFront request doesn't carry. The mirror roadmap's deny-fence follow-up must exempt the readers' distributions by `aws:SourceArn`.
- **Role readers of a mirror** (the mirror spec's "Later").
- **Passkeys,** once the AWS provider can set the pool's `FactorConfiguration`: `terraform-aws-jaws-private-site#9`.
- **A CSP sandbox on mirror responses,** so HTML in a mirror folder can't read the site's other folders: `terraform-aws-jaws-private-site#14`, for the owner to decide.
- **`cloudfront_readers`' folder characters,** narrowed to the `[A-Za-z0-9._-]` segments every other layer enforces: `terraform-aws-jaws-foundation#32`.
