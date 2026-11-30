# Mirror projects: plan series

**Spec:** [2026-11-29-mirror-projects-design.md](../specs/2026-11-29-mirror-projects-design.md)

The design spans four repositories. It is built as a series of plans, each of
which produces working, tested software on its own and ends in a release.
Plan 04 is written when plan 03 lands, because it pins the Jaws release that
plan cuts.

| # | Plan | Repository | Depends on | Spec sections | Status |
|---|---|---|---|---|---|
| 01 | [CI policies and the sync role](2026-11-29-mirror-01-ci-policies.md): `mirror/read`, `mirror/sync`, the `sync` class, `ci-sync-role` | `terraform-aws-jaws-ci` | none | What the foundation builds; Who can do what | released jaws-ci v0.8.0 (2026-11-30) |
| 02 | [`private-bucket` keeps every version](2026-11-29-mirror-02-private-bucket.md): a null noncurrent expiry | `terraform-aws-jaws-foundation` | none | What the foundation builds (the bucket) | released jaws-foundation v0.4.0 (2026-11-30) |
| 03 | [Jaws integration](2026-11-30-mirror-03-jaws-integration.md): the registry type, `foundation/mirrors.tf`, the project file's kind, `mirror plan` and `mirror sync`, the two workflows, `platform-role`'s `sync`, the docs and the tests | `jaws` | 01 and 02 published | everything else under Decided | built (2026-11-30) |
| 04 | The hub: the upgrade, the two callers, "For project teams", the counts its AGENTS.md and tests hold, and the first mirror's entry | the platform's hub | 03 released | The workflows; The order of work, step 4 | to write |
| 05 | The first consumer: the owner's private repository of business documents | a new repository | 04 released | its own design | to design |

**Owner steps.** Each plan's release, the merge of its pull requests, and any
edit to a file in the hub's `config/` are the owner's. Nothing in plans 01 to
03 runs `terraform apply` or spends money. Spending starts at plan 04's release,
which builds one bucket and two roles.

**Plans 01 and 02 are independent** and can be built in either order, or
together.

**A pin to coordinate.** Jaws pins the foundation family at 0.2.0. Plan 02
releases 0.4.0, on top of 0.3.0's breaking change to `identity-center-access`.
Nothing on Jaws's `main` uses that module, so plan 03's bump to 0.4.0 is safe
there. The identity center work (`feat/identity-center-access`) bumps the same
pin to 0.3.0: whichever of the two lands second rebases onto the higher pin.
