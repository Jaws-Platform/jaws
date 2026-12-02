# The platform workflows: running Jaws from a hub

A hub is the repository that holds a platform's configuration, such as
`Example-Hub/platform`, and runs Jaws for it. Its workflow files are callers:
each is a few lines that call one of Jaws's reusable workflows at a release,
`Jaws-Platform/jaws/.github/workflows/<name>.yml@vX.Y.Z`. Projects then call
the hub's copies at `@live`. This page is for whoever writes the hub's callers.
The sections after this one each cover a group of workflows, with their inputs
and the permissions their callers grant.

## How a hub runs Jaws

### The identity

Each caller that runs the hub's image spells the platform's identity:

| Input | What it is | For example |
|---|---|---|
| `platform-image` | the hub image's private ECR repository | `jaws-platform` |
| `account-id` | the platform account, which holds that repository and every CI role | `123456789012` |
| `name-root` | the configuration's `context.name_root`, the root of every name | `jaws` |

A run builds each role it assumes from them, before it has any credentials:
`arn:aws:iam::<account-id>:role/<name-root>-<project>-ci-<role>`. A site's
project comes from its `jaws.yaml`. The workflows' role inputs, such as
`plan-role-arn`, become optional overrides, which must be roles in
`account-id`, so a project that calls the hub needs no role variable. The
registry is `<account-id>.dkr.ecr.us-east-1.amazonaws.com`: the region is
`us-east-1`, a product constant.

The three come together. A caller that passes `account-id` or `name-root`
without `platform-image` passes half an identity, and the job stops before any
AWS call, naming the input. A project-facing workflow given none of them runs
as it does for a project still on Jaws's own pin.

Each is a literal in the caller, never an expression. A project's run can read
neither the hub's variables, because a called workflow's `vars` are the calling
repository's, nor the hub's configuration, which is in an image the run can't
pull before it has a role. So the hub spells its identity, and the hub's CI
holds each literal to its configuration: `jaws platform check` compares them
with what the configuration in the pull request's candidate image says, and
fails a pull request where they disagree.

Jaws masks the account where it first reads it, so a job's later log lines
show `***` in its place. Each `platform-ci.yml` job reads it from the
candidate, offline, and masks it before any step names it. `platform-role`
masks the account it is given and the role ARN it builds, so the role shows as
`***` in `Assume the role` and in the annotations that name it. The masks
don't cover everything. Where a caller passes `account-id` as an input, as the
release, the rollback, the applies, the sweep and the project-facing workflows
take it, the header of the step that first takes it still shows it. A plan
comment goes through GitHub's API, which masks nothing. So the account can
still show in a hub's public logs, and in its plan comments.

### The image's tags, and one build per run

Each hub release builds the image from the release commit and tags it
`sha-<hub commit>`. That tag never moves. `current` is the one tag that moves:
it names the build that is live. The repository keeps the newest ten `sha-`
builds, never expires the build `current` names, and expires untagged images
after 7 days, so a rollback reaches the last ten releases.

A run resolves `current` once, at its start, and runs that build for every
step ([spec 6.3](superpowers/specs/2026-11-22-hub-split-design.md#63-the-images)),
so a hub release that lands mid-run can't mix two configurations:

1. `platform-role` builds the job's role from the identity, and the job
   assumes it.
2. `platform-image` checks that the role is in `account-id`, and resolves
   `current` to one manifest digest with `aws ecr batch-get-image`, which the
   role's pull grant allows (it doesn't grant `DescribeImages`). It then loads
   or pulls that build, and outputs the image ID the runner reports.
3. Every later step runs the build by that ID. The `jaws` action, given it as
   `image`, runs it as given: it assumes no role, logs in nowhere and pulls
   nothing.
4. A later job of the run takes the digest from the first job's outputs, and
   passes it to `platform-image` as `digest` in place of the tag.

A pull request's candidate is never pushed. The job that builds it passes it
to the plan jobs as this run's artifact `platform-image`, and `platform-image`,
given `artifact` and the candidate's `image-id`, loads it, checks its ID and
reaches no registry.

### The cache

A repository pulls each build once. `platform-image` keeps the build's
`docker save` in the Actions cache, keyed by the image ID the runner reports,
and checks the ID of what it loads from there. An entry that holds another
build, or doesn't load, never fails the run: the build is pulled again, with a
warning that names the entry's key.

The image ID depends on the runner's image store. Docker's classic store
reports a build's config digest, and the containerd store, Docker 29's default
on a fresh install, its manifest digest. The cache is looked up under both,
and `platform-image` logs the ID with both digests, so a run's log shows which
store its runner has.

What it saves: the hub's data-access sweep runs every 15 minutes, 96 times a
day. Without the cache, each run would pull the build, about 283 MiB: about
875 GB a month from private ECR to GitHub's runners, about $70 at $0.09 per GB
past the free 100 GB. With it, the sweep pulls once per hub release. The cache
is free up to 10 GB a repository. A cache belongs to a branch, and a branch
falls back to the default branch's, so a pull request's branch pulls a build
once, until `main`'s cache holds it.

### The labels, and the footer's commit

The hub's build carries labels that name what it was built from:
`org.opencontainers.image.revision`, the hub commit;
`org.opencontainers.image.source`, the hub repository's URL; and
`org.opencontainers.image.base.name` and `.base.digest`, the Jaws release it is
built on. `platform-image` outputs the first two as `platform-commit` and
`platform-source`. A job passes them, from the same `platform-image` step as
its `image`, to the `jaws` action, which gives them to the CLI as
`JAWS_PLATFORM_COMMIT` and `JAWS_PLATFORM_SOURCE`.

The comments' footer then names the build's hub commit after "Built with Jaws
vX.Y.Z": `Platform` and the commit's short SHA, linked to the commit on the
hub. It is the commit of the build the run resolved, not the hub's `main`, so
a reader sees which configuration planned or applied. Without the labels, the
footer is as it is outside a hub.

## Project-facing workflows

### `site-plan.yml`, `site-preview.yml` and `site-deploy.yml`

Each takes the identity above as inputs, all three required, with no default:
`platform-image`, `account-id` and `name-root`. Each also takes `check-prefix`,
default `jaws`, the first word of the job's check name. Its role input
(`plan-role-arn`, `preview-role-arn` or `apply-role-arn`) is optional: empty, the
role comes from the identity, and given, it is an override that must be a role
in `account-id`. `site-preview.yml` also takes `artifact`, and `site-deploy.yml`
`artifact` and `tag`. The comments' App is the platform's: `app-client-id` and
the `app-private-key` secret.

A job builds its role with `platform-role`, assumes it, resolves the image once
with `platform-image`, and runs every `jaws` step by that image's ID. There is no
mode without an identity: a caller that passes none fails at the workflow call,
before any AWS call. A caller that passes a wrong one stops at `platform-role`.

A hub's caller for `site-plan`, with placeholder values. `app-client-id` is
the App's client ID, a literal because it isn't secret and a project's run can't
read the hub's variables:

```yaml
name: plan
on:
  workflow_call:
    secrets:
      app-private-key: { required: false }
jobs:
  plan:
    permissions:
      contents: read
      id-token: write
      pull-requests: write
    uses: Jaws-Platform/jaws/.github/workflows/site-plan.yml@vX.Y.Z
    with:
      platform-image: jaws-platform
      account-id: "123456789012"
      name-root: jaws
      check-prefix: example
      app-client-id: Iv23liEXAMPLE0000000
    secrets:
      app-private-key: ${{ secrets.app-private-key }}
```

### `remote-task.yml` and `container-release.yml`

Both take the same three inputs, `platform-image`, `account-id` and `name-root`,
required, with no default. A job builds its role with `platform-role` (`task` or
`release`), assumes it, resolves the hub's image with `platform-image` and
extracts its configuration to `.jaws-platform`, which the CLI then reads
(`--config .jaws-platform/config`, with the image's infra root and commit).

They run the CLI from source, with `uv` from the workflow's own commit, not
from the image (ruling 14): `remote-task` needs the CLI itself to take the
cancel signal and terminate the instance, and `container-release` needs Docker
on the runner for its build. The configuration comes from the image; the code,
from the checkout.

### `mirror-plan.yml` and `mirror-sync.yml`

Both take the identity, all three required, and `check-prefix`. They take no
role input: the role always comes from the identity. `mirror-plan.yml` also
takes the comments App, `app-client-id` and the `app-private-key` secret.

Each job checks the calling repository out with the run's own token, which is
what lets a mirror project's repository be private, builds its role with
`platform-role` (`plan` or `sync`), assumes it, resolves the image once with
`platform-image`, and runs `jaws mirror plan` or `jaws mirror sync` by that
image's ID.

- `mirror-plan.yml` runs for the `pull_request` event only, and
  `mirror-sync.yml` for a push to the default branch only. Each refuses any
  other event before it assumes a role.
- `mirror-sync.yml` first compares its commit with the default branch's head.
  A run that is behind stops as a success, with a notice: the newer commit's
  own run syncs.
- Its job holds the group `mirror-sync` and is never cancelled. A caller holds
  no group, as for [the by-hand applies](#by-hand-applies-and-the-sweep).
- A role that can't be assumed fails the job. Neither workflow skips.

A hub's caller for `mirror-sync`, with placeholder values:

```yaml
name: sync
on:
  workflow_call: {}
jobs:
  sync:
    permissions:
      contents: read
      id-token: write
    uses: Jaws-Platform/jaws/.github/workflows/mirror-sync.yml@vX.Y.Z
    with:
      platform-image: jaws-platform
      account-id: "123456789012"
      name-root: jaws
      check-prefix: example
```

Its caller for `mirror-plan` adds `pull-requests: write`, `app-client-id` and
the `app-private-key` secret, as the `site-plan` caller above does. The hub
plans nothing for a mirror project itself: `platform-ci.yml`'s project plans
leave mirrors out, since a mirror has no stack and the hub reads no mirror
project's repository ([mirrors.md](mirrors.md#a-private-repository)).

### `private-site-deploy.yml`

It takes the identity, all three required, `check-prefix`, `artifact` (the name of
an artifact the calling workflow uploaded earlier, with `index.html` at its root)
and `debug`. It takes no role input: the role always comes from the identity.

Its job checks the calling repository out with the run's own token, builds the
sync role with `platform-role` (`sync`), assumes it, resolves the image once with
`platform-image`, downloads the artifact and runs `jaws private-site deploy` on it
by that image's ID.

- It runs for a push to the default branch only, and refuses any other event
  before it assumes a role. It first compares its commit with the default
  branch's head; a run that is behind stops as a success, with a notice.
- Its job holds the group `private-site-deploy` and is never cancelled.
- A role that can't be assumed fails the job.
- The caller grants `contents: read` and `id-token: write`, and the project
  builds and uploads the artifact in an earlier job.
- The hub plans nothing for a private site project: `platform-ci.yml`'s project
  plans leave private sites out, since the foundation plans everything one has,
  and `platform-bot-apply.yml` and `platform-databricks-apply.yml` never apply one: each lists the projects of its own types (`config projects bot research`, and the Databricks projects), so a private site is never in its list.
- **A release plans and applies the foundation in one job.** The edge function's
  package is built at plan time under the working copy's `.terraform/`, so the
  apply must run in the plan's working copy (`jaws platform apply foundation` does
  both, in one process, and `platform-release.yml`'s `apply` job is its only
  caller).

A hub's caller, with placeholder values:

```yaml
name: private-site-deploy
on:
  workflow_call:
    inputs:
      artifact: { required: true, type: string }
jobs:
  deploy:
    permissions:
      contents: read
      id-token: write
    uses: Jaws-Platform/jaws/.github/workflows/private-site-deploy.yml@vX.Y.Z
    with:
      platform-image: jaws-platform
      account-id: "123456789012"
      name-root: jaws
      check-prefix: example
      artifact: ${{ inputs.artifact }}
```

### The check names

A job's check name is `<caller job> / <check-prefix> <job>`: `jaws plan`,
`jaws preview deploy`, `jaws preview remove` and `jaws release` by default, so a
project that requires `plan / jaws plan` is unchanged. A project that calls a
hub's copy has one more level: its own job's name, then the hub's caller's, then
the prefix and the job, for example `plan / plan / example plan` for the caller
above. So when a project switches to calling the hub, its required checks must
name that longer form. A mirror project's checks are `<prefix> mirror plan` and
`<prefix> mirror sync`: `plan / plan / example mirror plan` through a hub. A private site's check is `<prefix> private-site deploy`: `deploy / deploy / example private-site deploy` through a hub.

## The hub's pull requests

### `platform-ci.yml`: the jobs and their checks

The hub's CI caller calls `platform-ci.yml` on each pull request. Each job reports
its check as `<caller job> / <check>`:

| Job | Check | What it does |
|---|---|---|
| `candidate` | `Platform check` | builds the candidate and checks the hub inside it |
| `foundation` | `Terraform plan` | plans the foundation, as the `infra` plan role |
| `monitoring` | `Monitoring plan` | plans monitoring, once the configuration has a monitoring section |
| `email` | `Email plan` | plans organizational email against the provider, once the configuration has an email section; a hub needn't require it |
| `data-access` | `Data access plan` | plans data access, rendered with the base branch's registry |
| `projects` | `Site plan (<project>)`, `Bot plan (<project>)`, `Databricks plan (<project>)` | one plan for each project the configuration onboards |

The first four are the hub's required checks. For a caller job named `ci`,
they are `ci / Platform check`, `ci / Terraform plan`, `ci / Monitoring plan`
and `ci / Data access plan`. A job skipped by its condition passes, as the
monitoring plan is before the configuration has a monitoring section, or for a
fork's pull request. The project plans aren't required, since they come and go
with the projects, and neither is the email plan: required, it would make every
pull request depend on the provider answering. A hub that wants a failing email
plan to stop a merge adds `ci / Email plan` to its ruleset.

Each plan posts a sticky comment, under the header `terraform-plan`,
`monitoring-plan`, `email-plan`, `data-access-plan` or `<site|bot|databricks>-plan-<project>`,
and uploads its `.jaws/` run log. The monitoring plan, the email plan and the project plans are
skipped while their role doesn't exist yet: monitoring's and email's with a notice, and a
project's with a warning. The foundation apply of the hub release that adds the
monitoring section, or onboards the project, creates the role. A Databricks
project's plan is also skipped while Databricks is disabled, and so is the plan
of a project whose file names another project, as when a project is being
renamed. Data access plans nothing while Databricks has nothing to reconcile,
and doesn't run for Dependabot.

### The candidate

The `candidate` job builds the pull request's `Dockerfile` as the hub's image:
the candidate.

1. `platform-base` reads the `Dockerfile`'s one `FROM`, which must pin the Jaws
   image by tag and digest. It reads it with `jaws platform check`'s own
   pattern, so the check and the build read one `FROM` alike.
2. `platform-base` also asks ECR Public, anonymously, whether the pinned digest
   is still published. ECR Public keeps only the newest Jaws versions until v1,
   so a pin can be pruned while the hub still names it. The job then fails with
   what to do: merge the open upgrade PR, or move the `FROM` line to a recent Jaws
   release.
3. `platform-build` builds it and loads it on the runner. Its labels name the
   pull request's head commit and the Jaws base, and its image ID is the one the
   runner reports.

The job holds no credentials, so the build pulls the Jaws base from ECR Public
anonymously. ECR Public limits anonymous pulls by source address, and GitHub's
hosted runners share theirs, so a pull can fail with `429 Too Many Requests`
(`Data limit exceeded`). So `platform-base` asks again while ECR Public answers
429, and `platform-build` tries a failed build again: three attempts each, 20 s
and then 60 s apart. buildx's builder pulls the base itself, so the whole build
is tried again, and a build that fails for another reason fails three times,
about 80 s later. If the last attempt fails too, re-run the failed job: it
usually lands on another runner, with another address. A release's build logs
in to ECR Public first ([The build and its tags](#the-build-and-its-tags)).

The candidate is never pushed (ruling 5). An ECR push grant can't be limited by
tag, so a pull request role that could push a candidate could also move
`current`. The job saves the candidate (`docker save`) as this run's artifact
`platform-image`, kept a day. Each plan job loads it with `platform-image`,
given `artifact` and the candidate's `image-id`, which checks the loaded ID and
reaches no registry. So every plan runs with the pull request's configuration
and Jaws pin
([spec 6.3](superpowers/specs/2026-11-22-hub-split-design.md#63-the-images),
[6.5](superpowers/specs/2026-11-22-hub-split-design.md#65-upgrades-and-rollout)):
an upgrade's plans show what it changes everywhere before it merges.

Inside the candidate, offline (`docker run --network none`), the job:

- validates the configuration with `config show`, and discards what it prints,
  since a hub's logs are public;
- runs `jaws platform check`, with the checkout mounted read-only at `/hub`;
- reads the platform's identity and gates with
  `config env --monitoring --email --databricks --brand --platform`, and the projects
  with `config projects site bot research databricks`. The `projects` job's
  matrix is that list. Each plan job builds its role from that identity with
  `platform-role`, but for the account: GitHub drops a job output that holds a
  masked value, so each plan job loads the candidate first, and reads and masks
  the account itself ([The identity](#the-identity)).

### What the check holds

`jaws platform check` fails the pull request, naming the file and both values,
when the hub's pins or identity disagree:

- **One version, two pins** (ruling 11,
  [spec 6.4](superpowers/specs/2026-11-22-hub-split-design.md#64-workflows)).
  Every caller's `Jaws-Platform/jaws/.github/workflows/<name>.yml@<ref>`, the
  `Dockerfile`'s tag and the candidate's own Jaws version are one release. The
  `Dockerfile`'s one `FROM` pins the Jaws image by tag and digest.
- **The identity is literal** (ruling 10). Each caller of a workflow that runs
  the image spells `platform-image`, `account-id` and `name-root`, and a site
  workflow's caller spells `check-prefix` too. Each is a quoted literal equal to
  the configuration's `platform.hub.image`, `aws.account_id`, `context.name_root`
  and `brand.check_prefix`. A project's run can read neither the hub's variables
  nor its configuration before it has a role, so the hub's CI holds each literal
  to the configuration instead.
- **The hub is this repository.** `platform.hub` is set, and its `repository` is
  the repository the check runs in.

### The site plans

The hub plans every site with its candidate too, as the site's plan role. The
site plan roles trust the hub's pull requests for this
([spec 6.5](superpowers/specs/2026-11-22-hub-split-design.md#65-upgrades-and-rollout),
[6.6](superpowers/specs/2026-11-22-hub-split-design.md#66-role-trust)), so a
change to the configuration, or a Jaws upgrade, shows its effect on each site
before it merges. A site still applies on its own next release, through
`site-deploy` at `@live`. The bot, research and Databricks projects are planned
the same way, each as its plan role, and applied by hand.

### The caller

`platform-ci.yml` takes the input `app-client-id` and the secret
`app-private-key`, both optional: the platform's comments App, which posts the
plan comments. Without them, `github-actions` posts. The caller grants
`contents: read`, `id-token: write` (the plan roles) and `pull-requests: write`
(the comments). It passes no identity: the jobs read it from the candidate. A
hub's caller, with placeholder values:

```yaml
name: CI
on:
  pull_request:
    types: [opened, synchronize, reopened]
concurrency:
  group: ci-${{ github.event.pull_request.number }}
  cancel-in-progress: false # a cancelled plan leaves its state lock behind
permissions: {}
jobs:
  ci:
    permissions:
      contents: read
      id-token: write
      pull-requests: write
    uses: Jaws-Platform/jaws/.github/workflows/platform-ci.yml@vX.Y.Z
    with:
      app-client-id: Iv23liEXAMPLE0000000
    secrets:
      app-private-key: ${{ secrets.COMMENTS_APP_PRIVATE_KEY }}
```

Its `@vX.Y.Z` is one of the pins the check holds to the `Dockerfile`'s tag.

## Releases, current and live

### `platform-release.yml`: the jobs

The hub's release caller calls `platform-release.yml` on each push to `main`.
A release stays gated, as `jaws`'s is
([spec 6.4](superpowers/specs/2026-11-22-hub-split-design.md#64-workflows)):
merges to `main` collect in a Release Please PR, and merging that PR is the
deliberate, reviewed act that releases. Every other push runs Release Please
alone. Release Please reads its two files from the hub, so the hub holds both
at its root: `release-please-config.json` and `.release-please-manifest.json`.
A release runs these jobs, each reported as `<caller job> / <name>`,
where `<tag>` is the release's tag:

| Job | Name | Needs | What it does |
|---|---|---|---|
| `release-please` | `Release Please` | | opens or updates the release PR with the release App's token, and releases when it merges |
| `image` | `Build the platform image (<tag>)` | `release-please` | builds the release commit and pushes it as `sha-<commit>`, as the `infra` apply role |
| `plan` | `Plan the release (<tag>)` | `image` | plans the foundation, monitoring and email with that build, as their read-only plan roles, in no environment, and applies nothing: each plan goes whole into the run's summary, and its fingerprint is an output |
| `apply` | `Terraform apply (<tag>)` | `image`, `plan` | applies the foundation with that build, as the `infra` apply role, only when its plan is the one `plan` showed |
| `current` | `Move current to <tag>` | `image`, `apply` | moves the hub image's `current` tag to the build, as the `infra` apply role |
| `live` | `Move live to <tag>` | `image`, `current` | moves the `live` branch to the release commit, with the mover App's token |
| `monitoring-apply` | `Monitoring apply (<tag>)` | `image`, `plan`, `apply`, `live` | applies monitoring with the build, after the moves, once the configuration has a monitoring section, as the `monitoring` apply role, checked against `plan`'s fingerprint |
| `email-apply` | `Email apply (<tag>)` | `image`, `plan`, `apply`, `live`, `monitoring-apply` | last, checked the same way: reconciles the email provider's mailboxes and aliases with the build, once the configuration has an email section, as the `email` apply role |

`apply` runs in the hub's `prod` environment, whose required reviewer makes it
the release's one approval: merging the release PR is one deliberate act, and
approving the foundation's apply is the "deploy now" that follows it. `plan`
runs in no environment, as the read-only plan roles. `image`,
`current`, `live`, `monitoring-apply` and `email-apply` run in the hub's
`prod-rollout` environment, which deploys only from `main` and has no reviewer,
so the rest of the release rolls out without stopping. `live` takes no AWS role,
but the mover App's key is a secret of `prod-rollout`, so it runs there too.

The hub keeps two environments per stage, `<stage>` and `<stage>-rollout`:

| Environment | Deployment branches | Reviewer | Used by |
|---|---|---|---|
| `prod` | `main` only | the owner | the release's `apply`; the rollback, the by-hand applies and the sweep |
| `prod-rollout` | `main` only | none | the release's `image`, `current`, `live`, `monitoring-apply` and `email-apply`, and nothing else |

No other workflow may name `prod-rollout`. The release runs only on a push to
`main`, which only a merge makes, so an unreviewed `prod-rollout` reaches
nothing a branch or a dispatch can start; the rollback, the by-hand applies and
the sweep can be dispatched by anyone with write access, so they stay in `prod`.
The foundation's `infra`, `monitoring` and `email` apply roles trust both
environments; every other apply role trusts `prod` alone.

### Reviewing a release before approving it

The `plan` job runs before `apply` asks for its approval, so by the time the
run's page shows **Review deployments**, its summary holds the release's plans:
a header with the release commit, the release PR and the changes since `live`,
then the foundation's, monitoring's and email's plans, each as a pull request's
plan comment shows it (the counts, a row per resource, and a caution block for
anything destroyed or replaced), worded for the approval. Read them, then
approve.

Each plan is made with the release's build, as the stack's read-only plan
role, in no environment. The `infra`, `data-access`, `monitoring` and `email`
plan roles trust the hub's `main` branch as well as its pull requests
(`trust_main`): a pull request already reaches them with any branch's code, and
a job on `main` runs only reviewed code, so no new environment is needed, and
nothing that runs before the approval can change anything. The job runs `platform plan <stack>
--release` and `email plan --release`, which apply nothing. Each writes a
fingerprint of its plan: the SHA-256 of each change's address, actions and
resulting values, with sensitive values blanked. Each apply then plans again
and runs with `--expect-fingerprint`: when its plan has changes and its
fingerprint isn't the approved one, it applies nothing and stops with "the
plan of ... changed since it was approved". No saved plan passes between jobs,
since a planfile holds the state's sensitive values in clear. When an apply
stops this way (drift, a by-hand apply or a rollback since the plan), re-run
the `plan` job: GitHub re-runs every job after it, and `apply` asks for the
approval again, with the new plan on the page.

A stack whose plan role doesn't exist yet, in the release that first
configures monitoring or email, is skipped with a notice, and its apply runs
unchecked once the foundation's apply has created the role. A monitoring or
email plan that fails holds back that stack's apply only, never the
foundation's.

### The build and its tags

The `image` job checks out the release's tag and builds its `Dockerfile` as a
pull request's candidate is built. `platform-base` reads the pinned Jaws base
and checks that ECR Public still has it, and `platform-build` builds it with
the labels that name the base and the release commit. The job pushes the build
as `<account-id>.dkr.ecr.us-east-1.amazonaws.com/<platform-image>:sha-<commit>`,
a tag that never moves ([the tags](#the-images-tags-and-one-build-per-run)). It
also loads the build on the runner, to read offline whether its configuration
has a monitoring section (`config env --monitoring --email`), which `monitoring-apply` and `email-apply`
wait for.

Before it builds, the job logs in to ECR Public as the `infra` apply role,
whose `ecr-public/pull` allows the login. So the build pulls its Jaws base
logged in, where a candidate's build pulls it anonymously
([The candidate](#the-candidate)), and ECR Public's limit on anonymous pulls,
which GitHub's hosted runners share, doesn't apply to the build. An account's
pulls are free up to 5 TB a month. `platform-base`'s check that the base is
still published stays anonymous, as it is everywhere, so it can still meet a
429, and asks again as a candidate's does. A re-run that reuses its build pulls
nothing, and doesn't log in.

Every later job takes the build by the digest the `image` job outputs, never
by a tag. That digest is the one ECR has for `sha-<commit>`: a re-run's lookup
finds it, and after a push the job reads it back by the tag. buildx reports a
digest for the push too, but for a build it both loads and pushes, that may be
the loaded manifest's. So the job uses ECR's, and warns, naming both, when
they differ. `apply` and `monitoring-apply` pass the digest to
`platform-image` as `digest`, so they apply the release's configuration while
`current` still names the last release's build. `platform-image` takes `current` when it's
given no digest, so each job that runs or moves the build first stops if the
`image` job's `digest` came out empty, naming the output. The two moves check
its `commit` the same way.

### When `current` and `live` move

`current` moves once the foundation's apply succeeds, and never waits for
monitoring's (ruling 7). The spec's reason for the timing is "the moment the
foundation has created any roles the new configuration names". Monitoring is
applied last, after `live`, once the foundation's apply has succeeded, whatever
the moves did: a failed move doesn't hold it back, and a failed monitoring
apply holds back nothing, as it held back nothing of `jaws`'s own release.
`email-apply` runs after it, whatever the monitoring apply did, on the same
terms: the foundation's apply succeeded and no newer release is live. Its
`if` never reads `monitoring-apply`'s result. It waits at most 180 seconds for
the provider to see the records the release just created, inside the same
concurrency group, so a rollback queues behind it, and a failed email apply
holds back nothing. A
failed foundation apply moves nothing: `current`, `live`, `monitoring-apply` and `email-apply`
are skipped.

`current` moves first, then `live`. In the seconds between, a project runs the
new build with the old workflow files, never the reverse. `platform-move`
moves both:

- **`current`.** It reads the build's manifest with `aws ecr batch-get-image`,
  then puts it back under the tag `current` with `aws ecr put-image`, by digest.
  When `current` already names the build, as on a re-run, nothing moves and the
  job passes. The step summary says what `current` names:
  "`current` is `<repository>@<digest>` (`sha-<commit>`)".
- **`live`.** It updates the `live` branch through the Git refs API with the
  mover App's token, as a fast-forward only, and the hub's first release
  creates it. A move GitHub refuses, such as one that isn't a fast-forward,
  stops the job, naming `live` and the commit.

### The `live` ruleset and the mover App

Projects call the hub's workflows at `@live`, so `live` decides which workflow
files they run. The hub protects it with a ruleset that restricts updates and
deletions and blocks force pushes. Its only bypass actor is the hub's mover App
(ruling 8): an App with *Contents* and *Workflows* write and *Metadata* read,
installed only on the hub. With *Workflows* write, a move is never refused
across commits that change `.github/workflows/`.

The release App is no bypass actor. It opens the release PR and releases, and
never moves `live`. The `live` job mints the mover App's token from
`live-app-client-id` and the secret `LIVE_APP_PRIVATE_KEY`, and from nothing
else, and `platform-move` reads the token from its `token` input only.

The mover App's key is a secret named `LIVE_APP_PRIVATE_KEY` of two of the
hub's environments: `prod-rollout`, for the release's `live` job, and `prod`,
for the rollback. It is never a repository or organization secret. Both deploy
only from `main`, so only the release and the rollback, run from `main`, can
read it. A workflow pushed to any other branch can't read it, so it can't move
`live`. A job in neither receives the key empty, and the `live` job and the
rollback stop on an empty key, naming where it belongs.

### When to release

At any hour. The monitoring node may be stopped for part of the day
([its schedule](monitoring.md#the-schedule)), and a release then is the same as
one while it runs: its monitoring apply stores the new configuration, and the
node picks it up at its next start.

Up to v0.87.0 a release was kept to the node's running hours. A stopped
instance has released its public address, the AWS provider read that back as a
change that forces replacement, and so a release while the node was stopped
replaced it. The monitoring module ignores that read-back from 0.9.2.

### Re-running a failed job

An apply that stopped because its plan changed since the approval is planned
again by re-running the `plan` job ([above](#reviewing-a-release-before-approving-it)).
Any other failed job is re-run from the run's page, with "Re-run failed jobs". The
later jobs keep the `image` job's outputs, so a re-run applies and moves the
same build. A re-run of the `image` job finds the build its first attempt
pushed, `sha-<commit>`, and pulls it in place of a second build: the tag never
moves, so a second push would fail. Don't re-run all the jobs: Release Please
would run again, find nothing left to release, and every later job would be
skipped.

Once a newer release is live, re-running an older release's job would apply
the older configuration, or move `current` back to its build while `live`
keeps the newer workflow files: the pair ruling 7 rules out. So `apply`,
`current`, `monitoring-apply` and `email-apply` each first look the branch `live` up, then
compare the release commit with it, with the job's own token, before they
change anything. Only `live`'s own 404 means the hub's first release, whose
`live` job creates it. With `live` there, they go on while it is behind the
release commit or at it. When it is ahead, the job stops with "a newer release
is live". Any other answer stops it too, naming the answer: histories that have
diverged, a 404 from the compare, for a commit GitHub doesn't know or
histories with no common ancestor, or an error from GitHub. To go back to an
older release, run [the rollback](#rolling-back), which moves both on purpose.

The check compares with `live`, not `current`. So while `live` lags behind
two failed releases, as when the newer one failed before its `live` job moved
`live`, a re-run of any of the older one's three jobs passes the check: its
`apply`, `monitoring-apply` and `email-apply` apply the older configuration over the newer
one's, and its `current` job moves `current` back to the older build. So
re-run failed releases newest first: once the newer one has moved `live`, each
of the older one's jobs stops at the check. Or skip the re-runs, and roll back
to the release you want.

The jobs that change something each hold the concurrency group
`platform-release`, as the rollback's job does, and never cancel one in
progress. GitHub runs one job of a group at a time and keeps one pending, so
two of one release's jobs ready together would wait on each other, and a third
could cancel one. Their needs run them in turn instead: `image`, `apply`,
`current`, `live`, `monitoring-apply`, then `email-apply`. Across runs the group can still
cancel: when a release and a rollback, or two releases, overlap, a waiting job
can be cancelled rather than failed. Re-run it the same way, or run the
rollback again.

A plan or an apply that fails with `Error acquiring the state lock` found its
stack's state lock held. A plan or an apply takes the lock and deletes it when
it ends, so a run cancelled mid-plan leaves its lock behind, and every later
plan or apply of that stack fails until the lock is deleted. No workflow of
Jaws cancels a run in progress, and neither does a hub's CI caller written as
[its caller](#the-caller) shows, but a run cancelled by hand can still leave
one. Deleting it takes the platform account's admin credentials, so it is the
hub's owner's to clear: the failed job's log gives the lock's `ID` and `Path`
under `Lock Info`. A lock held by a run in progress reads the same, and
deleting it would let a second writer in, so the owner first checks that no
run that plans or applies the stack is in progress. Then re-run the failed
job.

### The caller

`platform-release.yml` takes the identity (`platform-image`, `account-id` and
`name-root`) and `live-app-client-id`, the mover App's client ID, all required.
Its secrets, all required, are `RELEASE_BOT_CLIENT_ID` and
`RELEASE_BOT_PRIVATE_KEY`, the release App's, for Release Please, and
`LIVE_APP_PRIVATE_KEY`, the mover App's. The caller passes
`LIVE_APP_PRIVATE_KEY` under that same name, though only `prod-rollout` holds it: a job
that calls a workflow can't name an environment, but it can pass a secret that
only an environment holds, and the called job that runs in that environment
receives it
([GitHub's docs](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows)).
The caller grants `contents: read` and `id-token: write`. The release App's
token does Release Please's writes, and a called job can't ask for more than
its caller grants.

The caller holds no `platform-release` group: a caller holding the group of a
job it calls would be cancelled as a deadlock. Neither workflow sets a group
at its top either. Every push to `main` runs the release for Release Please, so
a group there would let a push cancel a pending release or rollback.

A hub's caller, with placeholder values:

```yaml
name: Release
on:
  push:
    branches: [main]
permissions: {}
jobs:
  release:
    permissions:
      contents: read
      id-token: write
    uses: Jaws-Platform/jaws/.github/workflows/platform-release.yml@vX.Y.Z
    with:
      platform-image: jaws-platform
      account-id: "123456789012"
      name-root: jaws
      live-app-client-id: Iv23liEXAMPLE0000001
    secrets:
      RELEASE_BOT_CLIENT_ID: ${{ secrets.RELEASE_BOT_CLIENT_ID }}
      RELEASE_BOT_PRIVATE_KEY: ${{ secrets.RELEASE_BOT_PRIVATE_KEY }}
      LIVE_APP_PRIVATE_KEY: ${{ secrets.LIVE_APP_PRIVATE_KEY }} # prod-rollout's, under the same name
```

## Rolling back

### `platform-rollback.yml`

Roll back when a release broke something and its fix can't follow quickly.
The hub's caller runs `platform-rollback.yml` by hand, with the release commit
to go back to. Its `preview` job (`Preview the rollback to <commit>`) runs
first, then `rollback` (`Roll back to <commit>`) runs in `prod` as the `infra`
apply role, and holds the `platform-release` group, so it never runs beside a
release's job.

It moves both, together (ruling 9), so the hub's workflow files and its image
stay at one Jaws release
([spec 6.4](superpowers/specs/2026-11-22-hub-split-design.md#64-workflows):
"the hub's workflow files and its image change together"):

1. `live`, to the commit, by force, since it moves back;
2. then `current`, to that commit's kept build.

That is ruling 7's order for a move backward. In the seconds between, a
project runs the newer build with the older workflow files, never an older
build with newer workflow files. The job mints the mover App's token before
either move. So a key that's missing or wrong, a client ID that's wrong, an
App that isn't installed, or a ruleset that refuses the App stops the job
before `current` moves.
Whatever stops it after `live` has moved leaves that same safe pair: run the
rollback again.

It applies nothing itself, so the foundation and monitoring stay as the release
being rolled back applied them. Data access doesn't stay: the sweep runs the
build `current` names, so after a rollback the next sweep re-applies the older
build's data access, and revokes any grant that only the newer configuration
made. The by-hand applies, and every project's next run at `@live`, run the
older build from their next start too. To undo what a release applied to the
foundation or monitoring, release a fix: the next release moves `current` and
`live` forward again, and `live` by a fast-forward from the rolled-back commit.

Before it moves anything, the job stops on:

- a `commit` that isn't a full SHA, 40 lowercase hex digits;
- a commit that isn't on `main`: "`<commit>` is not on main";
- a commit whose build is gone. The hub image keeps the newest ten `sha-`
  builds, so a rollback reaches the last ten releases: "no build of `<commit>`
  is kept: the newest ten are; roll back to one of them, or release a fix".

### Reviewing a rollback before approving it

`preview` runs before `rollback` asks for its approval, in no environment, as
the read-only plan roles, which trust the hub's `main` branch (`trust_main`), as
the release's `plan` job does. It moves nothing and reads no secret. By the
time the run's page shows **Review deployments**, its summary holds:

- what the rollback does: `live` and `current` move back, nothing is applied,
  and nothing a newer release applied is undone;
- from and to: `live`'s commit and the target, the releases it steps back
  over, with links to their notes, and the compare between them;
- the target's build, by digest;
- the older build's plans of the foundation, data access and, when its
  configuration has a monitoring section, monitoring (`platform plan <stack>
  --rollback`). They show what every apply that runs the older build from then
  on would change: the next sweep applies data access on its own schedule, so
  read that one first. Destroys and replaces lead, in a caution block.

The checks the rollback can't go on without (a full SHA, on `main`, with its
build kept) stop the preview, so nobody is asked to approve a rollback that
would fail. A plan the older build can't make only warns: a rollback is the
way out of a bad release, so the preview never blocks it on a plan. The
`rollback` job keeps its own checks too.

### The caller

`platform-rollback.yml` takes the identity, `commit` and `live-app-client-id`,
all required, and the secret `LIVE_APP_PRIVATE_KEY` only, passed from `prod`
under that same name as the release's caller passes it: no release App
secret. Its caller grants the same as the release's, `contents: read` and
`id-token: write`, and holds no `platform-release` group either. A hub's
caller, with placeholder values:

```yaml
name: Roll back
on:
  workflow_dispatch:
    inputs:
      commit:
        description: The release commit to roll back to, its full SHA
        required: true
        type: string
permissions: {}
jobs:
  rollback:
    permissions:
      contents: read
      id-token: write
    uses: Jaws-Platform/jaws/.github/workflows/platform-rollback.yml@vX.Y.Z
    with:
      platform-image: jaws-platform
      account-id: "123456789012"
      name-root: jaws
      commit: ${{ inputs.commit }}
      live-app-client-id: Iv23liEXAMPLE0000001
    secrets:
      LIVE_APP_PRIVATE_KEY: ${{ secrets.LIVE_APP_PRIVATE_KEY }} # prod's, under the same name
```

## By-hand applies and the sweep

Three more workflows run the hub's image outside a release. Each takes the
identity (`platform-image`, `account-id` and `name-root`, all required), runs
its one job in the hub's `prod` environment, and runs the build the hub image's
`current` tag names: they pass `platform-image` no digest and no artifact, so a
run resolves `current` to a digest once, at its start
([spec 6.4](superpowers/specs/2026-11-22-hub-split-design.md#64-workflows)).
After a rollback, they run the older build from their next start. Their caller
grants `contents: read` and `id-token: write`.

| Workflow | Who runs it | Role | What it does |
|---|---|---|---|
| `platform-bot-apply.yml` | the hub's by-hand caller, with `project`, `destroy` and `consumer-ref` | the project's `apply` role | applies a bot or research project's stack, or destroys it with `destroy` |
| `platform-databricks-apply.yml` | the hub's by-hand caller, with `project` and `action` | the project's `apply` role | `apply`, `destroy` or `doctor` for a Databricks project |
| `platform-sweep.yml` | the hub's schedule and dispatch | the `data-access` `apply` role | `platform apply data-access`: plans, then applies what the plan found |

Run a bot apply after reading the bot plan comment and while the bot is idle: a
change to the instance's AMI, type or user data replaces the instance and ends
the game in progress.

Both applies refuse, before any role is assumed, the platform's own stacks
(`infra`, `monitoring` and `data-access`). They then look the project up in the
build's configuration, offline, and refuse one that isn't a bot or research
project (the bot apply) or a Databricks project (the Databricks apply). The
project's repository comes from that line, and its `jaws.yaml` is read from
there, from its default branch or, for the bot apply, from `consumer-ref`. A
file that names another project stops the run. The Databricks apply refuses an
`action` other than `apply`, `destroy` and `doctor`. Each takes a lock per
project, `bot-apply-<project>` and `databricks-apply-<project>`, and never
cancels a run in progress.

The sweep runs from `main` only, in the group `data-access-sweep`. A sweep in
progress is never cancelled, but GitHub keeps one pending run per group: a
newer sweep cancels an older one still pending, and the applies' groups work
the same way. When a platform moves its sweep to its hub, it stops the old one
first, so exactly one runs.

A caller of these three holds none of their groups, at its top or on its job:
GitHub cancels a caller that holds the group of a job it calls, as a deadlock,
on every run, so the sweep or the apply would never run. `jaws`'s own
`data-access.yml`, `bot-apply.yml` and `databricks-apply.yml`, gone since the
takeover, held those groups at their top, so a caller modelled on them drops
that `concurrency:` block.

A hub's caller, with placeholder values:

```yaml
name: Bot apply
on:
  workflow_dispatch:
    inputs:
      project:
        required: true
        type: string
permissions: {}
jobs:
  apply:
    permissions:
      contents: read
      id-token: write
    uses: Jaws-Platform/jaws/.github/workflows/platform-bot-apply.yml@vX.Y.Z
    with:
      platform-image: jaws-platform
      account-id: "123456789012"
      name-root: jaws
      project: ${{ inputs.project }}
```

## Upgrades

### `platform-upgrade.yml`

A hub moves to a new Jaws release with one pull request that bumps every pin
(ruling 12). The hub's workflow files and its image name one release
([spec 6.4](superpowers/specs/2026-11-22-hub-split-design.md#64-workflows)),
and the check fails a pull request where they disagree, so an upgrade bumps
them together. Dependabot would split the image and workflow bumps into
separate pull requests, and each would fail the check. The upgrade's pull
request changes:

- the `Dockerfile`'s `FROM` line, to the release's tag and the digest ECR
  Public names for it;
- every call of a Jaws workflow,
  `Jaws-Platform/jaws/.github/workflows/<name>.yml@vX.Y.Z`, in
  `.github/workflows/*.yml` and `*.yaml`, to the release. The upgrade's own
  caller is one of them. Another repository's workflows are left as they are.

The hub schedules the upgrade hourly. Its one job, `upgrade` (`Upgrade Jaws`),
reads the `Dockerfile`'s base with `platform-base`, without asking whether the
pin is still published: the upgrade replaces the pin, and is the fix when ECR
Public has pruned it. It then reads the newest release from ECR Public's tags,
anonymously and by semver, so `v0.10.0` is newer than `v0.9.0`. Only `vX.Y.Z`
tags count, never `latest` or a pre-release, and a GitHub release whose image
isn't published yet is never picked. When that release is no newer than the
pin, the job ends with the notice "Jaws `<pin>` is the newest release". A base
outside ECR Public, or a registry error, stops the job.

A newer release is committed on the branch `jaws-upgrade`, as the App's bot,
`<app-slug>[bot]`, with the message `fix(deps): upgrade jaws to <tag>`. The
commit holds the bumped files only. It never holds the tool's checkout,
`.jaws-tool/`, even in a hub whose `.gitignore` doesn't list it. The job then
opens the pull request against `main`, or updates the open one. Its title is
the commit's, and its body names both releases and links Jaws's changes
between them, `https://github.com/Jaws-Platform/jaws/compare/<pin>...<tag>`.

The upgrade is a `fix`, so merging it opens the hub's release PR. Release
Please hides a `chore`, so an upgrade alone would cut no release, and `current`
and `live` would stay on the old Jaws while `main`'s callers call the new
one's workflows. Merge the upgrade, then the release PR it opens, in one
sitting ([When to release](#when-to-release)).

There is one upgrade pull request at a time, on one branch, updated in place
(ruling 12). Only the hub's own pull request from `jaws-upgrade` into `main`
counts. A run asks GitHub for the open pull requests into `main` from the hub
owner's `jaws-upgrade`, so no number of other pull requests crowds it out of
the answer, and of those it keeps the hub's own. Anyone can open a pull
request from a fork's branch of that name, so a run ignores pull requests from
forks: a fork's can't hold the upgrade back, and is never retitled as the
upgrade. While the hub's is open with a title that names the newest release
([A red upgrade](#a-red-upgrade) says when a title names it), or while its
branch, `jaws-upgrade`, already holds the same files, a run pushes nothing and
edits nothing, with the notice "the upgrade to `<tag>` is open". So the hub's
CI runs once for each release rather than every hour, and a fix pushed onto
the branch stays. When `jaws-upgrade` holds the same files but no pull request
is open, as when an earlier run's push landed but its pull request wasn't
opened, a run opens the pull request without pushing, with a notice that says
so. Closing the upgrade's pull request therefore doesn't skip its release: the
next run opens it again. A newer release force-pushes `jaws-upgrade`, then
edits the pull request's title and body, or opens one.

The hourly schedule keeps the pin inside what ECR Public holds. Until v1, it
keeps only the newest ten Jaws versions, about two days of releases, and
prunes the rest. Once a hub's pin is pruned, the hub's CI fails, naming the
fix: merge the open upgrade pull request.

### A red upgrade

The upgrade's plans run with the candidate for every stack and project
([spec 6.5](superpowers/specs/2026-11-22-hub-split-design.md#65-upgrades-and-rollout)),
so they show what the release changes everywhere before it merges. When one
fails:

1. Read the failing plan, and the release notes: Jaws's releases between the
   two versions, which the body's compare link spans.
2. Fix the configuration on `jaws-upgrade`, in the same pull request. The
   upgrade and its fix are then one hub pull request, as spec 6.5 asks.
3. Merge it once its checks pass. As a `fix`, it opens the hub's release PR:
   merge that too, and the release takes the upgrade and its fix live.

While the fix is pending, keep the release's tag in the pull request's title:
a run leaves the branch alone while the title names the newest release. The
title names it when the tag stands as a whole version, with no letter, digit
or `.` just before it, and no digit, nor a `.` and a digit, just after it. So
`fix(deps): upgrade jaws to v0.10.0, fix sites` and `Upgrade Jaws (v0.10.0)`
name `v0.10.0`, and `v0.10.01` and `v0.10.0.1` don't. A newer Jaws release
replaces the branch with a fresh bump, so a fix that hasn't merged by then goes
onto the new bump again.

### The App

The writes are the upgrade App's, never `GITHUB_TOKEN`'s. A push that changes
`.github/workflows/` needs the *Workflows* permission, which `GITHUB_TOKEN`
never has, and a pull request that `GITHUB_TOKEN` opens runs no CI. So the job
mints the App's token with no fallback, and stops without it. The App has
*Contents: read and write*, *Pull requests: read and write* and *Workflows:
read and write*: one App for this purpose, installed on the hub only (ruling
12), rather than *Workflows* added to an App installed on every repository.

### The caller

`platform-upgrade.yml` takes the input `app-client-id` and the secret
`app-private-key`, both required. The client ID isn't secret: the caller
spells it as a literal or a `vars.` value, since a call's `with:` can't read
`secrets`. Only the App's key is a secret. The caller grants `contents: read`,
since the App's token does the writes. A hub's caller, with placeholder values:

```yaml
name: Upgrade Jaws
on:
  schedule:
    - cron: "23 * * * *"
  workflow_dispatch:
permissions: {}
jobs:
  upgrade:
    permissions:
      contents: read
    uses: Jaws-Platform/jaws/.github/workflows/platform-upgrade.yml@vX.Y.Z
    with:
      app-client-id: Iv23liEXAMPLE0000002
    secrets:
      app-private-key: ${{ secrets.UPGRADES_APP_PRIVATE_KEY }}
```

Its `@vX.Y.Z` is a pin like the others: the upgrade bumps it too.
