# Mirror projects: plan series

**Spec:** [2026-11-29-mirror-projects-design.md](../specs/2026-11-29-mirror-projects-design.md)

The design spans four repositories. It is built as a series of plans, each of
which produces working, tested software on its own and ends in a release.
Plan 04 is built on the hub's upgrade to the Jaws release plan 03 cuts.

| # | Plan | Repository | Depends on | Spec sections | Status |
|---|---|---|---|---|---|
| 01 | [CI policies and the sync role](2026-11-29-mirror-01-ci-policies.md): `mirror/read`, `mirror/sync`, the `sync` class, `ci-sync-role` | `terraform-aws-jaws-ci` | none | What the foundation builds; Who can do what | released jaws-ci v0.8.0 (2026-11-30) |
| 02 | [`private-bucket` keeps every version](2026-11-29-mirror-02-private-bucket.md): a null noncurrent expiry | `terraform-aws-jaws-foundation` | none | What the foundation builds (the bucket) | released jaws-foundation v0.4.0 (2026-11-30) |
| 03 | [Jaws integration](2026-11-30-mirror-03-jaws-integration.md): the registry type, `foundation/mirrors.tf`, the project file's kind, `mirror plan` and `mirror sync`, the two workflows, `platform-role`'s `sync`, the docs and the tests | `jaws` | 01 and 02 published | everything else under Decided | released v0.87.0 (2026-11-30) |
| 04 | [The hub](2026-11-30-mirror-04-hub.md): the upgrade, the two callers, "For project teams", the counts its AGENTS.md and tests hold, and the first mirror's entry | the platform's hub | 03 released | The workflows; The order of work, step 4 | built: the hub's pull request #42 is open, for the owner to merge with the first mirror's entry (2026-11-30) |
| 05 | The first consumer: the owner's private repository of business documents | a new repository | 04 released | its own design | the repository exists, with its layout, naming check and first documents merged; the pull request that adds its two mirror workflows waits for 04's release (2026-11-30) |

**Owner steps.** An edit to a file in the hub's `config/` and the hub's release
are the owner's. On 2026-11-30 the owner let the agent merge and release plans
01 to 03 overnight, with no cloud spending. Nothing in them ran `terraform
apply`. Spending starts at plan 04's release, which builds one bucket and two
roles, once the owner adds the first mirror's entry.

**Proven against the real state.** The hub's upgrade pull request to v0.87.0
planned the foundation with only an output added and no resource changed, and
every bot, research, Databricks and data-access plan with no changes: the two
module pin bumps are no-ops for an existing platform.

**Plans 01 and 02 are independent** and can be built in either order, or
together.

**A pin to coordinate.** Jaws pins the foundation family at 0.2.0. Plan 02
releases 0.4.0, on top of 0.3.0's breaking change to `identity-center-access`.
Nothing on Jaws's `main` uses that module, so plan 03's bump to 0.4.0 is safe
there. The identity center work (`feat/identity-center-access`) bumps the same
pin to 0.3.0: whichever of the two lands second rebases onto the higher pin.

## Follow-ups

Found by the reviews of plans 01 and 03, and not built. None blocks the first
mirror; the first is the one to weigh before sensitive documents go in.

- **A deny fence for a mirror's bucket** (`terraform-aws-jaws-foundation`, then
  `jaws`). The bucket's policy is the TLS rule alone, so any principal whose IAM
  allows S3 on `<name_root>-*` or on every bucket can reach its objects: today
  the account's administrators and the platform's apply role. `private-bucket`'s
  `access` needs a mode for a principal that may put and remove current objects
  but delete no version, and `foundation/mirrors.tf` then names the sync role,
  the plan roles as listers, and the administrators.
- **Narrow `foundation/manage`'s `s3:*`** (`terraform-aws-jaws-ci`) to bucket-level
  actions: its resource pattern `<name_root>-*` matches object ARNs too, which
  the module's own comment denies.
- **Output `assume_role_policy` from `ci-sync-role`** (`terraform-aws-jaws-ci`),
  so the foundation's tests can assert the sync role's trust, as they do the
  plan role's.
- **A plan on a pull request whose base is not the default branch** still says
  "Merging…".
