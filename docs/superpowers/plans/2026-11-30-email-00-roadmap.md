# Organizational email: plan series

**Spec:** [2026-11-30-organizational-email-design.md](../specs/2026-11-30-organizational-email-design.md), from [#374](https://github.com/Jaws-Platform/jaws/issues/374).

The design spans four repositories. It is built as a series of plans in the
issue's dependency order: each produces working, tested software on its own and
ends in a release that the next one pins.

| # | Plan | Repository | Depends on | Status |
|---|---|---|---|---|
| 01 | [Mail records in `hosted-zone`](2026-11-30-email-01-hosted-zone.md): `mx_records`, and TXT values over 255 characters | `terraform-aws-jaws-static-site` | none | released jaws-static-site v0.2.0 (2026-11-30) |
| 02 | [The email policies](2026-11-30-email-02-ci-policies.md): `email/read`, `email/manage`, and `static-site/deploy` limited to A, AAAA and CNAME | `terraform-aws-jaws-ci` | none | released jaws-ci v0.9.0 (2026-11-30) |
| 03 | [Jaws integration](2026-11-30-email-03-jaws-integration.md): the section, the records and roles, the record check, the provider interface, the Zoho adapter, the reconcile, the commands, the workflow jobs and the docs | `jaws` | 01 and 02 released | built: the jaws pull request is open (2026-11-30) |
| 04 | [The hub](2026-11-30-email-04-hub.md): the setup by hand, the upgrade, `config/email.yaml`, `SECTION_FILES` and `RESERVED_KEYS` | the platform's hub | 03 released, and the owner's Zoho organization | the owner's |

**Plans 01 and 02 are independent** and can be built together.

**Owner steps.** On 2026-11-30 the owner asked for #374 to be built
autonomously. As for mirror projects, the agent merges and releases plans 01 to
03 once their checks pass. None of them runs `terraform apply` or spends
anything. Plan 04 is the owner's: it starts with a Zoho subscription, and the
hub's release applies the foundation in production.

**Nothing is proven against Zoho yet.** The adapter is built from Zoho's
documentation and tested against recorded responses. The spec's "To confirm
before building" list is checked against the real organization in plan 04,
before the first `email apply`, with `jaws email status`, which only reads.
