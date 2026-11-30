# Mirror projects: a private bucket that follows a repository

**Status.**
- The owner picked this approach and approved this design on 2026-11-29. Nothing is built.
- The first consumer is the owner's private repository of business documents. That repository is its own project, designed after this ships.
- Calls marked **(my call)** were made by the author, not the owner. The owner reads them with this document and can change any of them.
- A reviewer read this as its builder on 2026-11-29. The one question from that review that was the owner's, whether the platform's plan role may list a mirror's key names, the owner accepted the same day ([Who can do what](#who-can-do-what)).

## Intent

Some files are small and hand-curated enough to live in git, and are reviewed by pull request, but also need to exist in S3. Business documents are the first case. Private runbooks, or reference data a task reads, would be others.

The owner wants, in their words, "durable cloud storage that is redundant of git and organized in my cloud accounts". Nothing reads the copy today. It "might be read someday by like an internal documentation or knowledge base page".

Jaws can't do this today, for two reasons:
- **The hub reads each bot and research project's `jaws.yaml` with its own job token,** which can't see another private repository. `docs/research-projects.md` says the repository must be public.
- **Only task instances may write to a dataset.** No CI role can put an object, so a repository's workflow has no way to push files.

A **mirror** is the new type. What separates Jaws's three bucket-shaped types is where the truth lives:

| Type | Source of truth | Written by | Read by |
|---|---|---|---|
| `site` | the repository, built | the project's release | the public, through CloudFront |
| `mirror` | the repository, as it is | the project's CI, from `main` | nobody yet; named readers later |
| `dataset` | the bucket itself | task instances, append-only | named readers |

So a mirror is a site with no public face, and the opposite of a dataset. Nobody writes to it directly, and it can always be rebuilt from the repository.

## Goals

1. **The bucket equals the repository.** A project of type `mirror` gets a private, versioned bucket whose current objects are exactly the files under the folders its file declares, at the head of `main`.
2. **It works for a private repository on GitHub's Free plan:** no environment, no ruleset, no GitHub App, and no token but the job's own.
3. **The project owns and sees every file change.** A pull request gets a comment that lists the files merging would add, change and remove. Merging to `main` does exactly that.
4. **Nothing the project's repository can do erases history.** Its roles can't change the bucket's configuration or delete a version.
5. **It gets what every Jaws project gets:** derived names, the standard tags and cost allocation, least-privilege OIDC roles, and guardrails that live in the hub.
6. **It leaves room to grow** into readers, and into settings the project owns, without renaming the bucket or moving a key.

## Non-goals

- **Readers.** No page, no sign-in and no reader role. `readers` is reserved in the hub's entry and not built ([Later](#later)).
- **Settings the project owns.** The hub owns the bucket's configuration ([Later](#later)).
- **A mirror beside other components.** A mirror project is only a mirror. It has no task runner, dataset or site.
- **Two-way sync.** The bucket is never a source.
- **Large files.** Git LFS is not supported. A file too big for git belongs in a dataset.
- **Previews.** A pull request uploads nothing.

## Anti-goals

- **A sync that rewrites unchanged files.** On a versioned bucket, each run would add a version of every object.
- **A mirror that moves backwards:** a re-run of an older run that puts older files back.
- **A hub run that reads a mirror project's repository.** It would fail on a private one, and the hub's sweep runs every fifteen minutes.
- **A push to the project's `main` that can erase versions.**
- **A partial sync reported as a success.**

## Constraints

- **GitHub Free.** A private repository in an organization on the Free plan can have no environment and no branch ruleset (GitHub's docs, read 2026-11-29). So a role's trust can't name `environment:prod`, and `main` is unprotected: anyone who can push to the repository can run code as any role that trusts `main`.
- **Whose token.** A called workflow's job token is the calling repository's. It can read the caller's private repository. The hub's own token can't.
- **The hub is public.** A mirror project's name, description, repository name and bucket name show in the hub's configuration, logs and plan comments. No hub workflow reads or prints a file's name or contents: the file plan is posted on the project's own pull request, and logged in the project's own runs. The platform's plan role can still list a mirror's key names, because Terraform's refresh of a bucket needs `s3:ListBucket` ([Who can do what](#who-can-do-what)).
- **S3 can't rename a bucket.** Copying to a new one loses the version history. The bucket's name is the one thing here that can't be changed later.
- **IAM can't read a lifecycle rule.** Whoever may write a bucket's lifecycle configuration may expire everything in it. That is why the power stays in the hub.
- **An ETag is an MD5 only for a single-part upload under SSE-S3.** The sync engine (`src/jaws/sync.py`) uploads each file in one `PutObject` and compares on that.
- **The owner edits the hub's configuration.** An agent never prints or edits a file in the hub's `config/`. The first mirror's entry is the owner's edit.
- **No owner values in product files.** This document, the docs and the tests use placeholders (`tests/test_no_owner_values.py`).

## Approaches

**A. The hub owns the bucket, and the repository only pushes files.** *Picked.*
- The foundation builds the bucket and two roles from the hub's entry, at the hub's release, as it builds a site's bucket today (`foundation/projects.tf`).
- The repository's file names the folders, and its workflows plan on pull requests and sync on `main`.
- The hub never reads the repository, so a private one needs nothing new from GitHub.
- The only roles the repository can assume list the bucket, or add and remove current objects. Neither can erase history.
- Cost: the bucket's settings live in the hub, and a mirror can't share a project with a task runner.

**B. A `mirror` component in the bot stack, applied from the hub.**
- It sits beside `dataset`, gets the hub's plan comments, and can share a project with a task runner.
- The hub must read the private repository's file: a GitHub App with read access, its key in the hub, and a token threaded through `platform-ci.yml` and `platform-bot-apply.yml`.
- Three roles and a state prefix per project, and a by-hand **Bot apply** for each bucket change.
- Not picked: far more to build, for a sharing of projects nobody needs yet.

**C. A site-shaped stack the repository applies itself.**
- The project plans its bucket on its own pull requests and applies it at its release, as a site does.
- On the Free plan a private repository has no `prod` environment and no ruleset. The apply role would trust an unprotected `main`, and it holds the power to erase history.
- Not picked now. It is the shape to grow into ([Later](#later)), on a plan that protects `main`.

**D. A dataset with a CI writer.** Dropped. A dataset is append-only and is its own source of truth. A mirror follows deletes and is derived. One type with both meanings would say nothing.

The owner picked A because it fits a copy that nothing reads, it is the least to build, and it stays safe with `main` unprotected. The owner asked that the project own and see its changes on its pull requests. A does that for files, which are nearly every change. Bucket settings change rarely and show on the hub's pull requests. The owner accepted that, with C as a later refactor: "we can always do A now and then refactor in the future".

## Decided

### Names

- **The type is `mirror`,** in the hub's registry, the project file, the CLI and the policy catalog. **(my call; the owner asked for a name and didn't object)**
- **The bucket is `<name_root>-<project>-mirror`,** for example `jaws-handbook-mirror`. **(my call)** It is the dataset form, `<name_root>-<project>-<name>`, with the name fixed. A later component form can adopt the bucket under that name, beside a project's other buckets, with no rename.
- **The roles are `<name_root>-<project>-ci-plan` and `<name_root>-<project>-ci-sync`.**

### The hub's entry

Onboarding is one change to `config/projects.yaml`, as for every type:

```yaml
projects:
  example-owner:
    owner_id: "<owner-id>"
    projects:
      handbook:
        description: The team's handbook, mirrored to S3
        type: mirror
        repository: handbook
        repository_id: "<repository-id>"
        # mirror:
        #   expire_noncurrent_days: 365   # optional; left out, every version is kept
```

- `mirror` is a fifth project type, beside `site`, `bot`, `research` and `databricks`.
- A mirror has no `domain`, `instance_types`, `task_profiles`, `datasets`, `max_run_cost_usd` or `databricks`, and only a mirror may have a `mirror` entry. Each is a configuration error otherwise, as the registry already refuses a site with datasets.
- `expire_noncurrent_days` is the only setting. Versioning is always on and can't be turned off. Current objects never expire. **(my call)**
- `readers` is reserved under `mirror` for [Later](#later), and refused until it is built.
- A repository's numeric ID is read with `gh api repos/<owner>/<repo> --jq .id`, which works for a private repository the caller can see.

### What the foundation builds

For each `mirror` project, at the hub's release, in a new `foundation/mirrors.tf`:

**The bucket.**
- Private: all public access blocked, `BucketOwnerEnforced`, SSE-S3 with a bucket key, and a policy that denies requests without TLS.
- Versioned, always.
- Kept: `prevent_destroy`, and no expiry of current objects. Noncurrent versions expire only when the entry sets `expire_noncurrent_days`.
- Tagged `Component = mirror`, with its name as `Name`. Its other tags are the foundation's, as every resource the foundation creates for a project carries (`docs/tagging.md`). So its cost shows under the platform, by `Component` and `Name`, not under the project. *(Amended 2026-11-29, while planning. The first draft gave it the project's tags, which no foundation-built resource has, and which `private-bucket` can't set.)*

**The plan role, `ci-plan`.**
- Trusted for the project repository's `pull_request` events.
- A new catalog policy, `mirror/read`: `s3:ListBucket` on the bucket. It reads no object. A listing shows key names, sizes and ETags.
- Plus the hub image's pull grant, as every project role has.

**The sync role, `ci-sync`.**
- Trusted for the project repository's `ref:refs/heads/main` only. No pull request, tag or other branch can assume it.
- A new catalog policy, `mirror/sync`: `s3:ListBucket` on the bucket, and `s3:PutObject` and `s3:DeleteObject` on its objects.
- It holds no `s3:GetObject`, so it can't read a file back. **(my call)**
- It holds no `s3:DeleteObjectVersion`, and nothing that writes the bucket's configuration, policy or versioning. On a versioned bucket, `DeleteObject` without a version only adds a delete marker.
- Plus the hub image's pull grant.

**Nothing else.** A mirror project has no stack, no state prefix and no apply role.

**The platform's own roles.** The foundation's plan and apply roles must be able to read and manage these buckets and roles. They already can: `foundation/read` and `foundation/manage` default to buckets named `<name_root>-*`, and Jaws passes no narrower pattern. Neither reads or writes an object.

### Who can do what

| Who | Files | Key names | Bucket settings |
|---|---|---|---|
| The project's `ci-plan`, from its pull requests | nothing | list | nothing |
| The project's `ci-sync`, from its `main` | add, replace and remove current objects; never read | list | nothing |
| The platform's plan role, from the hub's pull requests | nothing | can list | read |
| The platform's apply role, at the hub's release | none through any Jaws workflow; its policy allows it | can list | write |
| The account's administrators | everything | everything | everything |

- **The platform's roles can list key names, and nothing stops that in IAM.** Terraform refreshes a bucket with `HeadBucket`, which S3 authorizes as `s3:ListBucket`, the action that also lists objects (the comment on `module.records` in `stacks/bot/main.tf`). No condition key separates the two calls. The same holds today for every dataset, records and site bucket.
- **Who that reaches.** The platform's plan role is assumable from the hub's own pull requests, never a fork's, so by whoever can push a branch to the hub. No Jaws workflow lists a mirror's objects as that role. A workflow written to do so would print key names, never contents, into the hub's public log.
- **So a file's name is not a secret.** A consumer keeps anything sensitive out of file names, as AWS advises for any object key.
- **The bucket has no deny fence.** *(Amended 2026-11-30, after the review of the Jaws change; the owner has not yet seen this.)* The table's first draft said the platform's apply role could do nothing with a mirror's files. Its policy says otherwise: `foundation/manage` grants `s3:*` on everything named `<name_root>-*`, objects included, and the mirror's bucket policy is the TLS rule alone, so nothing denies it, or any other principal whose IAM allows S3 broadly. Today that is the account's administrators and that one role, which runs only in the hub's `prod` environment and is already as powerful as an administrator for everything named `<name_root>-*`. A hardened policy that names who may reach the objects is a follow-up (the roadmap lists it): `private-bucket`'s `access` can't express a sync's removals yet.
- **The owner accepted this on 2026-11-29.** The alternative was to rethink approach A, because the foundation can't plan a bucket it can't refresh.

### The project's file

```yaml
version: 1
project: handbook
repository: example-owner/handbook

tags:
  Project: handbook
  Environment: prod
  Repository: example-owner/handbook
  Owner: example-owner

mirror:
  paths: [documents/]
```

- A file with a `mirror` section, and no `domain`, `site`, `dev`, `preview` or `components`, is a mirror project. Its kind is `mirror`.
- `paths` is one or more folders of the repository. Each is relative, ends in `/`, has no `..` segment, and is not the repository's root. No two overlap.
- **A key is the file's path in the repository.** `documents/legal/x.pdf` in the repository is `documents/legal/x.pdf` in the bucket. There is no prefix setting and no renaming. **(my call)**
- **One mirror per project.** **(my call)**
- The CLI checks the file against the hub's entry: the project must be a `mirror` project there, under the same repository. This check is new code. Today `guardrails.check` only refuses a project with no entry, and compares neither its type nor its repository.

### What a sync does

The mirror is every file under the declared paths, at the checked-out commit.

- **Same means same bytes.** A file is unchanged when the object's ETag is the file's MD5. An unchanged file is never uploaded.
- **Add and change:** `PutObject`, with the file's content type (`sync.py`'s table, so a browser opens a PDF) and the commit as object metadata, `jaws-commit`. **(my call: no manifest object; the plan is the check that the bucket is current)**
- **Remove:** `DeleteObject`, which leaves the old version behind a delete marker.
- **The bucket holds nothing else.** A key outside every declared path is removed like any other file the repository doesn't have. Dropping a folder from `paths` therefore removes its objects, and the plan says so.
- **Uploads first, deletes last.** A run that fails partway exits non-zero and names what it didn't do. The next run finishes the job, since it compares again.
- **A symbolic link is refused,** naming it. So is a file that is a Git LFS pointer.
- *(Amended 2026-11-30.)* **An empty directory is refused too,** at any depth: git tracks none, so in a checkout one is a submodule that was not checked out, and read as "no files" it would empty the mirror with a green run. And a sync stops before it removes anything if S3 answers an upload with an ETag that is not the file's MD5.

### The commands

| Command | Role it expects | What it does |
|---|---|---|
| `validate` | none | Validates the file, offline, as today |
| `mirror plan` | `ci-plan` | Lists the bucket, compares, writes the plan comment and `changes=true\|false` |
| `mirror sync` | `ci-sync` | Plans the same way, then uploads and deletes, and writes the run summary |

Both check that the credentials are the role they expect, as every command does. Neither runs Terraform.

### Only the head of `main` syncs

- `mirror sync` runs only at the head of `main`. Before it writes, the job compares its commit with `main`'s current head, using its own token.
- A run that is behind stops as a success, with a notice that names the newer commit: that commit's own run syncs. **(my call)** So a re-run of an old run can never move the mirror backwards.
- *(Amended 2026-11-30.)* GitHub keeps one waiting run per group, so re-running an old sync while one is running and the head's is waiting cancels the waiting one; the re-run then stops as behind, and the mirror stays behind until the latest run is re-run or the next push. The docs say so.
- One sync runs at a time for a project, in the group `mirror-sync`, and a run in progress is never cancelled. The group needs no project in its name: GitHub scopes a group to the repository a run is in, and a repository's file names one project. A job's group is also evaluated before any step can read the file. **(my call)**
- The group sits on the job in Jaws's workflow. A caller holds none: GitHub cancels a caller that holds the group of a job it calls (`docs/platform-workflows.md`).

### When it syncs

On every push to `main`, not at a release. **(my call)** The copy exists to be redundant with git, so it shouldn't wait on a second merge. A push that changes no mirrored file syncs nothing.

### The workflows

Two reusable workflows in Jaws, `mirror-plan.yml` and `mirror-sync.yml`, built like `site-plan.yml`:

- **Inputs:** the platform's identity, all required (`platform-image`, `account-id`, `name-root`), `check-prefix` and `debug`. `mirror-plan.yml` also takes `app-client-id` and the secret `app-private-key`, both optional, for the comments App.
- **Events:** `mirror-plan.yml` runs only for `pull_request`, and `mirror-sync.yml` only for a push to the default branch. Each refuses any other event before it assumes a role.
- **Steps:**
  1. Check Jaws out at the workflow's own commit.
  2. Check the calling repository out at the event's commit, with the job's own token. This is what makes a private repository work.
  3. Build the role with `platform-role`, which gains `sync` beside `plan`, `preview`, `apply`, `release` and `task`, and assume it.
  4. Resolve the hub's image with `platform-image`, and run the command in it.
  5. For a plan, post the sticky comment, as the comments App when its key is passed, else as `github-actions`.
  6. Upload `.jaws/`.
- **A role that can't be assumed fails the run,** plan or sync, as `site-plan.yml` does today. **(my call)** A sync that skipped would leave every push to `main` green while the bucket stopped following git, and nothing reads the copy, so nobody would notice. A fork's pull request on a public repository gets no token, so its plan fails, as a site's does.
- **A caller's job grants** `contents: read` and `id-token: write`, and for a plan `pull-requests: write`.

The hub adds two project-facing callers of the same names. Each spells the identity as literals, so `jaws platform check` holds them to the configuration like the others.

A project's two workflows:

```yaml
# .github/workflows/mirror-plan.yml
on:
  pull_request:
    types: [opened, synchronize, reopened]
permissions: {}
jobs:
  plan:
    uses: Example-Hub/platform/.github/workflows/mirror-plan.yml@live
    secrets:
      app-private-key: ${{ secrets.COMMENTS_APP_PRIVATE_KEY }}
    permissions: { contents: read, id-token: write, pull-requests: write }
```

```yaml
# .github/workflows/mirror-sync.yml
on:
  push:
    branches: [main]
permissions: {}
jobs:
  sync:
    uses: Example-Hub/platform/.github/workflows/mirror-sync.yml@live
    permissions: { contents: read, id-token: write }
```

The check names follow the existing rule: `plan / plan / <prefix> mirror plan` and `sync / sync / <prefix> mirror sync`.

### The comment and the summary

The plan comment is Jaws's branded card (`report.py`): the header, one alert with the verdict, a table, and the footer. In outline:

```text
Jaws · handbook · mirror plan
WARNING  Merging changes 3 files in s3://jaws-handbook-mirror/

  +  documents/legal/2026-12-03_Example-Letter.pdf        84 KB
  ~  documents/calendar/2028-01-14_Report-Due.ics           1 KB
  −  documents/legal/draft.pdf        kept as a prior version

Bucket: versioned · nothing expires
```

| Plan result | Alert |
|---|---|
| No changes | `NOTE`: merging will not change the bucket |
| Adds and changes only | `WARNING`, with the counts |
| Any removal | `CAUTION`, naming how many files leave the bucket's current view |
| Plan failed | `CAUTION`, with the error |

- The table lists at most 40 files, and says how many more there are, as the Terraform plan comment does for resources.
- The last line shows the bucket's settings from the hub's entry in the image, so it needs no extra permission.
- The sync's run summary lists what it added, changed and removed, with the commit.

### What the hub never does

No hub run reads a mirror project's repository:

- `platform-ci.yml`'s project plans take their matrix from `config projects site bot research databricks`. A mirror has no stack to plan, and is not in it.
- `platform-bot-apply.yml` and `platform-databricks-apply.yml` refuse a mirror project, as they refuse any project of another type.
- The data-access render reads only bot, research and Databricks projects' files. A mirror project is not among its repositories.

A test holds each of the three.

### Giving a mirror up

By hand, and documented, not built. **(my call)**

- Removing a mirror's entry would fail the foundation's plan, which is one of the hub's required checks: the bucket has `prevent_destroy`. Jaws's release-from-state paths (`state_rm` in `cli.py`) are for a project's own stack, and the foundation has none.
- So the owner first releases the bucket's resources from the foundation's state, with admin credentials, and then merges the entry's removal, which deletes the two roles.
- The bucket and every version in it stay, unmanaged, until the owner deletes them.
- `docs/mirrors.md` holds the procedure. Nobody has given a mirror up yet, so automating it waits for the first time it is needed.

### Docs

- A new `docs/mirrors.md`: the type, the file, the hub's entry, who can do what, onboarding, reading the data as an administrator, recovering a prior version, and giving a mirror up.
- `README.md`, `docs/platform-workflows.md` and `docs/tagging.md` gain the type where they list the others.
- `docs/research-projects.md`'s "must be public" stays true for research projects. `docs/mirrors.md` says a mirror's repository may be private, and why that works.

### The order of work

1. **`terraform-aws-jaws-ci`:** the policies `mirror/read` and `mirror/sync`, and a `ci-sync-role` module that trusts `ref:refs/heads/main` only. Release.
2. **`terraform-aws-jaws-foundation`:** `private-bucket` keeps every version when its noncurrent expiry is null. Release.
3. **`jaws`:** the registry type, `foundation/mirrors.tf`, the project file's kind, the two commands, the workflows, `platform-role`'s `sync`, the docs and the tests. Release.
4. **The hub:** take that release through its upgrade pull request, add the two callers and their row in "For project teams", and update the counts its AGENTS.md and tests hold. The owner adds the first mirror's entry. The hub's release then builds the bucket and the roles.
5. **The consumer:** its file and two workflows, in its own project.

Until step 4's release, a mirror project's roles don't exist and its workflows would fail. So the consumer adds its two workflows after that release, as a research project adds its own after its roles exist.

### Later

None of this is built now. Each is possible without renaming the bucket or moving a key.

- **Readers.** `mirror.readers` in the hub's entry names roles and a folder each. A reader gets `s3:GetObject` under that folder through the bucket policy, as a dataset's readers do. Folders are the access boundary, so a consumer lays its folders out by who may read them.
- **Settings the project owns** (approach C). The bucket moves from the foundation's state to a project stack's: a state move, with no data copied. The project gains an apply role, and its file gains the settings. The hub's entry shrinks to approving them, as it does for a dataset's retention. This wants a GitHub plan that protects `main`.
- **A component.** `kind: mirror` beside a task runner, adopting the bucket under its existing name.

## Left to the builder

- ~~Which module builds the bucket.~~ Decided while planning, 2026-11-29: the foundation family's `private-bucket`, with `component = "mirror"` and `access` left unset, so its policy is the TLS rule and IAM alone decides who reaches it. It needs one change first: `noncurrent_version_expiration_days = null` must keep every version (plan 02). `access` can't be used yet, because under it only administrators delete, and a sync removes current objects.
- **How the stale-run check reads `main`'s head.**
- **The comment's exact wording, and the exit codes,** which follow the CLI's existing ones (1 for AWS, 2 for configuration, 3 for preflight).
- **The tests' layout.**
- **Commit scopes.** The existing ones fit: `cli`, `foundation`, `workflows` and `repo`. No new scope. **(my call)**

## Not yet proven

- **GitHub's immutable subject form on a private Free repository.** The roles trust it through the numeric IDs, as every role here does. The first consumer's first plan proves it.
- **A plan on a Dependabot pull request.** The hub's own Terraform plan already runs on Dependabot's pull requests with an OIDC role, so a mirror's should too. It is unproven for a private repository.
- **The Actions allowance.** GitHub's Free plan includes a monthly allowance for private repositories. Each run here is a minute or two.
