[![Jaws: one platform for every project on AWS](https://raw.githubusercontent.com/Jaws-Platform/jaws-branding/main/assets/banner/jaws-readme-banner.png)](https://github.com/Jaws-Platform)

# jaws

[![GitHub release](https://img.shields.io/github/v/release/Jaws-Platform/jaws?label=release)](https://github.com/Jaws-Platform/jaws/releases/latest)
[![CI](https://github.com/Jaws-Platform/jaws/actions/workflows/ci.yml/badge.svg?event=pull_request)](https://github.com/Jaws-Platform/jaws/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/Jaws-Platform/jaws/blob/main/LICENSE)

Jaws provisions a platform on AWS for every kind of project: static sites,
Lichess bots, research projects with remote tasks and datasets, Databricks
workspaces, mirrors of a repository's files, and private sites behind a sign-in. A platform is configured in its hub, a repository of its own: the hub
holds the platform's tool configuration (`config/`) and onboarded datasets
(`datasets/`), builds the platform's image from Jaws's, and plans and applies the
platform with Jaws's workflows ([docs/platform-workflows.md](docs/platform-workflows.md)).
For that platform, Jaws builds:

- the shared Terraform state bucket (`state.bucket`; `jaws-terraform-state-222222222222` in the tests' fixture)
- a reference to the account's GitHub Actions OIDC identity provider (created outside the foundation, by hand at a platform's bootstrap; the foundation only reads it, and destroying the stack that owns it removes the provider every CI role trusts)
- the platform's Route 53 hosted zone (zone-level records only)
- for each site onboarded in the configuration's `projects`, an S3 bucket and three CI roles
- the foundation's own plan and apply CI roles, and those of the monitoring and data access stacks
- bot and research projects: for each one onboarded, CI roles (a research project has no release role), and the bot stack (`stacks/bot`) that runs a repository's GitHub releases as a permanent Lichess bot ([guide](docs/lichess-bot.md))
- Databricks workspace projects: for each one onboarded, its roles and two stacks ([guide](docs/databricks.md))
- mirror projects: for each one onboarded, a private, versioned bucket and two CI roles, one that lists it from pull requests and one that writes it from the repository's `main` ([guide](docs/mirrors.md))
- private sites: for each one onboarded, a bucket, a CloudFront distribution at its domain behind an edge function that checks a Cognito sign-in, and a role that publishes it from the repository's `main`; once for the platform, the user pool and its sign-in domain ([guide](docs/private-sites.md))
- the monitoring and cost platform: the billing bucket every bill lands in, and the monitoring stack (`monitoring/`), a node serving Grafana with cost and host dashboards and Slack alerts, applied by a hub's release after the foundation ([guide](docs/monitoring.md))
- organizational email, when the platform has an `email` section: the domain's MX, SPF, verification, DKIM and DMARC records in its zone, two CI roles, and mailboxes and aliases that `jaws email` reconciles at the email provider (Zoho Mail) at a hub's release ([guide](docs/email.md))
- dataset access (`data-access/`): the reconcile that binds and grants each agreed dataset handshake, applied by a hub's sweep ([guide](docs/databricks.md#datasets-and-access))

This repository ships the product: the `jaws` CLI, the stacks it renders
(`stacks/`), the platform's own stacks (`foundation/`, `monitoring/` and
`data-access/`), the generic public image, and the reusable workflows and actions
that projects and hubs call. It holds no platform's configuration: its tests read
a neutral one, `tests/fixtures/platform/`.

Everything is in `us-east-1`, managed with Terraform `>= 1.11` and the AWS provider `~> 6.0`. The shared building blocks are consumed from the public Terraform Registry, see [Shared modules](#shared-modules-from-the-terraform-registry). Releases are cut by [Release Please](#cicd), and a hub's release applies the platform ([docs/platform-workflows.md](docs/platform-workflows.md)). Contribution rules are in [CONTRIBUTING.md](CONTRIBUTING.md); the rules for coding agents are in [AGENTS.md](AGENTS.md).

## Jaws: the `jaws` CLI

Jaws 🦈 started as a static-site tool and now provisions every
kind of project here: sites, bots, research projects, Databricks
workspaces and mirrors. Every name it builds starts with `jaws`.

`jaws` is the Python CLI (Typer, managed with `uv`) that
provisions and publishes every site from one YAML file in its repository,
`jaws.yaml`. It wraps Terraform and S3: it renders the
bundled site stack in `stacks/site/` from that file and the tool
configuration (`config/`), runs
`terraform` against the shared state bucket, syncs built content and
invalidates CloudFront. Site repositories keep no Terraform. It ships as
the generic image, built from the `Dockerfile` with no configuration and
published by each release at `public.ecr.aws/<alias>/jaws` (see [Jaws's public image](#jawss-public-image)).
The reusable workflows this repository publishes run a platform's image, which is
built `FROM` that one and adds the platform's configuration; no image of this
repository's own carries any. The design is in
[#26](https://github.com/Jaws-Platform/jaws/pull/26).

| Command | Role it expects | What it does |
| --- | --- | --- |
| `validate` | none | Validate both files, render the stack, `terraform validate` offline |
| `plan` | `ci-plan` | Plan with the derived backend; writes the plan comment and `changes=true\|false` |
| `preview deploy --pr N --dist DIR`, `preview remove --pr N` | `ci-preview` | Publish or remove `previews/pr-N/` |
| `apply` | `ci-apply` | Init, plan, apply, write `outputs.json` |
| `publish --dist DIR [--environment prod\|dev]` | `ci-apply` | Sync content and invalidate the distribution |
| `release --dist DIR` | `ci-apply` | `apply` then `publish` |
| `outputs`, `config show` | `ci-plan` / none | Stack outputs as JSON; the effective tool configuration |
| `config env` | none | The account this run addresses, as `key=value` lines for a workflow's `GITHUB_OUTPUT` |
| `report plan-comment --exit-code N --plan FILE --subject S` | none | Render the branded plan comment from a saved plan log |
| `access render --out DIR [--base-registry DIR]` | none (`GH_TOKEN`) | Render `data-access/`'s variables and summary from `datasets/` and every project's file; refuses dropping a dataset that a handshake still names ([guide](docs/databricks.md#datasets-and-access)) |
| `destroy --yes` | `ci-apply` | Bot and research projects: destroy the stack (the records, dataset and task results buckets and the secret are kept; refuses while tasks run). A site: only the old stack of a site that is `moving`, with `--account management` (its distributions, certificates and old-zone records; the bucket stays) |
| `bot build --version vX.Y.Z` | none | Bot projects: download and verify the release asset, build and smoke-test the image (Docker) |
| `bot push --version vX.Y.Z` | `ci-release` | Push the image under the release tag; refuses an existing tag |
| `bot deploy --version vX.Y.Z [--restart]` | `ci-release` | Roll the bot to a pushed tag and follow the swap (waits for the game in progress) |
| `bot reconcile [--version vX.Y.Z] [--dry-run]` | `ci-release` | Build, push and deploy as needed; idempotent; what the release workflow runs |
| `bot status` | `ci-plan` or `ci-release` | Instance, versions, rollout status and running hours |
| `bot start`, `bot stop [--wait]` | `ci-release` | Start the stopped instance and wait for the bot; or drain it (the game in progress finishes, then the instance powers off). For a bot with running hours ([docs/lichess-bot.md](docs/lichess-bot.md#running-hours)), or any bot |
| `bot logs [--since D] [--follow]` | `ci-plan` | The container's CloudWatch logs |
| `bot secrets set\|check NAME` | the owner's shell | Write (no echo) or check a SecureString secret |
| `task run --script P --ref SHA [--profile NAME] [--instance-type T] [--market spot\|on-demand] [--max-hours N] [--campaign SLUG] [--out DIR] -- ARGS...` | `ci-task` | Bot and research projects with a `task-runner`: refuse a worst-case cost over the ceiling, then run one script on a fresh instance (spot under a price cap by default, on demand only as a launch fallback), stream it, copy its outputs, always terminate; exits with the script's code, or 75 on a spot interruption. With `monitoring.cost` configured, it writes the run's `started` and `finished` records to the billing bucket (a failed write is only a warning); `--campaign` tags the instance and volume `Campaign` |
| `task list` | `ci-plan` or `ci-task` | The project's running task instances (read-only) |
| `task terminate (--instance ID \| --run-id ID [--task-id ID] \| --all)`, `task sweep [--dry-run]` | `ci-task` | Terminate task instances; sweep those past their lifetime by hand (the guardrails also sweep every 5 minutes: `docs/monitoring.md`), writing a `swept` record for each |
| `cost report [--project NAME [--by workflow\|profile]] [--months N]` | the owner's shell | Monthly spend from Cost Explorer: one project by component (task spend split by workflow or profile), or every project plus the untagged spend by service ([docs/costs.md](docs/costs.md)) |
| `databricks doctor [--stage config\|live\|between\|after]` | `ci-plan` or `ci-apply` | Databricks projects: run the read-only checks against the live project and print the table ([docs/databricks.md](docs/databricks.md#doctor)) |
| `databricks credentials set\|check` | the owner's shell | Write (no echo) or check the Databricks service principal's client secret in SSM |
| `identity plan` | the owner's shell | Show what `aws.access` would change in IAM Identity Center (exit 2 if anything); refuses CI and any session but an owner's administrator in the management account ([docs/identity.md](docs/identity.md)) |
| `identity apply` | the owner's shell | Plan, show the changes and, once you type `yes`, apply that plan; needs a terminal ([docs/identity.md](docs/identity.md#running-it)) |
| `identity profiles [USER]` | the owner's shell | Print the `~/.aws/config` blocks (`<account>-admin`, `<account>-readonly`) for a user's grants ([docs/identity.md](docs/identity.md#daily-use)) |
| `accounts plan` | the owner's shell | Show what `aws.contacts`, `aws.primary_contact` and the accounts' own would change in the accounts' alternate contacts, by account and type, and primary contact, field by field (exit 2 if anything); refuses CI and any session outside the management account ([docs/accounts.md](docs/accounts.md)) |
| `accounts apply` | the owner's shell | Plan, show the changes and, once you type `yes`, apply that plan; needs a terminal ([docs/accounts.md](docs/accounts.md#running-it)) |
| `monitoring secrets set NAME`, `monitoring secrets check` | the owner's shell | Write (no echo) one of the monitoring stack's SecureStrings under `/<name_root>/monitoring/` (`grafana-admin-user`, `grafana-admin-password`, `slack/<channel>`), or list the missing ones ([docs/monitoring.md](docs/monitoring.md#secrets)) |
| `email plan` | `email-ci-plan` | Organizational email: compare `email` with the provider's mailboxes, aliases and domain checks, and write the plan comment and `changes=true\|false`. It writes nothing at the provider ([docs/email.md](docs/email.md)) |
| `email apply` | `email-ci-apply` | Plan, refuse what a plan refuses, then verify the domain and create, rename, alias, disable and enable mailboxes. It never deletes one. Run by a hub's release, last |
| `email status` | the owner's shell | The plan's view as tables, naming the mailboxes Jaws doesn't manage. Read-only |
| `email credentials set read\|write` | the owner's shell | Prompt (no echo) for the client ID, the client secret and a one-time grant code, refuse a credential with a `DELETE` or surplus scope, and store it in SSM ([docs/email.md](docs/email.md#credentials-and-the-scopes-to-grant)) |
| `email credentials check` | the owner's shell | Whether each email credential is stored and still works. It never prints a value |
| `config env --email` | none | Print `email=configured\|absent`, the gate of a hub's email jobs |
| Databricks projects: `validate`, `plan`, `apply`, `destroy --yes`, `outputs` | none, `ci-plan`, `ci-apply`, `ci-apply`, `ci-plan` | Run across the account and workspace stacks: config and live checks, a deferred or stale workspace plan, apply with a readiness wait and after checks, destroy that empties the catalog bucket first, both stacks' outputs merged |
| Mirror projects: `validate` | none | Check the file against the hub's entry, offline. A mirror has no stack, so every stack command refuses its file |
| `mirror plan` | `ci-plan` | Mirror projects: list the bucket, compare it with the files under the declared folders, and write the plan comment and `changes=true\|false`. It writes nothing to the bucket ([docs/mirrors.md](docs/mirrors.md)) |
| Private site projects: `validate` | none | Check the file against the hub's entry, offline. A private site has no stack, so every stack command refuses its file |
| `private-site deploy DIST` | `ci-sync` | Private site projects: find the distribution by the site's domain, scan the built site in `DIST`, upload what changed to `prod/`, remove what is gone and invalidate the changed paths. Only the project repository's `main` can assume the role ([docs/private-sites.md](docs/private-sites.md)) |
| `mirror sync` | `ci-sync` | Mirror projects: upload the added and changed files, then remove the keys the repository no longer has, and write the run summary. Only the project repository's `main` can assume the role |

Every command checks that the credentials are the role it expects, that the
built site and bucket exist, and that the Terraform in the image is the
version this release is built with (`src/jaws/product.yaml`), before touching anything. Failures exit 1
(Terraform or AWS), 2 (configuration) or 3 (preflight). Run artifacts and a
debug log go to `./.jaws/`.

```sh
uv sync                                  # the CLI and its dev tools
uv run jaws --help
uv run ruff check && uv run mypy && uv run pytest
docker build --build-arg "TERRAFORM_VERSION=$(yq -r .terraform.version src/jaws/product.yaml)" -t jaws:local .   # the generic image
```

### Reusable workflows for site repositories

Site repositories do not run the image themselves. A project calls the hub's copy
of the reusable workflows this repository publishes, at `@live`; the hub's copy
calls the workflows here, pinned to an exact tag that the hub's upgrade workflow
(`platform-upgrade.yml`) bumps. Every
workflow here runs the platform's image, which the hub's caller names, and no
other: none runs an image of this repository's own. The workflows from the takeover's cleanup on
require the platform's identity (`platform-image`, `account-id` and `name-root`),
so a project still pinned to an earlier release keeps that release's behavior and
takes no newer one until it switches to its hub.

That holds because each reusable workflow checks this repository out at its
own commit, `job.workflow_sha`, and the next step stops the job unless the
checkout is at exactly that commit. (`github.job_workflow_sha` is empty inside
a reusable workflow, and a checkout without a ref falls back to `main`; a
consumer pinned to v0.50.0 or earlier therefore runs `main`'s action and
image tag, whatever it pinned.)

| Workflow | Calls | Caller needs |
| --- | --- | --- |
| `site-plan.yml` | `validate`, then `plan`, and posts the sticky plan comment | `platform-image`, `account-id` and `name-root` (and a `check-prefix`); optionally `plan-role-arn`; `id-token: write`, `pull-requests: write`; optionally `app-client-id` and the `app-private-key` secret |
| `site-preview.yml` | `preview deploy` on open/synchronize/reopen, `preview remove` on close, and the sticky preview comment | `artifact`, `platform-image`, `account-id` and `name-root` (and a `check-prefix`); optionally `preview-role-arn`; the same permissions and optional app inputs |
| `site-release-please.yml` | Release Please with the release bot; outputs `release_created` and `tag` | the `RELEASE_BOT_CLIENT_ID` and `RELEASE_BOT_PRIVATE_KEY` secrets, passed by name (`secrets: inherit` only reaches callers in the Jaws-Platform organization); its job runs in the caller's `release` environment, so they can be that environment's secrets |
| `site-deploy.yml` | `release` in the caller's `prod` environment at the tag | `artifact`, `tag`, `platform-image`, `account-id` and `name-root` (and a `check-prefix`); optionally `apply-role-arn`; `id-token: write` |
| `mirror-plan.yml` | `mirror plan`, and posts the sticky plan comment; pull requests only | `platform-image`, `account-id` and `name-root` (and a `check-prefix`); `id-token: write`, `pull-requests: write`; optionally `app-client-id` and the `app-private-key` secret |
| `mirror-sync.yml` | `mirror sync`, for a push to the default branch, at its head only | `platform-image`, `account-id` and `name-root` (and a `check-prefix`); `id-token: write` |
| `private-site-deploy.yml` | `private-site deploy`, for a push to the default branch, at its head only | `artifact`, `platform-image`, `account-id` and `name-root` (and a `check-prefix`); `contents: read`, `id-token: write` |

**In a hub.** A project calls the hub's copy of each workflow at `@live` and
names no version. The hub's caller spells the platform's identity
(`platform-image`, `account-id`, `name-root`) and a `check-prefix`, and the run
then derives every role ARN from the identity, resolves `current` once, and
names the hub commit in the comment's footer. The identity is required: no
workflow runs without it. See
[docs/platform-workflows.md](docs/platform-workflows.md).

Every job uploads `.jaws/` (the debug log, plan text and
comment files) as an artifact. A site's preview workflow is a build job plus
one call to its hub's copy, for example `Example-Hub/platform`'s, at
`@live`; the hub's copy spells the identity and the comments App's ID itself:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, closed]
jobs:
  build:
    if: github.event.action != 'closed'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: astral-sh/setup-uv@v7
      - run: uv sync --frozen && uv run zensical build --strict --clean
      - uses: actions/upload-artifact@v4
        with: { name: site, path: site }
  preview:
    needs: build
    if: always() && !cancelled()
    uses: Example-Hub/platform/.github/workflows/site-preview.yml@live
    with:
      artifact: site
    secrets:
      app-private-key: ${{ secrets.COMMENTS_APP_PRIVATE_KEY }}
    permissions: { contents: read, id-token: write, pull-requests: write }
```

### Jaws's public image

The generic image is the `generic` target of the `Dockerfile`: every stack and no
configuration, for linux/amd64. It is published at
`public.ecr.aws/<alias>/jaws:vX.Y.Z`, the repository variable `JAWS_PUBLIC_IMAGE`.

Each release publishes it, in the `publish` environment, with the role in the
repository variable `JAWS_PUBLISH_ROLE_ARN` (`release-infra/`). Until both variables
are set, the release skips it with a notice. Only a tag on `main`'s history is
published: the check fails on any other. The prune after each publish runs the
workflow's own script, never the tag's.

Pin it by tag and digest, as the job's summary prints them
(`public.ecr.aws/<alias>/jaws:vX.Y.Z@sha256:...`). A platform's image is `FROM` that,
plus `COPY config/ /etc/jaws/config/` and `COPY datasets/ /etc/jaws/datasets/`.

ECR Public has no lifecycle policies, so until v1 each publish keeps the newest
`JAWS_PUBLIC_IMAGE_KEEP` release versions (default 10) and deletes the rest, untagged
images included. At today's pace a version lasts about two days, so pin a recent one.
`all` keeps every version; the owner sets it at v1, once Jaws has consumers with
maintenance contracts.

A published tag is never replaced, and a re-publish (`workflow_dispatch` with a `tag`)
fills in a missing one, a pruned one included. A refilled tag is a new build with a new
digest, so a pin by the pruned version's digest stays broken until it moves to the new
one. Tags cut before the generic image are never published.

### Bot projects

A repository whose `jaws.yaml` has `components` (one
`container-image` and one `lichess-bot`) instead of `domain` and `site` is a
bot project. `validate`, `plan`, `apply` and `outputs` work on it with the
bot stack, `stacks/bot`. That stack holds the image repository, a VPC with
public subnets and no NAT, the records bucket and the bot instance, all from
the library at the same pin. The `bot` commands build, push and roll out
images.

A hub plans the bot's stack on each of its pull requests (its `Bot plan` job)
and applies it by hand (its `Bot apply` workflow,
[docs/platform-workflows.md](docs/platform-workflows.md)). An apply can replace the
instance and end the game in progress, so it is never automatic. The bot
repository's own release workflow calls `container-release.yml`, which runs
`bot reconcile` with the bot's release role. The full guide, with every
field, the rollout guarantees, the game-records layout, costs and a
runbook, is [docs/lichess-bot.md](docs/lichess-bot.md). A note for the bot's
own README is in the platform's runbook, in its hub.

A bot project can also add a `task-runner` component: its CI jobs then run
long, CPU-bound scripts (an engine SPRT, a match series) on dedicated,
ephemeral EC2 instances, a 64-core `c8a.16xlarge` on spot by default,
through the reusable `remote-task.yml` workflow. The guide, with the caller,
the task script contract, spot pricing and interruptions, the security
model, the leak guards, costs and a runbook, is
[docs/remote-tasks.md](docs/remote-tasks.md). Task **profiles** add other
kinds of instance with their own image, disk, market and vCPU budget, such
as on-demand NVIDIA GPU instances for training (`profile: gpu`), or one
profile per workflow (`profile: sprt`).

`dataset` components keep data that must outlive a run, such as NNUE
training data, in kept-forever, append-only S3 buckets that task instances
can add to: [docs/datasets.md](docs/datasets.md). A dataset can also be
versioned, expire named prefixes, and protect prefixes from overwriting, all
as approved in the project's entry in `config/projects.yaml`.

### Research projects

A repository with only `dataset` and `task-runner` components (no image, no
bot) is a research project, such as a GPU training project. It uses the same
stack with the bot parts switched off, and its CI roles get `compute/*`
instead of `container/*`. What it may ask for (its entry in
`config/projects.yaml`) and the $50 per-task cost ceiling (`config/bots.yaml`)
are central guardrails. Onboarding, the
`task-artifact` helper, resuming a training across runs, costs and destroy:
[docs/research-projects.md](docs/research-projects.md).

### Databricks workspaces

A repository whose only component is a `databricks-workspace` is a Databricks
workspace project. Two stacks (`stacks/databricks-account`, then
`stacks/databricks-workspace`) give it a customer-managed VPC with a NAT
instance, a workspace on the owner's Databricks-on-AWS account, its own Unity
Catalog catalog and bucket, and central compute policies. Preflight checks run
before, between and after the stacks, and every run appends event records to
S3. A hub's pull request plans both stacks (its `Databricks plan` job), and its
**Databricks apply** workflow applies or destroys them by hand
([docs/platform-workflows.md](docs/platform-workflows.md)). One-time
setup, the checks and the runbook, costs and known gaps:
[docs/databricks.md](docs/databricks.md).

### Mirror projects

A repository whose file has a `mirror` section, and nothing else, is a mirror
project: a private, versioned bucket whose current objects are kept equal to
folders of the repository. It has no stack. The foundation builds its bucket
and its two roles from the hub's entry, so no hub run reads the repository, and
it may be private. The project's own workflows call `mirror-plan.yml` on pull
requests, which comments what merging would add, change and remove, and
`mirror-sync.yml` on its default branch, which does it. Neither role can delete
a version or change the bucket. The file, the entry, who can do what, and how
to read a prior version: [docs/mirrors.md](docs/mirrors.md).

### Private site projects

A repository whose file has a `private_site` section, and nothing else, is a
private site: a static site that only signed-in members of its group may read,
served by CloudFront at its own domain behind an edge function that checks the
platform's Cognito sign-in (password and TOTP). It has no stack. The foundation
builds its bucket, distribution and sync role from the hub's entry, which also
holds its domain and its users. The project's workflow builds the site and calls
`private-site-deploy.yml`, and a mirror's `readers` can grant it folders. The
onboarding order (the first private site goes in a later hub release than the
upgrade), the sign-in, who can do what and giving one up:
[docs/private-sites.md](docs/private-sites.md).

### The pull request comments

The plan and preview comments are the product's face in a site repository, so
the CLI renders them (`report.py`) as one branded card rather than raw plan
text: a centred **Jaws** header naming the site, one
GitHub alert that carries the verdict, the detail a reviewer needs without
expanding anything, the full Terraform output folded away, and a footer with
the tool version, the commit and the workflow run. The alert is conditional
on what the plan found:

| Plan result | Alert | Shown without expanding |
| --- | --- | --- |
| No changes | `NOTE`: merging will not touch AWS | nothing else |
| Changes | `WARNING` with the add/change/destroy counts | a counts table and a per-resource action table |
| Any destroy or replace | `CAUTION` naming how many resources are destroyed or replaced | the same tables, with 🗑️ and ♻️ rows to check |
| Plan failed | `CAUTION` | the Terraform output, already expanded |

The resource table lists at most 40 resources (the rest are in the full
output) and the whole comment is kept under 60000 bytes (the release's
`PLAN_COMMENT_MAX_BYTES`), truncating the plan text from the head. A hub's
`Terraform plan` job renders its comment with the same code (`jaws platform plan`), so the
foundation plan and the site plans look the same.

**Who posts the comment.** By default the sticky comment is authored by
`github-actions[bot]`. Pass `app-client-id` (and the `app-private-key`
secret) to `site-plan.yml` and `site-preview.yml`, and the workflows mint a
short-lived installation token for the platform's comments
App and post as it, with the app's name and avatar. A hub's caller sets both:
the App's client ID as a literal, and the key from the site's
`COMMENTS_APP_PRIVATE_KEY` secret, which the site passes by name: a reusable
workflow reads only the secrets its caller passes. The app needs only
*Pull requests: read and write* and has to be installed on every repository
that posts. If the token cannot be minted the step warns and the comment
falls back to `github-actions[bot]`. A comment that already exists on a pull
request keeps its original author; the app shows up on new pull requests.
A platform passes its own comments App the same way, with `app-client-id` and
the `app-private-key` secret, and the comments carry that App's name.

The release workflow (`workflow_dispatch` with a `tag`) can re-publish the
image for an existing tag without cutting a release.

## Accounts

A platform's account registry is the `aws` section of its tool configuration
(`config/aws.yaml`). Each account has a free-form name, a type (`management`,
`development`, `staging` or `production`; at most one is `management`) and its
ID. `primary` names the one account Jaws builds in, with its owner's admin role
(`admin_role_arn`), which the hardened bucket policies exempt. The tests'
fixture, `tests/fixtures/platform/aws.yaml`, has three accounts:

```yaml
aws:
  primary: production
  accounts:
    management:
      type: management
      account_id: '111111111111'
    production:
      type: production
      account_id: '222222222222'
      admin_role_arn: arn:aws:iam::222222222222:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef
    development:
      type: development
      account_id: '333333333333'
```

A platform whose GitHub organizations each have their own accounts groups the
registry by organization instead, under `organizations`: the same names as the
owners in `config/projects.yaml`, and under each, its accounts by type. The key
is the account's type, so an account doesn't repeat it, and it is named
`<organization>/<type>` in `primary` and in the grants of `aws.access`. A
registry uses `accounts` or `organizations`, never both, and the rules above
hold across every organization: distinct IDs and one management account.

```yaml
aws:
  primary: Example-Org/production
  organizations:
    Example-Org:
      management:
        account_id: '111111111111'
      production:
        account_id: '222222222222'
        admin_role_arn: arn:aws:iam::222222222222:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_0123456789abcdef
      development:
        account_id: '333333333333'
    Other-Org:
      development:
        account_id: '123456789012'
```

Moving a registry from `accounts` to `organizations` changes no resource: the
foundation reads both, and Identity Center grants by account ID. It renames the
profiles `jaws identity profiles` prints ([docs/identity.md](docs/identity.md)).

The rest of the tool configuration describes what Jaws builds in the primary
account: the name root (`context.name_root`, `jaws` in the fixture), the state
bucket, the image repositories and the zone. Jaws builds nothing in the
registry's other accounts, and no run goes there: the organization's management
account holds what the platform's owner keeps in its hub, such as its own access
and its billing export. A run never chooses an account, and every workflow builds
its role ARNs from the platform's identity (`platform-image`, `account-id` and
`name-root`), which `jaws platform check` holds to this configuration.

Projects choosing their own environments and accounts from the registry is
planned ([#294](https://github.com/Jaws-Platform/jaws/issues/294)); today every
project is built in the primary account.

Two tags are the tool's, never the project file's: every stack the tool
renders and every task instance it launches gets `Organization` (the GitHub
organization or user the project is registered under in `config/projects.yaml`;
for the platform's own stacks, the platform's organization, its hub's
`context.organization`) and `ManagedBy` (`context.managed_by`,
`JAWS` by default). A project file may not state either, nor any of the
platform's own tags ([docs/tagging.md](docs/tagging.md)).

Credentials must belong to the primary account, even where the role check
is skipped (`JAWS_SKIP_ROLE_CHECK`), so a secret or a stack is never written
into another account by an admin profile left active. The foundation's plan
stops the same way (`foundation/config.tf`).

### Access to the accounts: `aws.access`

The same section can also say who may sign in to these accounts, through IAM Identity Center, and as which role: `aws.access.users` maps an Identity Center user name to a person's names and email, whether they are an `owner`, and their `grants` (an account name, or `<organization>/<type>` in a grouped registry, to `administrator` and `read_only`); `aws.access.roles` optionally sets each role's `name` and `session_duration` (`AdministratorAccess` for 1 hour and `ReadOnlyAccess` for 8 hours by default), and `aws.access.region` the instance's region. It is optional. The owner applies it from their shell with `jaws identity plan` and `jaws identity apply`; no CI role or workflow can. Every key, rule and refusal, onboarding and the migration off a hand-written `owner/owner-access/` root are in [docs/identity.md](docs/identity.md).

### Alternate contacts: `contacts`

AWS keeps three alternate contacts for every account, `billing`, `security` and `operations`, and sends its billing, security and operational notices to them as well as to the root email. The registry can describe them, opt-in: `aws.contacts` is the platform's default for every account, and an account's own `contacts` (beside its `account_id`, in either registry shape) overrides it one type at a time. An account's contact of a type is its own, else the default, else unmanaged, and an unmanaged type is never read, written or cleared. A set type needs all four fields AWS requires, within its limits: `name` (64 characters), `title` (50), `email` (254) and `phone` (25; digits, spaces and `+ - ( )`). An unknown type or field is refused, and so is a type set to `null`, which stays free for an explicit deletion should one ever be needed: removing a type from the configuration stops managing it and leaves its value in AWS. Contacts are a platform's own values, so they live in its hub's `config/`, never in this repository; the fixture shows the block with example values.

```yaml
aws:
  contacts:
    security:
      name: Security Team
      title: Security
      email: security@example.com
      phone: '+1-555-0101'
  accounts:
    production:
      type: production
      account_id: '222222222222'
      contacts:
        operations:
          name: On-call
          title: Operations
          email: ops@example.com
          phone: '+1-555-0102'
```

`jaws validate` checks the block. The owner applies it from their shell with `jaws accounts plan` and `jaws accounts apply`, from the organization's management account, once trusted access for AWS Account Management is on; no CI role or workflow can. The stack, the one-time step and the commands are in [docs/accounts.md](docs/accounts.md).

### Primary contact: `primary_contact`

Every account also has one primary contact, its full name, company, website, mailing address and phone, which AWS uses for account verification, recovery and business correspondence. The registry can describe it, opt-in: `aws.primary_contact` is the platform's default for every account, and an account's own `primary_contact` (in either registry shape) **replaces it whole**, never field by field, so every account's contact reads complete in the configuration and the plan. With neither, Jaws never reads, writes or changes an account's primary contact. `full_name` (50 characters), `address.line1` (60), `address.city` (50), `address.postal_code` (20), `address.country_code` (two capital letters, ISO 3166-1 alpha-2) and `phone` (20; digits, spaces and `+ - ( )`) are required; `company_name` (50), `website_url` (an `http(s)://` URL, 256), `address.line2` and `address.line3` (60), `address.district_or_county` and `address.state_or_region` (50) are optional, and AWS writes the record whole, so an optional field left out is cleared in AWS. An unknown key is refused. AWS cannot delete a primary contact, so there is no way to: removing the block stops managing it and leaves its value in AWS. Names, addresses and phone numbers are personal data and live in the hub's `config/`; the fixture shows the block with example values.

```yaml
aws:
  primary_contact:
    full_name: Example Owner
    company_name: Example Co
    website_url: https://example.com
    address:
      line1: 1 Example Street
      city: Example City
      state_or_region: CA
      postal_code: '00000'
      country_code: US
    phone: '+1-555-0100'
  accounts:
    production:
      type: production
      account_id: '222222222222'
      primary_contact: { ... }   # replaces the default whole
```

`jaws accounts plan` and `apply` manage it beside the alternate contacts, and the plan shows the old and new value of every field it changes ([docs/accounts.md](docs/accounts.md#the-primary-contact)).

## Shared modules from the Terraform Registry

This stack is a consumer of the nine Jaws module families, published to the public Terraform Registry from `Jaws-Platform/terraform-aws-jaws-<family>`. Each is open source under MIT, versioned with semver on its own, and released with the same Release Please flow as this repo. Consuming them here, the same way any third party would, is deliberate: Jaws eats its own dog food, so the modules are exercised in production before anyone else depends on them.

| Family | Modules used here | Where |
| --- | --- | --- |
| [`Jaws-Platform/jaws-foundation/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-foundation/aws) | `context` (the tag set applied through `default_tags`), `tfstate-bucket` (the shared state bucket), `service-linked-role`, `private-bucket` (bot records and task results) | `foundation/`, `stacks/bot/`, `monitoring/`, `release-infra/` |
| [`Jaws-Platform/jaws-ci/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-ci/aws) | `ci-plan-role`, `ci-preview-role`, `ci-apply-role`, `ci-release-role` and `ci-task-role`, each with policies from the `ci-policies` catalog, and `github-oidc-role` (the publishing role) | `foundation/`, `release-infra/` |
| [`Jaws-Platform/jaws-static-site/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-static-site/aws) | The root module (the site stack), `site-bucket` (one S3 bucket per site, `jaws-<project>`), `hosted-zone` (the platform's zone, for example `example.com`, its CAA record and the GitHub Pages verification TXT record) | `stacks/site/`, `foundation/` |
| [`Jaws-Platform/jaws-lichess-bot/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-lichess-bot/aws) | `container-instance` (the bot), `ecr-repository` (bot images, and the private repository for the `jaws` CLI image) | `stacks/bot/`, `foundation/ecr.tf` |
| [`Jaws-Platform/jaws-research/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-research/aws) | `task-runner` (one per task profile), `dataset-bucket` | `stacks/bot/` |
| [`Jaws-Platform/jaws-network/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-network/aws) | `vpc`, `nat-instance` | `stacks/bot/`, `stacks/databricks-account/`, `monitoring/` |
| [`Jaws-Platform/jaws-databricks/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-databricks/aws) | The twelve `databricks-*` modules: the account baseline and shared datasets, each project's workspace, catalog and compute policies, who may read each dataset, and the billing export job | `foundation/databricks.tf`, `foundation/monitoring.tf`, `stacks/databricks-account/`, `stacks/databricks-workspace/`, `data-access/` |
| [`Jaws-Platform/jaws-monitoring/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-monitoring/aws) | The root module (the billing normalizer and the monitoring node: the monitoring stack), `billing-bucket` (the billing bucket) | `monitoring/`, `foundation/monitoring.tf` |
| [`Jaws-Platform/jaws-private-site/aws`](https://registry.terraform.io/modules/Jaws-Platform/jaws-private-site/aws) | The root module (one private site: its bucket, app client, edge function and distribution), `user-pool` (the platform's sign-in: one Cognito user pool, `<name_root>-sign-in`, at `sign-in.<zone>`, with a group per private site) | `foundation/private-sites.tf`, `foundation/sign-in.tf` |

Until Jaws 0.66 these were one library on the Terraform Registry, now deprecated at its last version, 0.29.0. Version 0.1.0 of each family holds the same module code, so the move changed no resource.

The root module itself creates no resources directly. It is the composition: identity, the projects it reads from `config/projects.yaml`, module calls, and outputs.

Module sources look like this, with an exact `version` on every block:

```hcl
module "site_bucket" {
  for_each = local.projects
  source   = "Jaws-Platform/jaws-static-site/aws//modules/site-bucket"
  version  = "0.2.0"

  project = each.key
}
```

Versions are pinned exactly, not with `~>`, because Terraform records provider versions in `.terraform.lock.hcl` but not module versions; an exact pin is the only way two applies of the same commit resolve the same code. Every pin of a family (in `foundation/`, the stacks under `stacks/`, `data-access/`, `monitoring/` and `release-infra/`) is always bumped together, and so is that family's entry in `src/jaws/product.yaml`.

**Upgrading.** When a family publishes a release, Dependabot's Terraform ecosystem opens a `chore(deps)` PR bumping its pins. Read the family's changelog entry (`CHANGELOG.md` in `Jaws-Platform/terraform-aws-jaws-<family>`) and merge. The change reaches a platform when its hub upgrades to the next release of this repo: the hub's plans show what the new version changes in AWS, and its release applies it ([docs/platform-workflows.md](docs/platform-workflows.md)). While a family is on `0.x`, a breaking change bumps the minor version and is marked `!` in its changelog.

## Layout

The foundation Terraform stack lives in `foundation/`; every `.tf` path below
is relative to it. The repository root holds the `jaws`
CLI. A platform's tool configuration, which the stack and the CLI share, lives in
its hub ([design](https://github.com/Jaws-Platform/jaws/pull/26); [its
files](#the-tool-configuration-config)).

| Path | Owns |
| --- | --- |
| `versions.tf`, `providers.tf`, `context.tf` | Terraform and provider constraints, region, identity, and the registry `context` module whose tags are applied through `default_tags` |
| `backend.tf` | S3 backend with native lockfile locking (no DynamoDB); `jaws platform` writes its settings from `state` |
| `config.tf` | A platform's tool configuration as the foundation reads it (`/etc/jaws/config` in its image, or `config_path`): the primary account, every onboarded project (`local.registry`), and the check that the credentials are the primary account's |
| `state.tf` | The shared state bucket (`tfstate-bucket` module) |
| `oidc.tf` | GitHub OIDC provider (data source; created outside this stack, by hand at a platform's bootstrap; destroying the stack that owns it removes the provider every CI role trusts) |
| `dns.tf` | The hosted zone, its CAA record and the zone owner's TXT records (`hosted-zone` module) |
| `ci-roles.tf` | The foundation's own plan and apply roles, and the data access stack's (`ci-plan-role` and `ci-apply-role` modules) |
| `ecr.tf` | The ECR repository for the old infra CLI image (`ecr.repository` in `config/tool.yaml`, optional: a platform without it has none) and, with a hub, for the hub image (`platform.hub.image`), the hub image's builds (`sha-<commit>`, the newest ten kept) and `current`, and who pulls and pushes them |
| `src/jaws/`, `tests/`, `pyproject.toml` | The infra CLI, its tests and its `uv` project |
| `stacks/site/` | The site stack the CLI renders for each site, pinned to the static-site module family like any consumer |
| `stacks/bot/` | The bot stack the CLI renders for each bot or research project: ECR repository, VPC, records bucket, bot instance (the image and bot are off for a research project), task runner and dataset buckets |
| `src/jaws/kinds/lichess_bot/` | The harness Dockerfile and entrypoint of the bot image |
| `bots.tf` | The bot and research projects' roles (types `bot` and `research` in `config/projects.yaml`): plan and apply roles, a release role for bots, and a task role where the project's entry lists instance types |
| `docs/lichess-bot.md` | The bot projects guide |
| `docs/remote-tasks.md`, `docs/datasets.md`, `docs/research-projects.md`, `docs/costs.md` | Task instances, dataset buckets, research projects, and cost reports |
| `docs/databricks.md` | Databricks workspace projects: setup, checks, apply and destroy, layout, costs, known gaps and the runbook |
| `mirrors.tf`, `src/jaws/mirror.py`, `docs/mirrors.md` | Mirror projects (type `mirror`): the bucket and the plan and sync roles; the file's model and the sync engine; the guide |
| `foundation/email.tf`, `src/jaws/email/`, `docs/email.md` | Organizational email: the zone's mail records and the two roles (`foundation/email.tf`); the section's catalog, the provider interface, the reconcile, the Zoho adapter and the credentials; the guide |
| `foundation/sign-in.tf`, `foundation/private-sites.tf`, `src/jaws/private_site.py`, `docs/private-sites.md` | Private sites (type `private-site`): the platform's user pool and sign-in domain; each site's bucket, distribution, edge function and sync role; the file's model and the deploy; the guide |
| `docs/monitoring.md` | The monitoring stack: configuration, applies, the owner's setup, Grafana, the schedule, alerts, recovery, new providers and channels, costs |
| `monitoring.tf` | The billing bucket, the Databricks billing job and the monitoring stack's CI roles, with `config/monitoring.yaml`'s `monitoring` section |
| `stacks/databricks-account/`, `stacks/databricks-workspace/`, `foundation/databricks.tf` | The two stacks of a Databricks project; the metastore, audit log delivery and each Databricks project's roles (type `databricks` in `config/projects.yaml`) |
| `Dockerfile` | The CLI image: `generic`, the one target (the CLI, a pinned Terraform, every stack with modules and providers vendored: `stacks/*` and the platform's own, without backends; no configuration) |
| `.github/actions/terraform-init` | `terraform init` with a retry for the registry's lag after a library release |
| `.github/workflows/platform-*.yml` | A hub's workflows: its pull requests, its release, rollback, by-hand applies, the data access sweep and the upgrade PR ([docs/platform-workflows.md](docs/platform-workflows.md)) |
| `.github/actions/platform-*` | Shared steps of a hub's runs: the role, one build per run, the base and the build, the project file, and the moves of `current` and `live` |
| `projects.tf` | The sites (type `site` in `config/projects.yaml`), each fed to the registry `site-bucket`, `ci-plan-role`, `ci-preview-role` and `ci-apply-role` modules |
| `outputs.tf` | Values the project repos and this repo's CI consume |
| `registry/` | Derives the onboarded datasets from a platform's `datasets/` (each platform name, bucket and URL), tested against the CLI's derivation |
| `scripts/apply-repo-settings.sh` | GitHub repository settings and the `main` ruleset |
| `data-access/` (root) | The reconcile: binds and grants each agreed dataset handshake, planned on a hub's pull requests and applied by its sweep ([docs/platform-workflows.md](docs/platform-workflows.md); [guide](docs/databricks.md#datasets-and-access)) |
| `monitoring/` (root) | The monitoring stack: the billing normalizer, the monitoring node and its watchdog, in a VPC of its own; planned on a hub's pull requests and applied by its release after the foundation ([docs/platform-workflows.md](docs/platform-workflows.md); [docs/monitoring.md](docs/monitoring.md)) |
| `release-infra/` (root) | Jaws's release infrastructure: the ECR Public repository `jaws` and the role that publishes the image to it, applied only by the owner, never by CI ([release-infra/README.md](release-infra/README.md)) |

### The tool configuration: `config/`

A platform's `config/`, in its hub, is one YAML document split across files: each
file holds some of the top-level sections, and a section lives in one file only (the CLI and the
foundation both refuse a section defined twice). One file holding every section
is also accepted, as the tests' fixtures do. The CLI reads `./config` by
default; `--config` and `JAWS_CONFIG` take the directory or one file, and
a platform's image holds it at `/etc/jaws/config` (the generic image
holds none). The tests' neutral fixture, `tests/fixtures/platform/`, has the same
files; its values are in the table.

| File | Sections |
| --- | --- |
| `aws.yaml` | `aws`: the account registry, and `primary`, the account jaws builds in ([Accounts](#accounts)); the fixture's is `production`, `222222222222` |
| `projects.yaml` | `projects`: every onboarded project, by GitHub owner, with its type, repository and central guardrails ([Projects registry](#projects-registry)) |
| `terraform.yaml` | `state` (the state bucket, its region and key template): the fixture's `jaws-terraform-state-222222222222`, in `us-east-1` |
| `tool.yaml` | `context` (name_root, organization, owner, managed_by: the fixture's `jaws`, `Example-Platform`, `example-owner` and `JAWS`), `ecr` (the old CLI image's optional repository, the fixture's `jaws-cli`, and the lifecycle of the bot images' repositories) |
| `sites.yaml` | `dns` (the Route 53 zone, the fixture's `example.com`, and its own TXT records) |
| `platform.yaml` | `platform` (the repositories whose own workflows plan and apply the platform, which its roles trust, and the hub) |
| `bots.yaml` | `bot` (the bot runtime: AMIs, availability zones, records prefix, `asset_wait`), `tasks` (remote tasks: Rust toolchain, images, `limits`, `max_run_cost_usd`; the fixture's ceiling is $50 a run) |
| `databricks.yaml` | `databricks` (`enabled`, the account, service principal, metastore, compute policies and `shared_host_url`) |
| `monitoring.yaml` | `monitoring` (the monitoring node's `instance_type`, `ami`, `domain`, `snapshots` and off-hours `schedule`, the fixture's `grafana.example.com`; `cost`: the billing bucket (the fixture's `jaws-billing-222222222222`), its providers, `budgets` (total, per provider, project and account) and the anomaly floor; `slack`: the channels' webhook parameters and the alert routes; `thresholds` overrides; `alerts` turned on or off). Platform-owned: no project file can set it |
| `email.yaml` | `email` (organizational email on the zone: the `provider`, the `domain`, `mailboxes`, `aliases`, `spf`, `dmarc` and the provider's block, the fixture's `zoho` organization `10000001` on `example.com`). With it the foundation publishes the domain's MX, SPF, verification, DKIM and DMARC records in the zone and builds the `email-ci-plan` and `email-ci-apply` roles. Optional: without it, none of that exists |

The CLI reads these files as YAML 1.2 does, as the workflows' `yq` does: only
`true` and `false` are booleans, so a key such as `on:` stays the string `on`.
Terraform's `yamldecode` follows YAML 1.1 there and reads a bare `on:` and
`off:` as the keys `"true"` and `"false"`, so `monitoring/` reads the
schedule's `on` and `off` under either name.

## Tags

Every AWS resource this tool manages carries the same six tags, plus the platform's own (`context.tags`), through the provider's `default_tags` (and set explicitly on task instances, which `RunInstances` does not tag by default). [docs/tagging.md](docs/tagging.md) is the tagging strategy: where each tag comes from, and why names and access never depend on `Organization` or `ManagedBy`.

| Tag | Value | Links the resource to |
| --- | --- | --- |
| `Organization` | the GitHub organization or user that owns the project's repository, as registered in `config/projects.yaml`, e.g. `Braveheart-Chess`; for the platform's own stacks, the platform's organization (its hub's `context.organization`, e.g. `Example-Platform`) | whose project it is |
| `Project` | the project's kebab-case name, e.g. `braveheart`; the name root (`jaws`) for the foundation stack | the project that owns it (the CI roles' IAM policies also key on it) |
| `Environment` | `prod` | the deployment environment |
| `Repository` | the project's `owner/repo` | the repository whose code it serves |
| `ManagedBy` | `JAWS` by default | this tool, which provisions and changes it |
| `Owner` | `example-owner` | the person responsible for it |

Project files state `Project`, `Environment`, `Repository` and `Owner`; the CLI cross-checks the first three against the rest of the file and adds `Organization` and `ManagedBy` itself (a file that states either is refused). Names come from `context.name_root` (`jaws`), never from a tag. The foundation stack gets the same set from the library's `context` module. Components add `Component`, `Purpose` and `Lifecycle` where they apply. These tags are the cost allocation tags `cost report` groups by; [docs/costs.md](docs/costs.md) lists which must be active.

## State bucket and key convention

Every jaws stack keeps its state in `jaws-terraform-state-<account-id>` under the key

```
project=<project>/env=<env>/<project>-<env>.tfstate
```

For example this stack uses `project=infra/env=prod/infra-prod.tfstate`, and the main site would use `project=main-site/env=prod/main-site-prod.tfstate`. Terraform writes the lock beside it as `<key>.tflock`. The bucket has versioning, SSE-S3, Block Public Access, `BucketOwnerEnforced` ownership, `prevent_destroy`, and a hardened bucket policy:

- each state prefix is reachable only by the CI roles listed for it (`state.tf`): a project's plan role reads `project=<key>/` and may write only `.tflock` objects there, its apply role reads and writes it, and this stack's key is limited to this repo's two roles;
- nothing outside those prefixes is reachable, and bucket configuration (the bucket policy included) cannot be changed, except by the break-glass principals in `local.bucket_admin_principal_arns`: the owner's admin role (console and CLI; see the platform's runbook, in its hub), the account root user (emergencies) and this repo's apply role. The account has no IAM users.

Every statement is a deny matched on `aws:PrincipalArn`, so it grants nothing: it stops any other principal in the account, including ones with `s3:*` on `*`, from reading or rewriting state. The statements are documented in the library's [`tfstate-bucket` README](https://github.com/Jaws-Platform/terraform-aws-jaws-foundation/tree/main/modules/tfstate-bucket#hardened-bucket-policy).

## Projects registry

`config/projects.yaml` is the one place a project is onboarded: every site, bot,
research project, Databricks workspace, mirror and private site. Projects are grouped by the GitHub
account that owns their repository, an organization or a user, which states its
numeric ID once:

```yaml
projects:
  Braveheart-Chess:                  # the GitHub owner
    owner_id: "<owner-id>"            # gh api users/<owner> --jq .id
    projects:
      braveheart-trainer:            # the key: kebab-case, unique across owners
        description: The trainer for Braveheart's NNUE nets, with bullet on GPU instances
        type: research               # site, bot, research, databricks, mirror or private-site
        repository: braveheart-trainer
        repository_id: "<repository-id>"  # gh api repos/<owner>/<repo> --jq .id
        # trust_name_subject: true       # only while it still issues GitHub's name subject form
        instance_types: [c8a.xlarge, g6.xlarge, g6.2xlarge, g6e.xlarge]
        task_profiles: [cpu, gpu]
        datasets:
          jaws-braveheart-trainer-nets:
            prefix: data/
            versioning: true
```

`type` decides what the foundation gives the project:

| Type | Gets |
| --- | --- |
| `site` | a site bucket and plan, preview and apply roles (`projects.tf`), with its `domain` |
| `bot` | the bot stack's roles, a release role included (`bots.tf`) |
| `research` | the bot stack's roles without a release role, with `compute/*` instead of `container/*` (`bots.tf`) |
| `databricks` | Databricks plan and apply roles (`databricks.tf`); needs its `databricks` entry |
| `mirror` | a mirror bucket, a plan role and a sync role, and no stack (`mirrors.tf`); may have a `mirror` entry, whose `readers` grant private sites its folders |
| `private-site` | a bucket, a distribution with an edge function, a sync role and its group in the platform's user pool, and no stack (`private-sites.tf`, `sign-in.tf`); needs `domain` and `sign_in` |

A site uses its apply role as its ordinary `prod/` writer by default. To switch
one site to Core, first provision and verify the same-account IAM role
`<name_root>-<project>-core-publisher`. Set `production_publisher: core`
in that site's hub entry. The foundation replaces the ordinary writer for
`prod/` at the next hub release. The apply role still serves `dev/` and the
preview role still serves `previews/`. To restore the previous writer, remove
the field or set it to `apply` and release the hub configuration.

The rest of an entry is the project's central guardrails, reviewed here:
`instance_types`, `task_profiles`, `datasets` and `max_run_cost_usd` for a bot
or research project ([guide](docs/research-projects.md#central-guardrails)),
and `databricks` for a Databricks project
([guide](docs/databricks.md#onboarding-a-project)). The CLI refuses an entry
that does not fit its type: a site needs a `domain` and has no task or dataset
guardrails, only a site or a private site has a domain, and only a Databricks project has a
`databricks` entry. Keys are lowercase kebab-case and unique across owners.

The foundation reads the file as `local.registry` (`config.tf`), and
`projects.tf`, `bots.tf` and `databricks.tf` take the projects of their types
from it (`local.projects`, `local.bots` and `local.databricks_projects`). They
define the roles and buckets; none of them lists a project.

**Onboarding a project** is one reviewed change to `config/projects.yaml`, in the platform's hub:

1. Add its entry under its GitHub owner, with its description, type,
   repository, `repository_id` and guardrails. A new owner gets its group and
   `owner_id` as well.
2. Open a pull request in the hub. No workflow changes: the hub's `Bot plan` and
   `Databricks plan` jobs take their projects from the file, and its
   **Bot apply** and **Databricks apply** take the project's name as text and
   check it against the file ([docs/platform-workflows.md](docs/platform-workflows.md)).
3. The hub's release. Its foundation apply creates the project's roles, and a
   site's bucket.

What follows the release is in each kind's guide:
[bots](docs/lichess-bot.md#owner-setup-once),
[research projects](docs/research-projects.md#onboarding-a-research-project)
and [Databricks workspaces](docs/databricks.md#onboarding-a-project); a site
sets no role: its hub's callers derive the roles from the platform's identity.

### Sites

The sites are the entries of type `site`, which `projects.tf` takes as
`local.projects`:

| Key | Repository | Domain |
| --- | --- | --- |
| `main-site` | `example-owner/site` | `example.com` |
| `cs-survival-guide` | `example-owner/cs-survival-guide` | `survival-guide.example.com` |
| `guitar-knowledge-base` | `example-owner/guitar-knowledge-base` | `guitar.example.com` |

Each entry is passed to the `site-bucket`, `ci-plan-role`, `ci-preview-role` and `ci-apply-role` submodules of the [registry module](#shared-modules-from-the-terraform-registry), which create:

- bucket `jaws-<key>` (versioned, encrypted, private, CloudFront-readable). Its policy lets only the project's apply role write `prod/` and `dev/` and only its preview role write `previews/`; only the break-glass principals write anything else or change the bucket's configuration. Reads are unrestricted, since the content is public through CloudFront. See the library's [`site-bucket` README](https://github.com/Jaws-Platform/terraform-aws-jaws-static-site/tree/main/modules/site-bucket#hardened-bucket-policy).
- roles `jaws-<key>-ci-plan`, `-ci-preview`, and `-ci-apply`, trusted for the project's repository, each with managed policies from the library's `ci-policies` catalog scoped to that bucket, to the state prefix `project=<key>/`, and to Route 53 changes for `<domain>`, `*.preview.<domain>`, and the ACM validation records those names need:

| Role | Trusted for | Policies |
| --- | --- | --- |
| `jaws-<key>-ci-plan` | `pull_request` | `tfstate/read`, `static-site/read`, `ecr/pull` |
| `jaws-<key>-ci-preview` | `pull_request` | `static-site/previews`, `ecr/pull` |
| `jaws-<key>-ci-apply` | `environment:prod` | `tfstate/write`, `static-site/read`, `static-site/deploy`, `ecr/pull` |

The zone itself is owned here; every other record is owned by the project repos. `terraform output projects` lists the bucket name and role ARNs per project.

## Bot projects registry

The bot and research projects are the entries of type `bot` and `research` in
`config/projects.yaml`, which `bots.tf` takes as `local.bots`. A research
project (type `research`: a `dataset` or `task-runner` and no bot) gets
`compute/*` instead of `container/*` and no release role
([docs/research-projects.md](docs/research-projects.md)):

| Key | Repository |
| --- | --- |
| `braveheart` | `Braveheart-Chess/braveheart` |
| `braveheart-bot` | `Braveheart-Chess/braveheart-lichess-bot` |
| `braveheart-selfplay` | `Braveheart-Chess/braveheart-selfplay` |
| `braveheart-trainer` | `Braveheart-Chess/braveheart-trainer` |
| `pi-benchmarks` | `Pi-Mathematical-Reasoning/pi-benchmarks` |
| `pi-prover` | `Pi-Mathematical-Reasoning/pi` |
| `prog-strength-archive` | `Prog-Strength/prog-strength-archive` |

Each project takes `owner_id`, the numeric ID of the organization or user that
owns its repository, from its owner's group, because the release and task roles
trust GitHub's `repo:<owner>@<owner_id>/<name>@<repository_id>` subject, and
only that one unless the entry sets `trust_name_subject`
([GitHub's two subject forms](#githubs-two-subject-forms)).

`braveheart` was registered as `rusty-chess` until 2026-11-15. Its stack was
rebuilt under the new name and the old one destroyed.

Each project gets three roles (two for a research project), and a fourth when
its entry in `config/projects.yaml` lists `instance_types` (a `task-runner`
component). Their state is `project=<key>/` in the shared
bucket, readable by the plan role and writable by the apply role:

| Role | Trusted for | Policies |
| --- | --- | --- |
| `jaws-<key>-ci-plan` | `pull_request` on the platform's hub | `tfstate/read`, `container/read`, `task/read`, and `dataset/read` with datasets |
| `jaws-<key>-ci-apply` | `environment:prod` on the platform's hub | `tfstate/write`, `container/read`, `container/manage`, `task/read`, `task/manage`, `container/schedule` (a research project gets `compute/*` and no `container/schedule`), and `dataset/read`, `dataset/manage` with datasets |
| `jaws-<key>-ci-release` | the bot repository's `v*` tags | `container/release` (which also lets `bot start` start the instance) |
| `jaws-<key>-ci-task` | the bot repository's `pull_request` and `main` (never forks) | `task/launch`: launch from the project's task template, run commands on and terminate its `Purpose=ci-task` instances; with `monitoring.cost`, `task/records`: put the task-run records under `raw/provider=jaws/source=task-runs/project=<key>/` in the billing bucket, nothing else there |

The bot's infrastructure is planned and applied in a hub ([docs/platform-workflows.md](docs/platform-workflows.md)); the bot repository
holds only the project file and a release workflow, and its release role can
ship images and roll them out, nothing else. It cannot read the Lichess
token. `terraform output bots` lists the role ARNs.

## The platform's own CI roles

A hub's workflows assume these roles
([docs/platform-workflows.md](docs/platform-workflows.md)). They trust the
repositories in `platform.repositories`, normally the hub alone, and `jaws`
assumes none of them.

| Role | Trusted for | Permissions |
| --- | --- | --- |
| `jaws-infra-ci-plan` | `pull_request` | `tfstate/read` (this stack's state key, write of its `.tflock` only), `foundation/read`; `private-site/read` where the apply role has room for its pair (the room rule, below) |
| `jaws-infra-ci-apply` | `environment:prod`, `environment:prod-rollout` | `tfstate/write`, `foundation/read`, `foundation/manage`: everything needed to manage this stack, see below; `ecr/push` for the infra CLI image; `ecr-public/pull` for a hub release's base pulls from ECR Public; `private-site/read` and `private-site/manage` for the private sites and the sign-in pool, when it has room: IAM attaches at most ten managed policies to a role, so beside a hub the old CLI image's repository (`ecr.repository`) leaves nine and the pair is not attached, and a private site then fails the plan naming `ecr.repository` ([docs/private-sites.md](docs/private-sites.md#onboarding-in-order)) |
| `jaws-monitoring-ci-plan` | `pull_request` | `tfstate/read` (the monitoring stack's state key), `monitoring/read`, `compute/read` |
| `jaws-monitoring-ci-apply` | `environment:prod`, `environment:prod-rollout` | `tfstate/write`, `monitoring/read`, `monitoring/node`, `monitoring/config`, `monitoring/functions`, `monitoring/backup` (the `jaws-monitoring` stack, its Grafana record, and with a domain `monitoring/off-hours-page`: the certificate's validation CNAME `_*.<domain>` and the `Project`-tagged ACM certificate, CloudFront distribution and function; nothing else in the zone), `compute/read`, `compute/manage` (its VPC) |

### Why the apply role is scoped the way it is

The policies come from the library's `ci-policies` catalog, whose README holds the full policy text and justification. In short, the apply role is the highest-privilege identity in the setup because it creates IAM roles, and it is constrained so that a compromised `prod` environment cannot reach beyond the `jaws-*` namespace:

- IAM actions are limited to roles and policies named `jaws-*`. It cannot touch any other principal, and it cannot modify the shared GitHub OIDC provider. The exceptions are service-linked roles, which IAM names itself. The account's EC2 Spot service-linked role (`AWSServiceRoleForEC2Spot`), in an account with a task runner: the apply role may create it (`iam:CreateServiceLinkedRole`, only for `spot.amazonaws.com`) and tag it, and the plan role may read it. With the private-site grants, the apply role may also create the two Lambda@Edge service-linked roles, which CloudFront creates as the caller when a distribution first takes an edge function (only for `replicator.lambda.amazonaws.com` and `logger.cloudfront.amazonaws.com`). Neither role may delete any of them. EC2 needs the role before the first Spot launch in an account, and a task launch role must not be able to create it.
- `iam:AttachRolePolicy` only accepts a `jaws-*` customer-managed policy, so it cannot hand out `AdministratorAccess` to a role it creates. It can still edit the inline and customer-managed policies of `jaws-*` roles, itself included, so treat a compromise of `prod` as a compromise of the account.
- S3 access is limited to the state bucket's configuration (no `DeleteBucket`) and to the `jaws-*` buckets themselves, never their objects. The state bucket matches that pattern, so object access would have exposed every project's state; the role reaches only this stack's own state through `tfstate/write`.
- Route 53 access is limited to the platform's zone, for example `example.com`. It cannot create or delete zones.
- Neither role carries `ReadOnlyAccess`, which would grant `s3:GetObject` on every bucket, every project's state included. `foundation/read` grants the reads refresh and drift detection need for this stack.

The platform's roles trust the repositories in `platform.repositories` (`config/platform.yaml`), normally the hub alone, through the OIDC provider. That covers these two, the monitoring and data access roles, and each bot, research and Databricks project's plan and apply roles. With `platform.hub`, each site's plan role also trusts the hub's pull requests. The audience stays pinned to `sts.amazonaws.com`.

### GitHub's two subject forms

GitHub signs a workflow's token with a `sub` claim in one of two forms:

- the name form, `repo:<owner>/<name>:...`;
- the immutable form, `repo:<owner>@<owner_id>/<name>@<repository_id>:...`, which
  GitHub issues by default for repositories created since 2026-07-15, and for
  older ones that opt in.

A name can change hands: a rename, a transfer or a deleted owner frees it for
someone else. An ID never does. Every repository in `platform.repositories` and
`config/projects.yaml` has its IDs, so every CI role trusts the immutable form
only. A repository that issues the immutable form never presents the name form,
so a name-form entry could only ever admit a different repository that later
took the same name.

A repository that still issues the name form (created before 2026-07-15 and not
opted in) keeps it with `trust_name_subject: true` on its entry, in
`platform.repositories` or under its project in `config/projects.yaml`:

```yaml
platform:
  repositories:
    - repository: Example-Hub/platform
      owner_id: "<owner-id>"
      repository_id: "<repository-id>"
      trust_name_subject: true   # until the repository opts in on GitHub
```

Its roles then trust both forms. Remove the flag once the repository has opted
in. Without the flag, a repository that issues the name form is refused by
every role it signs in to.

**Which form does a repository issue?** `jaws platform subjects` reads the
account's CloudTrail `AssumeRoleWithWebIdentity` events (14 days by default,
`--days` up to 90, `--region` for a region other than us-east-1, where every
Jaws workflow signs in) and reports, for each trusted repository, how many
sign-ins used each form, how many were refused, and whether the flag is set.
It changes nothing and needs only `cloudtrail:LookupEvents` in the primary
account: run it from the owner's shell. It exits 1 when a repository signs in
with the name form and its entry does not keep it. A repository with no
sign-in in the window is reported as unknown: run one of its workflows first,
or check its OIDC settings on GitHub. A flag on a repository that only signs in
in the immutable form is reported as stale.

**Upgrading to the Jaws release that pins jaws-ci 0.11.0:** run
`jaws platform subjects` first and set `trust_name_subject` on every repository
it names. The hub's foundation plan then shows each role's trust policy losing
its name-form subjects and nothing else; after the apply, run the check again
to confirm every plan, apply, preview, task and release job still signs in.

## CI/CD

**On pull requests** (`.github/workflows/ci.yml`, and `.github/workflows/pr-title.yml` for the title):

- `Commit messages`: commitlint over every commit in `base..head`
- `PR title`: Conventional Commit check on the title. It has a workflow of its own and is the only check that runs again when the title or the description is edited
- `Terraform fmt, validate, tflint` (`foundation/`) and `Site stack validate, tflint` (`stacks/site/`)
- `Foundation tests`: `terraform test` in `foundation/` and `foundation/registry/`, against mock providers
- `Python lint, types, tests`: ruff, mypy and pytest for the infra CLI
- `Image build and smoke test`: builds the generic image, checks that it holds no configuration and says where it looks for one, validates a fixture site offline inside it with the neutral fixture configuration mounted at `JAWS_CONFIG`, checks the Terraform version, initializes and validates every stack inside it offline, checks the mirror holds one version of each provider and that no backend or stack test ships, and enforces the compressed-size budget (300 MiB)
- `Bot stack validate, tflint` (`stacks/bot/`), `Databricks account stack validate, tflint` (`stacks/databricks-account/`) and `Databricks workspace stack validate, tflint` (`stacks/databricks-workspace/`)
- `Stack plans against mock providers`: `scripts/test-stack-plans.sh` plans `stacks/bot` and both Databricks stacks with tfvars the CLI renders for the cases in `tests/stack_plans/<stack>/`; no AWS or Databricks
- `Monitoring stack validate, tflint, test` (`monitoring/`, against mock providers)
- `Identity stack validate, tflint, test` (`identity/`, against a mock provider)

Every `terraform init` goes through `.github/actions/terraform-init`, which retries the registry's few-minute lag after a library release. The roots' test plans run in parallel: each `run` block plans in a state of its own (`state_key`) under `test { parallel = true }`, except `identity/`, whose applies run in order.

**Releases and the public image** (`.github/workflows/release-please.yml`, on push to `main`):

Merges to `main` accumulate in a Release Please PR. Merging that PR creates a tag and publishes the public image: the public image job builds the `generic` target and pushes it to ECR Public in the `publish` environment ([Jaws's public image](#jawss-public-image)); it skips with a notice until the owner has set its variables. `jaws` applies nothing to a platform: a hub's release does ([docs/platform-workflows.md](docs/platform-workflows.md)). The release bumps the package version in `src/jaws/__init__.py`; the reusable workflows and the composite action carry no version, since the workflows use the action from their own commit. `workflow_dispatch` with a `tag` re-publishes the public image of an existing release ([Jaws's public image](#jawss-public-image) says what a re-publish fills in).

No role ARN is a secret. This repository needs one as a variable, `JAWS_PUBLISH_ROLE_ARN`, the publishing role in `release-infra/`, so that no account ID appears outside that folder (spec 6.8). It is the one role `jaws`'s own workflows assume, and their only access to AWS.

**A hub's workflows** plan its platform on its pull requests and apply it: its release applies the foundation and monitoring, its **Bot apply** and **Databricks apply** apply its projects by hand, and its sweep applies dataset access, all through the `platform-*.yml` workflows ([docs/platform-workflows.md](docs/platform-workflows.md)). `.github/workflows/container-release.yml` is the reusable workflow a bot repository calls on each release ([guide](docs/lichess-bot.md#the-caller-workflow)).

## Local development

```sh
npm ci                                   # commitlint
pre-commit install   # the pre-commit, commit-msg and pre-push hooks
terraform fmt -check -recursive          # from the repository root
cd foundation
terraform init -backend=false && terraform validate
tflint --init && tflint --config ../.tflint.hcl --recursive
```

A real plan is a hub's: `jaws platform plan foundation` in the platform's image, with the platform's plan role ([docs/platform-workflows.md](docs/platform-workflows.md)).

## Owner hand-off

Not automated; these need the owner's credentials or the GitHub UI. They are the
product's own: its repository and its release. A platform's setup is its hub's.

**From the conventions:**

- Add `RELEASE_BOT_CLIENT_ID` and `RELEASE_BOT_PRIVATE_KEY` (the full `.pem` contents) as secrets of the `release` environment, which deploys from `main` only and which `scripts/apply-repo-settings.sh` creates: run it first, so the `main`-only rule exists before a key goes in. Never as repository or organization secrets.
- Install the `jaws-platform-release-bot` GitHub App on this repo with Contents read/write and Pull requests read/write.
- After the first pull request is merged, run `scripts/apply-repo-settings.sh` to set merge methods, auto-delete of head branches, and the `main` ruleset.

**For [Jaws's public image](#jawss-public-image),** in this order (the commands are in [release-infra/README.md](release-infra/README.md#run-it)):

1. Create the GitHub `publish` environment, with a deployment branch restriction to `main`, before anything names it: a job that names a missing environment creates it unprotected, and the publishing role trusts it. Add a tag ruleset on `refs/tags/v*` that restricts creating, updating and deleting tags, with only the release bot's GitHub App (above) allowed to bypass it, so that only Release Please's tags can be published.
2. Apply `release-infra/` with the production account's admin profile.
3. Set the repository variables `JAWS_PUBLIC_IMAGE` (`repository_uri`, the address under the registry's default alias) and `JAWS_PUBLISH_ROLE_ARN` (`role_arn`) from its outputs. No custom registry alias is requested for now (the owner's decision of 2026-11-27). If one is added later, both aliases keep working, so a published address never breaks.
4. Run `scripts/apply-repo-settings.sh` again, so that `Release infrastructure validate, tflint, test` is a required check.
5. Watch the next release: it publishes the image, its summary prints the address with the digest, and its prune keeps the newest ten. Check the image anonymously with `docker pull`. To publish sooner, run the Release workflow with the current tag.
6. At v1, once Jaws has consumers with maintenance contracts, set `JAWS_PUBLIC_IMAGE_KEEP` to `all`.

**For [identity center access](docs/identity.md),** after the pull request that added it merges:

1. Run `scripts/apply-repo-settings.sh` again, so that `Identity stack validate, tflint, test` is a required check.
2. Merge the release PR.

The platform's own steps (adding `aws.access` to its hub, the first `jaws identity apply`, retiring its old access root) are its hub's ([docs/identity.md](docs/identity.md#migrating-off-owner-owner-access)).

**For [the accounts' alternate contacts and primary contact](docs/accounts.md),** after the pull request that added it merges:

1. Add an `Accounts stack validate, tflint, test` job to `ci.yml`, as `identity/` has, and run `scripts/apply-repo-settings.sh` again so that it is a required check. Until then `accounts/` is checked only locally ([Before opening a PR](AGENTS.md#before-opening-a-pr)).
2. Merge the release PR.

The platform's own steps (turning on trusted access for AWS Account Management, adding `contacts` or `primary_contact` to its hub, the first `jaws accounts apply`) are its hub's ([docs/accounts.md](docs/accounts.md#one-time-setup)).

## License

[MIT](LICENSE)
