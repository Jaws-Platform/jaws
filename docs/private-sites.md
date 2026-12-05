# Private sites: the `private-site` kind

A **private site** is a static site that only signed-in members of its group may
read. It is served by CloudFront at its own domain in the platform's zone. An edge
function checks a sign-in on every request, against one Cognito user pool that every
private site of the platform shares. A private site can also serve folders of a
[mirror](mirrors.md), which is how its pages show documents that are not public.

| Kind | Source of truth | Written by | Read by |
|---|---|---|---|
| `site` | the repository, built | the project's release | the public, through CloudFront |
| `private-site` | the repository, built | the project's workflow, from `main` | signed-in users of its group, through CloudFront |
| `mirror` | the repository, as it is | the project's workflow, from its default branch | the private sites its `readers` name, through their CloudFront |
| `dataset` | the bucket itself | task instances, append-only | named readers |

A private site has no stack and no state. The foundation builds everything from the
hub's entry, so the repository can change neither its domain nor its users. The
repository's `main` can only publish the built site.

An owner migrating content publication to JAWS Core can set
`production_publisher: core` on the site's entry in `config/projects.yaml`.
The foundation checks that the owner-provisioned `<name_root>-<project>-core-publisher`
role exists, assigns it the sole ordinary writer slot for `prod/`, and retires
the legacy sync role. Core needs IAM permissions to read and write that content
prefix and invalidate that site's distribution. The bucket policy keeps its
read fence outside `prod/`. Omitting the setting restores the legacy sync
role and writer slot in the next protected foundation apply.

## What a project gets

For each private site, the foundation (`foundation/private-sites.tf`) builds:

- **A bucket**, `<name_root>-<project>`, with its content in `prod/`. The
  configured publisher writes there. The distribution reads from it, and a
  Core publisher can verify its objects. The account's admin role and the infra
  apply role can change the bucket.
- **An app client** in the platform's pool, with PKCE and the authorization code
  grant only.
- **An edge function**, `<name_root>-<project>-sign-in`, and its role of the same
  name, which may write its own logs and nothing else.
- **A distribution** at the entry's `domain`, with its certificate and alias
  records, serving `prod/` and the folders each mirror grants it.
- **A sync role**, `<name_root>-<project>-ci-sync`, the only role the project's
  repository can assume. It trusts `refs/heads/main` only.

Once for the platform, when any private site exists, `foundation/sign-in.tf` builds
the user pool `<name_root>-sign-in`, its custom domain `sign-in.<zone>`, a user for
each person any private site names, and a group for each private site, named by its
project key.

## The hub's entry

```yaml
projects:
  example-owner:
    owner_id: "<owner-id>"            # gh api users/<owner> --jq .id
    projects:
      internal:
        description: The team's internal site
        type: private-site
        repository: internal
        repository_id: "<repository-id>"  # gh api repos/<owner>/<repo> --jq .id
        domain: internal.example.com
        sign_in:
          users: [owner-one]          # keys of aws.access.users
```

- A private site needs a `domain` and `sign_in`, and only a private site has
  `sign_in`. It has no `instance_types`, `task_profiles`, `datasets`,
  `max_run_cost_usd`, `databricks` or `mirror`.
- `domain` is in the platform's zone and differs from every other project's domain,
  from the monitoring domain and from `sign-in.<zone>`. It may not sit under a public
  site's `*.preview.<domain>`, nor under a public site's own domain unless that site
  is at the zone's apex, since that site's CI roles may rewrite those records (see
  [Who can do what](#who-can-do-what)). With a private site on the platform, no project
  and no monitoring node may take `sign-in.<zone>`.
- `sign_in.users` names keys of `aws.access.users` ([identity.md](identity.md)), which
  hold each person's name and email. A user who is not there, or none at all, is an
  error, and a platform with a private site needs an `aws.access` section. A user
  listed on two private sites signs in once and can open both.
- The registry refuses, naming the limit, a `<name_root>-<project>-sign-in` over 64
  characters and a mirror's origin access control `<name_root>-<project>/files/<mirror>`
  over 64, before any plan.

## The project's file

```yaml
version: 1
project: internal
repository: example-owner/internal

tags:
  Project: internal
  Environment: prod
  Repository: example-owner/internal
  Owner: example-owner

private_site: {}
```

- A file with a `private_site` section, and no `domain`, `site`, `dev`, `preview`,
  `components` or `mirror`, is a private-site project. Its kind is `private-site`.
- The section is empty and reserves room for settings the project may own later.
- The CLI checks the file against the hub's entry: the project must be a
  `private-site` there, under the same repository.

## Onboarding, in order

1. **The zone's apex needs an A record.** Cognito creates the custom domain
   `sign-in.<zone>` only when the zone's apex, for example `example.com`, resolves.
   Any address will do, a placeholder included. A public site at the apex already
   gives it one. Without it the release fails at `aws_cognito_user_pool_domain.this`.
2. **A hub release that upgrades Jaws, with no private site in it.** This release
   gives the infra plan role `private-site/read` and the infra apply role
   `private-site/read` and `private-site/manage`, and lets the apply role create the
   two Lambda@Edge service-linked roles.
3. **A later pull request** adds the entry, its users and the mirrors' `readers`,
   then its own release.
4. **The project's deploy workflow**, which finds the distribution by the site's
   domain.

**The first private site goes in a later hub release than the upgrade, never in the
same one.** One apply can't both attach a policy to its own role and rely on it. The
plan of the pull request that adds the site must already read CloudFront's cache
policies, and its apply must already hold `private-site/manage`, so the upgrade's
release grants them first.

**The room rule.** IAM attaches at most ten managed policies to a role. The infra
apply role holds five fixed policies, plus one `ecr/push` per image repository,
plus one `ecr/pull` per repository with a hub, plus the two private-site policies
when they fit. With a hub and no `ecr.repository` it holds nine with the
two new ones: `tfstate/write`, `foundation/read`, `foundation/manage`,
`databricks/read`, `ecr-public/pull`, `ecr/push`, `ecr/pull`, `private-site/read` and
`private-site/manage`. Beside a hub, the old CLI image's repository (`ecr.repository`
in `config/tool.yaml`) leaves it nine without them, so the roles take no private-site
grant, and a private site on that platform fails the plan with a message naming
`ecr.repository`. It never fails mid-apply with `LimitExceeded`. Remove
`ecr.repository` in a release before the private site's. The Lambda@Edge
service-linked roles follow the same rule.

### The first release's risks

- **Tagging on create.** The apply role may create a user pool, a distribution and a
  certificate, and relies on IAM putting the request's tags in `aws:ResourceTag` for
  the tag call that follows. If a service authorizes the tags otherwise, the apply
  fails at `module.sign_in_pool[0]`'s `aws_cognito_user_pool.this` with
  `AccessDeniedException` naming `cognito-idp:TagResource`. Read it in the apply's
  log, in the job's `.jaws/` artifact. The pool is the first private-site resource, so
  nothing else is half-built. The fix is a patch to the CI policies, then a pin bump.
  `cloudfront:TagResource` on `CreateDistribution` and `acm:AddTagsToCertificate` on
  `RequestCertificate` would fail the same way and take the same fix.
- **The apex's A record** (step 1).
- **One job plans and applies.** `archive_file` builds the edge function's package at
  plan time, under the working copy's `.terraform/`, and the apply uploads it from
  there. `jaws platform apply foundation` plans to `<workdir>/tfplan` and applies it
  in the same working copy and the same process, and a hub's release does that in one
  job. A plan saved by one job and applied by another on a fresh checkout has no
  package to upload. Keep plan and apply in one job.

## The project's workflow

A project builds its site, uploads it as an artifact with `index.html` at its root,
and calls its hub's copy of `private-site-deploy.yml` at `@live`:

```yaml
# .github/workflows/deploy.yml
name: Deploy
on:
  push:
    branches: [main]
permissions: {}
jobs:
  build:
    runs-on: ubuntu-latest
    permissions: { contents: read }
    steps:
      - uses: actions/checkout@v7
      # the project's own build, writing ./site
      - uses: actions/upload-artifact@v4
        with: { name: site, path: site }
  deploy:
    needs: build
    uses: Example-Hub/platform/.github/workflows/private-site-deploy.yml@live
    with:
      artifact: site
    permissions: { contents: read, id-token: write }
```

- It runs `jaws private-site deploy` as the sync role, for a push to the default
  branch only, which must be `main`: the role trusts `refs/heads/main`. Any other
  event fails before it assumes a role.
- A run behind `main`'s head stops as a success, so a re-run of an old run can never
  move the site backwards. Its job holds the group `private-site-deploy` and is never
  cancelled.
- A role that can't be assumed fails the run. The check is `<prefix> private-site
  deploy`, `deploy / deploy / <prefix> private-site deploy` through a hub.
- Add the workflow after the hub's release has built the role.

### What a deploy does

- It finds its distribution as the one whose aliases hold the site's `domain`,
  paging through `cloudfront:ListDistributions`. With none, or more than one, it stops
  before it uploads anything. The hub's entry holds no distribution ID, and nobody
  records one.
- It refuses, before any upload, an artifact with no `index.html`, with a symbolic
  link, or with any file under `files/`, naming the paths.
- It lists `prod/` only, uploads what changed (the same bytes are the same ETag),
  uploads HTML last, and deletes last. A failed upload stops before any delete or
  invalidation. A delete S3 reports errors for exits non-zero, naming the keys.
- It invalidates the paths it changed: every key it uploaded or deleted, and for a
  changed `<dir>/index.html` also `/<dir>/` and `/<dir>`, which the edge function
  serves it at. The root `index.html` also invalidates `/`. A deploy that changes
  nothing invalidates nothing.
- A path percent-encodes only what CloudFront's guide asks: non-ASCII characters, as
  UTF-8, control characters and RFC 1738's unsafe characters (a space,
  `"#%<>[\]^{|}` and the backtick). Everything else stays literal, `*` included, so a
  key ending in `*` works as a CloudFront wildcard, which only widens the
  invalidation.
- A changed key holding `~` or `?` makes the deploy invalidate `/*`: CloudFront
  refuses a `~`, encoded or not, and reads a `?` as the start of a query string. Past
  100 paths, the deploy invalidates `/*` too.
- **`/files/` is reserved in the artifact.** The distribution routes
  `/files/<mirror>/<folder>` to the mirrors, so the site's own files never go there.
- **A failed invalidation** fails the run after the uploads and deletes, which stand,
  so the bucket is new and CloudFront may keep serving old copies until they expire.
  A re-run, or a push of the same content, finds nothing to change, uploads nothing
  and invalidates nothing, because the paths come only from keys uploaded or deleted.
  Recover in one of three ways: wait out the cache; push again with the affected
  files actually changed; or have an administrator run
  `aws cloudfront create-invalidation --distribution-id <id> --paths "/*"`. The ID is
  `distribution_id` in the foundation's `private_sites` output, or the entry of
  `aws cloudfront list-distributions` whose aliases hold the site's domain. The sync
  role can invalidate only its own distribution, and only from CI. The same
  administrator `create-invalidation` applies after a failed upload or delete, because
  a re-run finds the files uploaded before the failure unchanged and doesn't
  invalidate them.

## The sign-in, from the user's side

1. **The invitation.** After the release that adds them, Cognito emails the person a
   temporary password, from its default sender, to the email their `aws.access.users`
   entry holds. The invitation expires, and the person needs a new one:
   `aws cognito-idp admin-create-user --user-pool-id <user_pool_id> --username <user
   name> --message-action RESEND`. The user name is the `aws.access.users` key.
2. **The first sign-in.** They open the site's domain and are sent to
   `sign-in.<zone>`. They sign in with the temporary password and are asked to choose
   a password.
3. **Setting up TOTP.** MFA is required. Managed login asks them to register an
   authenticator app, by its QR code, and to enter its code. Every later sign-in asks
   for the password and a code.
4. **The session.** They are sent back to the page they asked for. The ID token lasts
   an hour and is refreshed from the refresh token, which lasts 12 hours, so a session
   ends at most 12 hours after its sign-in. `/_auth/sign-out` ends it earlier.

Passkeys are not available yet: the password is the only first factor, and the pool
has no WebAuthn configuration until
[Jaws-Platform/terraform-aws-jaws-private-site#9](https://github.com/Jaws-Platform/terraform-aws-jaws-private-site/issues/9).
Passkeys will bind to `sign-in.<zone>`, so it is the one name that is costly to change.

The user's recovery is by verified email.

## Who can do what

| Who | Site files | Mirror files | Distribution, function, pool, policies |
|---|---|---|---|
| A signed-in user in the site's group | read, through CloudFront | read the granted folders, through CloudFront | nothing |
| Anyone else, through the site's domain | nothing: a redirect to sign in | nothing | nothing |
| The project's `ci-sync`, from its `main` | add, replace and remove under `prod/`; never read | nothing | create invalidations on its own distribution only; list every distribution's metadata |
| The site's distribution | read `prod/` | read and list the granted folders | n/a |
| The edge function's role | nothing | nothing | write its own logs |
| The platform's plan role, from the hub's pull requests | can list | can list | read |
| The platform's apply role, at the hub's release | its policy allows it | its policy allows it | write |
| The account's administrators | everything | everything | everything |

These are the decisions to know about, none of which the reviews found a way to
close from inside Jaws:

- **The sync role can list the account's distributions' metadata, but no content.**
  `cloudfront:ListDistributions` takes no resource, so the role reads every
  distribution's aliases, origins and settings, never an object. It uses that to find
  its own. `CreateInvalidation` stays pinned to the site's exact distribution ARN, so
  a wrong match could never invalidate another site.
- **A public site's CI roles may rewrite the ACM validation records under its
  domain.** `static-site/deploy` lets them write `_*.<site domain>`, which matches the
  validation record of every certificate for a name under that domain. So the registry
  refuses a private site under a public site's domain, such as
  `internal.guitar.example.com` beside a site at `guitar.example.com`, naming both
  projects. A site at the zone's apex is exempt: its roles may write `_*.<apex>`, where
  every certificate's validation record in the zone lives, so refusing would refuse
  every private site. That case is an open owner decision:
  [Jaws-Platform/jaws#418](https://github.com/Jaws-Platform/jaws/issues/418).
- **HTML or SVG in a granted mirror folder runs on the site's own origin.** CloudFront
  serves it at `https://<domain>/files/<mirror>/<folder>`, so a script in it runs with
  the signed-in visitor's session and can read every other folder granted to the site.
  Whoever can push the mirror's `main` controls those files. A CSP sandbox on mirror
  responses is pending: [Jaws-Platform/terraform-aws-jaws-private-site#14](https://github.com/Jaws-Platform/terraform-aws-jaws-private-site/issues/14).
  Until then, grant folders of documents you trust.
- **Whoever can push the site's `main` can make a page that reads every granted
  folder.** A site's pages run as same-origin script with the signed-in visitor's
  session, so a page can fetch every folder granted to the site and send it anywhere,
  the next time a signed-in user opens it. They still can't add a user, open a folder
  or switch the sign-in off. On a site with one author the owner accepts this, as for
  the mirror. Protect `main` where the repository's plan allows.
- **The sync role trusts a branch, not an event.** Every workflow that runs in the
  default branch's context carries its subject, so no workflow on the default branch
  may check out and run a pull request's code in a job that has `id-token: write`.
- **A file's name is not a secret.** The platform's roles can list a bucket's key
  names, as for a mirror.

The pool's users are created and deleted by the hub's release alone. A user whom no
private site names any longer is deleted at the next release, and the plan names
them.

## Granting a mirror folder

A mirror's entry names the private sites that may serve its folders
([mirrors.md](mirrors.md#readers)):

```yaml
      handbook:
        description: The team's handbook, mirrored to a private bucket
        type: mirror
        repository: handbook
        repository_id: "<repository-id>"
        mirror:
          readers:
            internal: [documents/policies/, documents/onboarding/]
```

- A reader is a private-site project on this platform. Anything else is an error.
- A folder is a key prefix of segments of `[A-Za-z0-9._-]`, each followed by `/`, none
  `.` or `..`, not the root, and none overlapping another of the same reader. It
  becomes a CloudFront path pattern, where `*` and `?` are wildcards, and an IAM
  resource, so this is the one set every layer accepts. The registry refuses
  anything else, naming the folder, before any plan.
- A private site serves at most 24 folders across all its mirrors, which is
  CloudFront's default of 25 cache behaviors less the site's own.
- A folder is served at `/files/<mirror>/<folder>`, for example
  `/files/handbook/documents/policies/`. A folder need not exist yet.
- A request under the mirror but outside every granted folder falls to the site's own
  behavior and gets S3's error.
- Removing a folder from `readers` revokes it at the hub's release: the site's routes
  and the bucket policy both lose it.
- The mirror's bucket must use SSE-S3, which an origin access control reads with no
  key policy. Do not change a mirror to SSE-KMS without changing this design.
- Mirror behaviors cache nothing, errors included, so a replaced document is never
  served stale.

### Listing a folder

A `GET` to a granted folder's path ending in `/` is a listing. The edge function
rewrites it to S3's `ListObjectsV2` on the mirror's bucket with `prefix=<folder>`,
carrying the viewer's `continuation-token` if it sent one and dropping every other
query parameter.

- **A listing is recursive.** It returns every key under the folder, sub-folders
  included, with no `delimiter`, as S3's XML: key names, sizes, ETags and dates. A
  site groups the keys by path itself.
- **A page holds up to 1,000 keys.** When the response says `IsTruncated`, the page
  fetches the same path with `?continuation-token=<NextContinuationToken>`.
- It lists only a granted folder, never the bucket's root, behind the same sign-in.

### No custom 404

The distribution has no custom error page, and the site's `404.html`, if it has one,
is not used. CloudFront fetches a custom error page without running the edge function,
so the page would be served to anyone. A missing page returns S3's own error, `403
AccessDenied` or `404 NoSuchKey`, never a page and never content. A site that wants a
friendly not-found page renders it client-side.

## Cutting a user off

In this order:

1. **Disable them**, which acts at once:
   `aws cognito-idp admin-disable-user --user-pool-id <user_pool_id> --username <user name>`.
   The module ignores a user's `enabled` afterwards, so a later apply does not
   re-enable them.
2. **Sign them out everywhere**:
   `aws cognito-idp admin-user-global-sign-out --user-pool-id <user_pool_id> --username
   <user name>`. Run it **before** any apply that deletes the user: it fails with
   `UserNotFoundException` on a deleted user. It invalidates their refresh tokens, so
   a session can't be refreshed. It does not clear the managed login's own cookie.
3. **Remove them** from `sign_in.users` in the hub, and from `aws.access.users` if
   they leave the platform ([identity.md](identity.md#offboarding)), then release.
   Removing them from a site's `sign_in.users` takes them out of its group, and from
   every site's, out of the pool.
4. To let them back in before step 3: `aws cognito-idp admin-enable-user` with the
   same arguments.

**Know the remaining window.** Each site's edge function verifies the ID-token cookie
offline, so a site still honors an ID token already issued until it expires: up to 60
minutes. The user is not signed in after that, and cannot refresh.

The pool's ID is in the foundation's outputs, or `aws cognito-idp list-user-pools`.

## Reading the edge function's logs

When a sign-in fails, read the function's logs. It logs one line per decision, with
the outcome and the path, never a cookie, a token, a code or an email. Lambda@Edge
writes them in the region that served the request, to the log group
`/aws/lambda/us-east-1.<name_root>-<project>-sign-in`, in each region that served a
request. Look in the region nearest the user first. No alarms exist at first.

The function's runtime is `nodejs24.x`, which Lambda supports until 2028-04-30. After
that date a change to the function's configuration, such as a granted folder or a
domain, can't be deployed until the module moves it to a newer runtime.

## Monitoring and cost

For a site with a few users, the costs are CloudFront requests, Lambda@Edge
invocations and Cognito monthly active users, each expected to be near zero. Every
resource carries the foundation's tags, and its module's name as `Component`, so its
cost shows in the platform's views ([tagging.md](tagging.md)).

## Giving a private site up

By hand.

- **Removing the entry** deletes the distribution, the role and the app client. The
  edge function can't be deleted until CloudFront drops its replicas, which takes
  hours, so the first release may fail on it, and a later one finishes.
- **The bucket keeps `prevent_destroy`,** which `site-bucket` hard-codes. Remove it
  from the foundation's state first, by hand, with `terraform state rm`.
- **Removing the last private site leaves the pool in place,** because it has
  deletion protection. The plan fails until the owner removes `module.sign_in_pool[0]`
  from the foundation's state. Whether to delete the pool is then the owner's choice.
