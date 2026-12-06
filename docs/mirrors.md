# Mirror projects: the `mirror` kind

A **mirror** is a private, versioned S3 bucket whose current objects are kept
equal to folders of a repository. It is for files that are small and
hand-curated enough to live in git, and are reviewed by pull request, but also
need to exist in S3: a company's documents, private runbooks, reference data.

The repository is the source of truth. Nobody writes the bucket directly, and it
can always be rebuilt from the repository. What separates Jaws's three
bucket-shaped kinds is where the truth lives:

| Kind | Source of truth | Written by | Read by |
|---|---|---|---|
| `site` | the repository, built | the project's release | the public, through CloudFront |
| `mirror` | the repository, as it is | the project's workflow, from its default branch | the private sites its [`readers`](#readers) name, through their CloudFront |
| `dataset` | the bucket itself | task instances, append-only | named readers |

A mirror project is only a mirror. It has no stack, no state prefix and no apply
role, and its repository may be private ([why that works](#a-private-repository)).

## What a project gets

For each mirror project, the foundation builds, at the hub's release
(`foundation/mirrors.tf`):

- **The bucket,** `<name_root>-<project>-mirror`, for example
  `jaws-handbook-mirror`:
  - private: all public access blocked, `BucketOwnerEnforced`, SSE-S3 with a
    bucket key, and a policy that denies requests without TLS;
  - versioned, always: an overwrite or a removal keeps the old version;
  - kept: Terraform refuses to destroy it, and current objects never expire.
    Old versions are kept forever unless the hub's entry sets
    `expire_noncurrent_days`;
  - tagged `Component = mirror` and `Name`. Its other tags are the foundation's,
    as for every resource the foundation creates for a project
    ([tagging.md](tagging.md)), so its cost shows under the platform, by
    `Component` and `Name`.
- **The plan role,** `<name_root>-<project>-ci-plan`, which the project
  repository's `pull_request` runs assume. It may list the bucket, and nothing
  else.
- **The sync role,** `<name_root>-<project>-ci-sync`, which runs on the project
  repository's `main` assume. It may list the bucket, and add, replace and
  remove its current objects. It can't read an object back, delete a version,
  or change the bucket's configuration.

## The hub's entry

Onboarding is one change to `config/projects.yaml` in the hub, as for every
kind:

```yaml
projects:
  example-owner:
    owner_id: "<owner-id>"            # gh api users/<owner> --jq .id
    projects:
      handbook:
        description: The team's handbook, mirrored to a private bucket
        type: mirror
        repository: handbook
        repository_id: "<repository-id>"  # gh api repos/<owner>/<repo> --jq .id
        # mirror:
        #   expire_noncurrent_days: 365   # optional; left out, every version is kept
```

- `gh api repos/<owner>/<repo> --jq .id` answers for a private repository the
  caller can see.
- `mirror.expire_noncurrent_days` is the only setting. It lives in the hub
  because whoever may write a bucket's lifecycle may expire everything in it.
- A mirror has no `domain`, `instance_types`, `task_profiles`, `datasets`,
  `max_run_cost_usd` or `databricks`, and only a mirror has a `mirror` entry.
- `mirror.readers` is [below](#readers).
- The hub is usually public: the project's name, description, repository name
  and bucket name show in its configuration, logs and plan comments. A file's
  name and contents never do.

## Readers

`mirror.readers` maps private-site projects on this platform to folders of the
mirror they may serve ([private-sites.md](private-sites.md)):

```yaml
        mirror:
          readers:
            internal: [documents/policies/, documents/onboarding/]
```

- A reader is a `private-site` project in the same registry. Anything else is an
  error. Role readers are [not built yet](#not-built-yet).
- A folder is a key prefix of segments of `[A-Za-z0-9._-]`, each followed by `/`,
  none `.` or `..`, not the root, and none overlapping another of the same reader.
  A reader names at least one. A private site serves at most 24 folders across all
  its mirrors.
- The site serves a folder at `/files/<mirror>/<folder>`, to its signed-in users
  only, and a path ending in `/` lists it, recursively, in pages of up to 1,000
  keys. The mirror's bucket policy gains `s3:GetObject` and `s3:ListBucket` on those
  folders for that site's distribution alone. Removing a folder revokes it at the
  hub's release. A folder need not exist yet.
- The bucket stays on SSE-S3, which the distribution reads with no key policy.
- **HTML or SVG in a granted folder runs on the site's own origin,** with the
  visitor's session. Whoever can push the mirror's `main` controls it, so grant
  folders of files you trust
  ([private-sites.md](private-sites.md#who-can-do-what)).

## The project's file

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

- `paths` is one or more folders of the repository. Each is relative, ends in
  `/`, has no `.` or `..` segment, and is not the repository's root. No two
  overlap.
- **A key is the file's path in the repository.** `documents/legal/x.pdf` in the
  repository is `documents/legal/x.pdf` in the bucket. There is no prefix
  setting and no renaming, so a folder is also the unit a reader is
  granted.
- A mirror's file has nothing else: no `domain`, `site`, `dev`, `preview` or
  `components`.
- The CLI checks the file against the hub's entry: the project must be
  onboarded as a mirror, under the repository the file names.

## The workflows

A project adds two workflows, each one call to its hub's copy at `@live`:

```yaml
# .github/workflows/mirror-plan.yml
name: Mirror plan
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
name: Mirror sync
on:
  push:
    branches: [main]
permissions: {}
jobs:
  sync:
    uses: Example-Hub/platform/.github/workflows/mirror-sync.yml@live
    permissions: { contents: read, id-token: write }
```

- **`mirror-plan.yml`** runs `jaws mirror plan` as the plan role and posts one
  sticky comment: which files merging would add, change and remove. It writes
  nothing. Without the comments App's key, `github-actions` posts the comment.
- **`mirror-sync.yml`** runs `jaws mirror sync` as the sync role on every push
  to the default branch, which must be `main`: the foundation builds the sync
  role to trust `refs/heads/main`, and a repository whose default branch has
  another name fails at "Assume the role". It uploads what was added or
  changed, then removes what the repository no longer has. A push that changes
  no mirrored file syncs nothing, and a push whose commit message skips CI
  (`[skip ci]`) is not mirrored until the next push.
- The check names are `plan / plan / <prefix> mirror plan` and
  `sync / sync / <prefix> mirror sync`.
- **A run that can't assume its role fails,** plan or sync. A sync that skipped
  would leave every push green while the bucket stopped following the
  repository, and a bucket nobody looks at would show no sign of it. Add the two
  workflows after the hub's release has built the roles.

### What a sync does

The mirror is every file under the declared folders, at the checked-out commit.

- **Same means same bytes.** A file is unchanged when the object's ETag is the
  file's MD5. An unchanged file is never uploaded, so a sync adds no version of
  it.
- **Added and changed files** are uploaded with their content type, so a browser
  opens a PDF, and with the commit as object metadata, `jaws-commit`.
- **A file the repository no longer has** is removed. On the versioned bucket
  that adds a delete marker, and the old version stays.
- **The bucket holds nothing else.** A key outside every declared folder is
  removed like any other file the repository doesn't have. Dropping a folder
  from `paths` therefore removes its objects from the bucket's current view, and
  the plan says so.
- **Uploads run first and removals last.** A run that fails partway exits
  non-zero, naming the upload that failed or the keys S3 refused to remove.
  The next run compares again and finishes the job.
- **A declared folder that isn't there stops the run, and so does an empty
  one,** at any depth. Read as "no files", either would plan the removal of
  everything under it. Git tracks no empty directory, so in a checkout an empty
  one is a submodule that was not checked out: a mirror does not support
  submodules.
- **The bucket's ETags must be MD5s.** A sync stops, before it removes anything,
  if S3 answers an upload with another kind of ETag: the bucket's default
  encryption is then no longer SSE-S3, and every sync would upload every file
  again.
- **A symbolic link is refused,** and so is a Git LFS pointer: a mirror holds
  the files themselves. A file too big for git belongs in a
  [dataset](datasets.md).

### Only the head of the default branch syncs

Before it assumes its role, a sync compares its commit with the default
branch's head. A run that is behind stops as a success, with a notice that
names the newer commit: that commit's own run syncs. So a re-run of an old run
can never move the bucket backwards. One sync runs at a time for a repository,
and a run in progress is never cancelled. GitHub keeps one waiting run for a
group, though: re-running an old sync while one is running and the head's is
waiting cancels the waiting one, and the re-run then stops as behind. If a
Mirror sync shows as cancelled, re-run the latest one.

### The plan comment

| Plan | Alert |
|---|---|
| No changes | `NOTE`: merging will not change the bucket |
| Adds and changes only | `WARNING`, with the counts |
| Any removal | `CAUTION`, naming how many files leave the bucket's current view |
| The plan failed | `CAUTION`, with the error |

The table lists at most 40 files, removals first, and says how many more there
are. The last line shows what the hub approved for the bucket: `versioned`, and
whether old versions expire.

## Who can do what

| Who | Files | Key names | Bucket settings |
|---|---|---|---|
| The project's plan role, from its pull requests | nothing | list | nothing |
| The project's sync role, from its `main` | add, replace and remove current objects; never read | list | nothing |
| The platform's plan role, from the hub's pull requests | nothing | can list | read |
| The platform's apply role, at the hub's release | none through any Jaws workflow; its policy allows it (below) | can list | write |
| The account's administrators | everything | everything | everything |

- **Nothing a project's repository can do erases history.** Neither of its roles
  holds `s3:DeleteObjectVersion`, or anything that writes the bucket's
  configuration, policy or versioning. A bad push to `main` can only add
  versions and delete markers, which an administrator can undo. With
  `expire_noncurrent_days` set, that push starts the clock on the versions it
  replaces, so they can be recovered only inside that window.
- **The bucket has no deny fence.** Its policy is the TLS rule alone, so IAM
  alone decides who reaches the objects: any principal in the account whose IAM
  allows S3 on `<name_root>-*` buckets, or on every bucket, can read, replace
  and permanently delete them. Today that is the account's administrators and
  the platform's apply role, whose `foundation/manage` grants `s3:*` on
  everything named `<name_root>-*`, objects included. That role runs only in
  the hub's `prod` environment, from its `main`, and no Jaws workflow touches a
  mirror's objects as it. A policy that names who may reach the objects, as a
  site's bucket and the state bucket have, is [not built yet](#not-built-yet).
- **The sync role trusts a branch, not an event.** Every workflow that runs in
  the default branch's context carries its subject, not only a push:
  `pull_request_target`, `issue_comment`, `workflow_run`, and scheduled or
  dispatched runs on the branch. `mirror-sync.yml` itself refuses every event
  but a push, but the role can't tell another workflow apart. So no workflow on
  the default branch may check out and run a pull request's code in a job that
  has `id-token: write`.
- **The platform's roles can list key names.** Terraform refreshes a bucket with
  `HeadBucket`, which S3 authorizes as `s3:ListBucket`, the action that also
  lists objects; no condition key separates the two. The same holds for every
  dataset, records and site bucket. The platform's plan role is assumable from
  the hub's own pull requests, never a fork's, and no Jaws workflow lists a
  mirror's objects as it.
- **So a file's name is not a secret.** Keep anything sensitive out of file
  names, as AWS advises for any object key.

## Onboarding a mirror project

1. **Create the repository.** It may be private.
2. **In the hub,** add the project's entry to `config/projects.yaml`, and
   release. The foundation's apply builds the bucket and the two roles.
3. **In the project,** merge `jaws.yaml` and the two workflows. The first sync
   uploads every file under the declared folders.

Before step 2's release the roles don't exist, and both workflows would fail.

## Reading the data

No Jaws workflow reads a mirror's objects, and only a private site named in `readers` serves folders of one. An administrator can read it, with the admin profile:

```sh
aws s3 ls --recursive s3://jaws-handbook-mirror/documents/

# Which commit put an object
aws s3api head-object --bucket jaws-handbook-mirror --key documents/legal/x.pdf \
  --query 'Metadata."jaws-commit"'

# A prior version of a file that was changed or removed
aws s3api list-object-versions --bucket jaws-handbook-mirror --prefix documents/legal/x.pdf
aws s3api get-object --bucket jaws-handbook-mirror --key documents/legal/x.pdf \
  --version-id <version-id> x.pdf
```

To check that the bucket is current, open a pull request: an unchanged mirror
plans no changes.

To restore a file to the mirror, restore it in the repository. The bucket
follows.

## Giving a mirror up

By hand; Jaws automates none of it.

1. Removing a mirror's entry would fail the foundation's plan, a required check
   of the hub: the bucket has `prevent_destroy`. So the owner first releases the
   bucket's resources from the foundation's state, with admin credentials:
   everything under `module.mirror_bucket["<project>"]`.
2. Then the hub's pull request removes the entry, and its release deletes the
   two roles.
3. The bucket and every version in it stay, unmanaged, until the owner deletes
   them. On a versioned bucket, every version and delete marker has to be
   removed before the bucket can be.

## A private repository

A research project's repository must be public, because the hub's plans and
applies check it out with the hub's own token, and task instances fetch it
anonymously ([research-projects.md](research-projects.md#onboarding-a-research-project)).
A mirror's repository may be private, because nothing outside it ever reads it:

- Everything the foundation builds comes from the hub's entry. The hub's
  project plans, its by-hand applies and its data-access sweep each leave a
  mirror project out.
- `mirror-plan.yml` and `mirror-sync.yml` run in the project's own repository
  and check it out with that run's own token.
- The plan comment, with its file names, is posted on the project's own pull
  request, and the run's log is the project's own.

It also works on GitHub's Free plan, where a private repository can have no
environment and no branch ruleset: the sync role trusts the default branch's
ref, and holds too little to erase anything.

## Not built yet

- **A hardened bucket policy:** one that names who may reach the objects and
  denies everyone else, whatever their IAM allows. `private-bucket`'s `access`
  can't express a mirror yet: under it only administrators delete, and a sync
  removes current objects.
- **Role readers.** `mirror.readers` names private sites only. Naming roles and a
  folder each, granted through the bucket policy as a dataset's readers are, would
  take another key.
- **Settings the project owns.** A project stack that plans the bucket on the
  project's own pull requests and applies it at its release, as a site does.
  The bucket would move from the foundation's state to the project's, with no
  data copied. It wants a GitHub plan that protects `main`.
- **A mirror beside other components,** such as a task runner, in one project.

### Hand the writer to Core

Pause the legacy sync workflow and wait for active sync runs before changing
writers. In the hub registry set `production_publisher: core` on the mirror
project. The protected foundation release retires its legacy sync role and
retains the existing bucket with its reader grants and version history. Review
that plan before approving the release. Enroll the Core writer separately with
the approved prefixes and versioned plan. Enable it after the legacy role has
been retired.

To restore V1, pause the Core writer and wait for active runs. Remove the
`production_publisher` setting through the protected foundation release, then
restore the previous project workflow. Review the legacy sync plan with care
because it proposes removals for destination keys absent from the source.
