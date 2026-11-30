# Research projects: the `research` kind

A repository with only a `dataset` and/or a `task-runner` component is a
**research project**: no container image, no Lichess bot, no website. It gets
what a bot project gets for tasks and data (a network, launch templates,
instance roles, a log group, a task results bucket, dataset buckets) and
nothing else. The first intended consumer is `math-prover`, which fine-tunes
open-weight models on a GPU and checks proofs afterwards. It does not exist
yet, so everything here is written from the code and the tests, and the parts
no real run has exercised are listed under [Not yet proven](#not-yet-proven).

The kind is chosen from the components: at least one `dataset` or
`task-runner`, and neither `container-image` nor `lichess-bot`. A file with
exactly one of those two is an error, so a bot project cannot become a
research project by losing a component. The bot-only commands (`bot push`,
`bot deploy`, `bot reconcile`, `bot secrets`, `bot status`) refuse a research
project. A research project without a task runner creates no VPC.

### A bot project that drops its bot

A bot project whose file loses **both** `container-image` and `lichess-bot`
becomes a research project, keeping its task runner and datasets. This happened
when Braveheart's bot moved to its own repository and project (`braveheart-bot`).
The next **Bot apply** deletes the bot's instance, image repository, instance
role, security group, log group and parameters, and keeps the rest:

1. **Delete the images first.** ECR refuses to delete a repository that still
   holds images, so the apply refuses while any remain and prints the
   `aws ecr batch-delete-image` command to run with admin credentials.
2. **The records bucket is kept.** Its `prevent_destroy` would reject the plan,
   so the apply releases `module.records` from Terraform state first, as
   `destroy` does. The bucket and its games stay, no longer managed.
3. **Until that apply, plans are not run.** The plan role cannot change state,
   so `plan` reports the pending release in its comment instead of failing on
   `prevent_destroy`, and plans normally afterwards.
4. **Then switch the roles.** Change the project's `type` from `bot` to
   `research` in `config/projects.yaml` and release. Its plan and apply roles
   swap `container/*` for `compute/*`, and its release role is deleted. Do
   this after the apply: the research roles cannot delete the bot's resources.

Stop the bot before the apply, between games. The apply terminates the instance
and would end a game in progress.

The commands `validate`, `plan`, `apply`, `destroy`, `task ...` and
`cost report` work on both kinds. See [remote-tasks.md](remote-tasks.md),
[datasets.md](datasets.md) and [costs.md](costs.md) for the parts they share
with bot projects.

## Central guardrails

What a project may ask for is decided in the platform's hub, in the tool
configuration (`config/`), never in the project's own file: the limits for
every project in `config/bots.yaml`, and each project's allow-lists in its
entry in `config/projects.yaml`:

```yaml
# config/bots.yaml
tasks:
  limits: { max_hours: 6, max_vcpus: 256, root_volume_gb: 200 }
  max_run_cost_usd: 50

# config/projects.yaml
projects:
  Braveheart-Chess:
    owner_id: "<owner-id>"
    projects:
      braveheart-selfplay:
        description: Braveheart's self-play dataset and the datagen and relabel pipeline that grows it
        type: research
        repository: braveheart-selfplay
        repository_id: "<repository-id>"
        instance_types: [c8a.xlarge, c8a.8xlarge, c8a.16xlarge]
        task_profiles: [cpu, datagen, relabel]
        datasets:
          jaws-braveheart-selfplay-positions:
            prefix: data/
            versioning: true
```

`foundation/bots.tf` reads each entry for the launch role's allow-lists and
the dataset policies. `task run` and `plan` cross-check the project file
against it and refuse a file that asks for more: an instance type, profile or
bucket that is not listed, a limit above `tasks.limits`, or retention that
differs from the entry (see
[Retention](#retention-is-approved-in-configprojectsyaml)).

Which version of the tool configuration applies depends on where the check
runs:

| Check | Takes effect |
|---|---|
| IAM allow-lists (instance types, profiles, dataset policies) | at the foundation apply, in the hub's release |
| `task run` checks (cost ceiling, limits, cross-checks) | at the hub's release (`current` moves), from the next task run: `remote-task.yml` runs the build the hub image's `current` tag names, with its configuration ([platform-workflows.md](platform-workflows.md)) |
| **Bot apply** (retention and allow-list checks) | at the hub's release: its **Bot apply** runs the build the hub image's `current` tag names ([platform-workflows.md](platform-workflows.md)) |

### Changing a guardrail

1. A pull request in the hub that changes the project's entry in
   `config/projects.yaml` (or `tasks` in `config/bots.yaml`). A reviewer reads
   it as a decision.
2. The hub's release. Its foundation apply updates the IAM allow-lists, and it
   moves `current`, so the consumer's next `task run` uses the new checks. The
   consumer calls the hub's workflows at `@live` and pins no version, so
   nothing changes in its repository.

A project could skip the newer CLI checks only by pinning an older hub release
tag in place of `@live`, which the
[projects-stay-back design](superpowers/specs/2026-11-27-projects-stay-back-design.md)
describes and Jaws doesn't support yet. IAM would still bound it, because the
allow-lists are enforced by the launch role, not by the CLI.

`task list`, `task terminate` and `task sweep` skip these checks, so an
instance can always be stopped after a guardrail change. Every other load error
still applies to them. `plan`, `apply`, `destroy` and `task run` keep the
checks, so **destroy a project before removing its central entry**; see
[Destroy](#destroy).

## Onboarding a research project

The repository must exist first and be public: the registry needs its numeric
repository ID (`gh api repos/<owner>/<repo> --jq .id`), **Bot plan** and **Bot
apply** check it out, and task instances fetch it anonymously.

In the consumer, first:

1. Merge the project file (`jaws.yaml`) to the default
   branch. **Bot plan** and **Bot apply** read it from there, and from step 4 on
   every pull request of the hub runs a plan that fails without it. Add no workflow
   that uses the CLI yet: no release carries the project's entry until step 4.

Then, in the hub, one pull request:

2. Add the project's entry to `config/projects.yaml`, under its GitHub owner.
   A new owner gets its group and `owner_id`
   (`gh api users/<owner> --jq .id`). The entry has a `description`,
   `type: research` (which gives it `compute/*` instead of `container/*` and
   no release role), its `repository` and `repository_id`, and its
   guardrails: instance types, task profiles, and each dataset bucket with its
   retention, named `<name_root>-<project>-<name>`
   (`jaws-<project>-<name>`).
3. Open the pull request. Nothing else changes: the foundation takes its bots
   and research projects from `config/projects.yaml`, **Bot plan** takes its
   matrix from it, and **Bot apply** checks the project's name against it. On
   this pull request **Bot plan** for the project is expected to skip with a
   warning, because its plan role does not exist yet.
4. Release. The foundation apply creates the project's roles and grants. From
   then on **Bot plan** runs for the project on every pull request of the hub.

Then, in the consumer and by the owner:

5. The hub runs its **Bot apply** for the project. It creates the buckets,
   launch templates, roles, network and log group.
6. Add the consumer's workflows, calling the hub's at `@live`
   ([remote-tasks.md](remote-tasks.md)). `remote-task.yml` reads the
   configuration of the build `current` names, which holds the project's entry
   from step 4's release on. A run before that release has no entry for the
   project and refuses its file.
7. If a dataset is versioned, wait 15 minutes before the first task writes (see
   **Versioning order** below).
8. Raise the GPU quota if needed. On 2026-11-02 the account had 5 on-demand
   G/VT vCPUs and 0 G/VT spot vCPUs, so one `g6e.xlarge` (4 vCPUs) at a time,
   and no `g6e.2xlarge` (8). See [remote-tasks.md](remote-tasks.md#quotas).
   Keep the profile's `max_vcpus` within the quota.
9. Run a GPU smoke test first (see [Not yet proven](#not-yet-proven)).

**Project names.** The project's roles are `<org>-<project>-...`, and the
policies match them as `<org>-<project>-*`. A project named `math` would
therefore match the roles of `math-prover`. Avoid project names that are
prefixes of each other.

**Versioning order.** S3 advises waiting 15 minutes after enabling versioning
on a bucket before writing to it. The wait starts after the **Bot apply** that
enables versioning and ends before the first task writes. That apply must also
follow the foundation apply that grants `s3:PutBucketVersioning` to
`dataset/manage`; before that, the apply role is refused when it turns
versioning on.

## A sample project file

The file below is `tests/fixtures/bots/math-prover.yaml`, which the tests load
and render. It is a proposal: the project is not registered, so its central
entry exists only in the tests' `research` fixture.

```yaml
version: 1
project: math-prover
repository: example-owner/math-prover

tags:
  Project: math-prover
  Environment: prod
  Repository: example-owner/math-prover
  Owner: example-owner

components:
  - kind: dataset
    name: artifacts
    bucket: jaws-math-prover-artifacts
    prefix: data/
    versioning: true
    expire_noncurrent_days: 90
    expire_prefixes: { tmp/: 30 }

  - kind: task-runner
    rust: false                     # no Rust toolchain on the instances
    instance_types: [c8a.xlarge]
    default_instance_type: c8a.xlarge
    market: on-demand
    max_vcpus: 4
    profiles:
      train:
        instance_types: [g6e.xlarge, g6e.2xlarge, g6e.4xlarge]
        default_instance_type: g6e.xlarge
        market: on-demand
        # Fits one g6e.xlarge. The 2xlarge (8 vCPUs) and 4xlarge (16) exit 3 until
        # this budget and the account's G/VT vCPU quota rise.
        max_vcpus: 4
        image: deep-learning-gpu
        root_volume_gb: 200
        whole_cores: false
        gpu: true
        rust: false
        datasets:
          artifacts:
            read: [datasets/, models/, runs/, tmp/]
            write: [tmp/]
            write_once: [runs/, models/]
```

The matching entry in `config/projects.yaml` would be, under the repository's
owner (`example-owner` is already in the file with its `owner_id`):

```yaml
projects:
  example-owner:
    owner_id: "<owner-id>"
    projects:
      math-prover:
        description: Fine-tunes open-weight models on a GPU and checks the proofs
        type: research
        repository: math-prover
        repository_id: "<gh api repos/example-owner/math-prover --jq .id>"
        instance_types: [c8a.xlarge, g6e.xlarge, g6e.2xlarge, g6e.4xlarge]
        task_profiles: [cpu, train]
        datasets:
          jaws-math-prover-artifacts:
            prefix: data/
            versioning: true
            write_once: [runs/, models/]
            expire_prefixes: { tmp/: 30 }
            expire_noncurrent_days: 90
```

`rust: false` (on the task-runner and on each profile; default `true`) skips
rustup and the Rust version in the instance setup. The environment block then
shows `rust_toolchain=none`; `scripts/test-task-setup.sh` in the module
repository covers this with fake binaries. The pinned `deep-learning-gpu` image has the NVIDIA
driver and CUDA but no PyTorch: the task installs its own pinned PyTorch into
`SCRATCH_DIR` from its lock file. Egress is open, so public Hugging Face
downloads work. The instance receives no secret, so gated models are out of
scope.

## A training workflow

```yaml
name: Train

on:
  workflow_dispatch:
    inputs:
      run_id: { description: Run name, required: true }

permissions: {}

jobs:
  train:
    uses: Jaws-Platform/jaws/.github/workflows/remote-task.yml@vX.Y.Z
    with:
      project: math-prover
      profile: train
      script: ci/train.sh
      args: '["--run", "${{ inputs.run_id }}"]'
      artifact: train-${{ inputs.run_id }}
    permissions:
      contents: read
      id-token: write
```

`ci/train.sh` runs on the instance as root, at the commit under test. See
[Writing a task script](remote-tasks.md#writing-a-task-script). Besides
`OUT_DIR` and `SCRATCH_DIR`, it gets `TASK_RUN_ID`, `TASK_ID` and
`TASK_COMMIT`, which `task-artifact publish` records in a manifest, and
`TASK_REGION`, which `task-artifact` passes to every AWS CLI call as `--region`.
`AWS_DEFAULT_REGION` is not set.

## Artifacts and `task-artifact`

Long-lived results go to the dataset bucket, never to `OUT_DIR`. A layout that
fits the sample grant:

```text
data/datasets/...                 read-only inputs
data/runs/<run>/checkpoints/...   write-once: one new key per checkpoint
data/runs/<run>/_manifest.json    written last; its presence means "complete"
data/models/<name>/...            write-once
data/tmp/...                      scratch that expires after 30 days
```

Every `write_once` prefix allows `PutObject` only if the request cannot
overwrite: S3 must receive `If-None-Match: *`, and a plain upload is
AccessDenied. A task has no delete permission anywhere.

The task script writes a helper, `/usr/local/bin/task-artifact`, before the
task starts. It is Python 3 with the standard library only, delivered in the
task script so changing it needs no module release.

| Command | What it does |
|---|---|
| `task-artifact put FILE s3://B/KEY` | Hashes FILE with SHA-256, uploads it without overwriting, and reads the object back to confirm this upload wrote it. Prints `<sha256>  <uri>`. |
| `task-artifact get s3://B/KEY FILE` | Downloads to a temporary name, verifies the stored SHA-256 (and size), then renames. A mismatch deletes the temporary file and fails. |
| `task-artifact publish s3://B/PREFIX/ --expect PATHS_FILE [--metadata JSON_FILE]` | Verifies each path listed in PATHS_FILE exists under the prefix with a SHA-256 and the right size, then writes `_manifest.json` last. |
| `task-artifact get-run s3://B/PREFIX/ DIR` | Reads `_manifest.json`, then downloads and verifies every file in it. Refuses a prefix with no manifest. |
| `task-artifact list-complete s3://B/PREFIX/` | Prints the runs directly under the prefix that have a manifest. |

Exit codes: 0 success, 1 failure (including a checksum mismatch), 2 bad usage,
4 the target already exists.

Things to know:

- **Do not use raw `aws s3 cp --no-overwrite` for write-once keys.** On an
  existing key it exits 0 and writes nothing, with no message. A script that
  checks only the exit code believes the upload happened. `task-artifact put`
  avoids this by setting a unique `upload-id` in the metadata and reading it
  back; a different value means the key already existed, and `put` exits 4.
- **`put` and `publish` need `read` on the prefix** as well as `write` or
  `write_once`, because reading the object back (`HeadObject`) needs
  `s3:GetObject`. A profile's `write_once` prefix without a covering `read` is
  a configuration error at load, so it cannot fail after uploading. A `write`
  prefix is not checked: without `read`, `put` uploads and then reports that it
  cannot read the object back, which is why the sample also reads `tmp/`.
- **`CopyObject` into a write-once prefix is refused.** Download and `put` the
  file instead.
- **A retry after a read-back failure exits 4.** If the upload succeeded but
  the read-back failed, the key exists, so the retry cannot tell its own
  earlier write from someone else's. Check the object with `get`.
- **Do not change a file during `put`.** The SHA-256 is computed before the
  upload; a file that changes in between fails the checks.
- **AWS CLI 2.33.0 or later**, as `aws` or `aws2`, is required for
  `--no-overwrite`. Without it the helper exits with an error and uploads
  nothing. The AL2023 image pinned in `bot.amis` has 2.38.0, as read from the
  AL2023 2023.12.20261026 release notes. The 2026-11-03 live test used
  2.34.59. The GPU image's version has not been confirmed: the
  first GPU smoke test must check the `aws_cli=` line of the environment block
  and run a `put`.
- A partial run has no manifest. Its checkpoints and diagnostics stay for
  debugging and resuming.

## Resuming a long training

A task lasts at most six hours (`max_hours`), the limit of a GitHub job. A
longer training is a **chain of workflow runs**, each resuming from the latest
checkpoint in S3:

1. The task script lists `data/runs/<run>/checkpoints/` and downloads the
   newest with `task-artifact get`, if any.
2. It trains, uploading each checkpoint under a new key with `task-artifact
   put`. A write-once prefix cannot replace a key, so the step is in the name.
3. It stops with margin before six hours, or when the run finishes.
4. The owner (or a later workflow) starts the next run, which resumes.
5. When the run is complete, `task-artifact publish` writes the manifest.

A spot interruption ends the task with exit 75, which is never a result: re-run
it. The outputs written to `OUT_DIR` so far are uploaded, within the time the
notice leaves, and the checkpoints already `put` stay, so the next run resumes
from the latest one.

The resume logic belongs to the consumer. `OUT_DIR` is for small files only
(results, summaries, logs): it goes to the results bucket, which expires after
`results_days`, and its upload at the end of a task has a 50-second budget.

## Retention is approved in `config/projects.yaml`

The project file declares retention on each `dataset`, and the project's entry
in `config/projects.yaml` must approve exactly the same values under
`datasets.<bucket>`:

| Field | Meaning |
|---|---|
| `prefix` | The dataset's `prefix`, which the other fields are relative to. Must equal the file's. |
| `versioning` | Keep prior versions. Default `false`. |
| `write_once` | Sub-prefixes that tasks may write only through `write_once` grants. |
| `expire_prefixes` | Sub-prefix to days: current objects there expire. |
| `expire_noncurrent_days` | Days before noncurrent versions expire; needs `versioning`. |

A violation is a configuration error at load, so **Bot apply** and `task run`
refuse it. The checks also reject `write` on a `write_once` prefix, a
`write_once` prefix without a covering `read`, a dataset with `write_once`
prefixes that uses `writers: [task-runner]` (which grants `PutObject` on the
whole prefix), an expiring prefix that overlaps a protected one, and expiring
prefixes that overlap each other or give the same lifecycle rule id (`a/b/`
and `a-b/`). A change to retention is therefore a reviewed change to this
tool. These checks do not stop someone with admin credentials, or an apply
from a modified copy of the tool.

**On a versioned bucket, `expire_prefixes` only adds delete markers.** The
data stays, and is billed, until a noncurrent version expires. Without
`expire_noncurrent_days`, nothing is ever removed. Set both, as the sample
does.

Encryption stays SSE-S3.

## Cost controls

- **The ceiling is $50 per task** (`tasks.max_run_cost_usd`, with an optional
  per-project `max_run_cost_usd`). It is not per chain of runs and not a
  monthly budget. `task run` computes the worst case before launching and
  logs it, for example `worst-case cost: $11.17 (g6e.xlarge on-demand
  $1.861/h x 6 h); ceiling $50.00`. Over it, the launch is refused (exit 2).
  `--max-hours` lowers the estimate. Root volume and public IPv4 (cents an
  hour) are excluded.
- **A Pricing API failure refuses the launch.** After three attempts the
  command exits 3 with `outcome = no-price`. It reaches a project at its hub's
  first release on a Jaws version that has it: before, a spot launch went
  ahead without a cap when the Pricing API failed.
- **The instance-type allow-list is the hard limit on hourly cost.** The
  ceiling and `max_vcpus` are enforced by the CLI. The launch role is assumed
  by non-fork pull requests and `main`, so code there can call AWS directly
  and skip the CLI, bounded only by the allow-list. When a type is added to
  the project's `instance_types` in `config/projects.yaml`, review its price in
  the same pull request.

At $50 and six hours the threshold is $8.33 an hour. On-demand prices from the
Pricing API on 2026-11-02, us-east-1:

| Type | GPU | vCPU | Instance store | $/h | 6 h |
|---|---|--:|--:|--:|--:|
| `g6e.xlarge` | 1 L40S, 45 GiB | 4 | 250 GB | 1.861 | $11.17 |
| `g6e.2xlarge` | 1 L40S, 45 GiB | 8 | 450 GB | 2.242 | $13.45 |
| `g6e.4xlarge` | 1 L40S, 45 GiB | 16 | 600 GB | 3.004 | $18.03 |
| `g6e.12xlarge` | 4 L40S, 179 GiB | 48 | 3800 GB | 10.493 | $62.96 (blocked at 6 h; allowed at 4 h, $41.97) |

Every current braveheart type is under the ceiling; the largest,
`c8a.16xlarge`, is about $20.70 over six hours. Spend per workflow or profile:
`cost report --project <name> [--by profile]` ([costs.md](costs.md)).

## Destroy

`destroy` retires a project. It deletes the task launch templates, instance
roles, log group and network, and keeps the dataset buckets and the task
results bucket: before destroying, it removes the buckets from Terraform state
so `prevent_destroy` does not reject the plan, and logs each one. The IAM
grants stay in state and are destroyed with the roles they sit on. It refuses
while task instances run. It also refuses a file that `config/projects.yaml` no
longer allows, so destroy before removing the project's entry there.

Applying the project again afterwards is not automated. The kept buckets
exist in AWS but not in state, so an administrator imports them first.

**This procedure has not been run.** The addresses below are read from module
0.17.0 and appear in a plan of the sample against a mock provider, but no import
has been run against AWS. What Terraform does without the import, whether it
fails because the bucket name is taken or something else, has not been
confirmed either.

It needs **admin credentials** on the administrator's machine. The apply role
cannot be used: it trusts only GitHub's `environment:prod`. It also needs a
checkout of `jaws` at the platform's pinned tag, run from the platform's hub,
not of the consumer, which holds no Terraform; `JAWS_CONFIG` is the hub's
`config/`, which the render script below reads (the CLI stops without it; the
bot stack itself declares no configuration variable, only the rendered
tfvars). The stack is in that checkout, and the rendered `terraform.tfvars.json` and `backend.hcl` exist
only in a temporary directory that the CLI deletes unless the run failed and
`JAWS_KEEP_WORKDIR=1` or debug logging is on. So render them with the CLI's code,
from that checkout's root, and with the Terraform version in
`src/jaws/product.yaml`:

```sh
consumer_file=../math-prover/jaws.yaml   # its default branch
work=$(mktemp -d)
tar -C stacks/bot --exclude=.terraform -cf - . | tar -C "$work" -xf -
uv run python - "$consumer_file" "$work" <<'PY'
import json
import os
import sys
from pathlib import Path

from jaws.project import Project
from jaws.settings import load_settings
from jaws.site import load_site_config
from jaws.stack import render_backend, render_tfvars

settings = load_settings(Path(os.environ["JAWS_CONFIG"]))
project = Project.from_config(load_site_config(Path(sys.argv[1])), settings)
work = Path(sys.argv[2])
(work / "terraform.tfvars.json").write_text(json.dumps(render_tfvars(project, settings), indent=2))
(work / "backend.hcl").write_text(render_backend(project))
PY
cd "$work"
terraform init -backend-config=backend.hcl
```

Then import each bucket's resources, by the bucket's name. `destroy` logged
every bucket it released. For a dataset (`artifacts` here; the key is the
dataset's `name`):

```sh
dataset='module.datasets["artifacts"]'
bucket=jaws-math-prover-artifacts
for resource in \
  'aws_s3_bucket.this' \
  'aws_s3_bucket_server_side_encryption_configuration.this' \
  'aws_s3_bucket_public_access_block.this' \
  'aws_s3_bucket_ownership_controls.this' \
  'aws_s3_bucket_versioning.this[0]' \
  'aws_s3_bucket_lifecycle_configuration.this' \
  'aws_s3_bucket_policy.this'; do
  terraform import "$dataset.$resource" "$bucket"
done
```

Leave out `aws_s3_bucket_versioning.this[0]` for a dataset without
`versioning: true`: it has a `count`, so that instance exists only with
versioning on. Then the task results bucket, whose versioning has no `count`:

```sh
results='module.task_results[0]'
bucket=jaws-math-prover-tasks
for resource in \
  'aws_s3_bucket.this' \
  'aws_s3_bucket_server_side_encryption_configuration.this' \
  'aws_s3_bucket_public_access_block.this' \
  'aws_s3_bucket_ownership_controls.this' \
  'aws_s3_bucket_versioning.this' \
  'aws_s3_bucket_lifecycle_configuration.this' \
  'aws_s3_bucket_policy.this'; do
  terraform import "$results.$resource" "$bucket"
done
```

Finally, run `terraform plan` there. It should create the roles, network and
templates, and create or replace no bucket. Delete `"$work"`, and apply through
**Bot apply**, not locally.

**Deleting data** is deliberately not a CLI feature. It is a manual procedure
for an administrator with admin credentials: list what will go, delete the
objects (and, on a versioned bucket, every version and delete marker), then
the bucket. No CI role can delete dataset or results objects: the only
`s3:DeleteObject` a project's roles hold is on Terraform's lock files
(`tfstate/read` and `tfstate/write` delete `*.tflock`). The apply role can still write a bucket's
lifecycle configuration, which is why retention is approved in
`config/projects.yaml`.

## Not yet proven

- **No real GPU run has happened.** The end-to-end flow (acceptance criterion
  3) is covered only by tests with fake binaries. The first onboarding smoke
  test must run on a `g6e.xlarge` and check `nvidia-smi`, the `aws_cli=` line,
  a `task-artifact put` to a write-once prefix, and instance-store scratch.
- **`ListBucket` prefix-condition behaviour on a missing key** was not tested
  live. `task-artifact` decides absence from listings because a head of a
  missing key may answer 403, but a missing key under a restricted `ListBucket`
  condition has not been tried against S3.
- **The `compute/*` policies** are covered by tests in the module repository.
  No research project has used them in a real plan or apply yet.
- **The rendered inputs** pass the stack's and modules' validations in
  `scripts/test-stack-plans.sh`, against a mock provider. That is a plan with no
  AWS behind it, so it says nothing about IAM or what AWS accepts.
- **The write-once IAM** was proven in a live test on 2026-11-03 with a
  temporary bucket and role, both deleted: new keys succeed, existing keys
  and plain uploads fail. That test used AWS CLI 2.34.59.
- Whether 45 GiB of GPU memory is enough for a given model depends on the
  consumer's method and has not been tested.
