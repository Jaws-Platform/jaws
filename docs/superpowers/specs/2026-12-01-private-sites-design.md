# Private sites: a site behind a sign-in, with mirror readers

**Status.**
- Drafted on 2026-12-01. The owner chose the shape that day: a Cognito sign-in checked at the edge by Lambda@Edge, and documents served live from a mirror bucket, a folder at a time. The owner then approved the draft the same day, taking the default of every question in [Questions for the owner](#questions-for-the-owner). Nothing is built.
- The first consumer is the owner's private internal site, in its own repository. Its pages are designed in that project after this ships, as the mirror spec left its consumer to its own project.
- Calls marked **(my call)** were made by the author, not the owner. The owner reads them with this document and can change any of them. The ones that are hard to change later are also listed in [Questions for the owner](#questions-for-the-owner).
- This builds the `readers` that the mirror spec ([2026-11-29-mirror-projects-design.md](2026-11-29-mirror-projects-design.md), "Later") reserved, for one kind of reader: a private site. Role readers stay for later.
- *(Amended 2026-12-02.)* Plans 01 to 04 were built overnight. What the build found is marked *(Amended 2026-12-02 …)* where it changed this document. Plan 05, the Jaws integration, is written.

## Intent

The owner wants an internal site, at a subdomain of the platform's zone, that only they can open. Behind the sign-in it shows sensitive business information, including some of the documents that a mirror project already keeps in S3. Not every document is exposed, only the folders the owner chooses.

Jaws can't do this today:
- **Every site is public.** The static-site module serves a bucket prefix through CloudFront to anyone. Its one viewer function rewrites `/dir/` to `/dir/index.html`. Jaws has no sign-in anywhere outside the AWS access portal.
- **A site's release can't run from a private repository on GitHub's Free plan.** The site's apply role trusts `environment:prod`, and Release Please runs in a `release` environment. A private repository in an organization on the Free plan can have no environment.
- **Nothing reads a mirror.** `mirror.readers` is reserved, and the registry refuses it.

A **private site** is a new type. By where the truth lives, it sits beside the other bucket-shaped types:

| Type | Source of truth | Written by | Read by |
|---|---|---|---|
| `site` | the repository, built | the project's release | the public, through CloudFront |
| `private-site` | the repository, built | the project's CI, from `main` | the users the hub names, after signing in, through CloudFront |
| `mirror` | the repository, as it is | the project's CI, from `main` | private sites the hub names, a folder each |
| `dataset` | the bucket itself | task instances, append-only | named readers |

So a private site is a site whose infrastructure is owned the way a mirror's is: the hub builds everything, and the repository only pushes files.

## Goals

1. **Nothing is served without a sign-in.** Every request to a private site's domain, for a page, an asset or a document, passes a check at the edge first. A request without a valid session gets a redirect to sign in, never content.
2. **The hub decides who signs in and what they can read.** Users, the sites they may open and the mirror folders each site may read are all in the hub's configuration and reviewed there. A change takes effect at the hub's release.
3. **Nothing the project's repository can do removes the sign-in or widens access.** Its only role uploads files and invalidates the cache. It can't change the distribution, the edge function, the user pool or any bucket policy.
4. **A document is read where it lives.** A mirror's files are served from the mirror bucket, scoped to the folders granted, and never copied.
5. **It works for a private repository on GitHub's Free plan,** with no environment, no ruleset and no token but the job's own, as a mirror does.
6. **It gets what every Jaws project gets:** derived names, the standard tags, least-privilege OIDC roles, and guardrails that live in the hub.
7. **A sign-in is strong.** No self sign-up, and MFA is required. *(Amended 2026-12-02, from the overnight build. The draft added "and a passkey can be used". For now a user signs in with a password and TOTP. Cognito allows `WEB_AUTHN` beside required MFA only when the pool's `FactorConfiguration` is `MULTI_FACTOR_WITH_USER_VERIFICATION`, and the AWS provider (6.74) can't set it. Passkeys are the follow-up Jaws-Platform/terraform-aws-jaws-private-site#9.)*

## Non-goals

- **Previews and a dev environment.** A private site has production only. A preview would be a second public face, or a second distribution to protect, for a site with one author.
- **A plan comment on pull requests.** The project's own CI builds the site on a pull request. A file plan like the mirror's can come later.
- **Role readers of a mirror,** such as a task reading a folder. The shape below leaves room for them.
- **Identity Center as the identity provider.** See [Approaches](#approaches). Later.
- **Per-page or per-user permissions inside a site.** A user who may open a site can see everything in it, including every mirror folder it reads. Folders a user shouldn't see belong to another site.
- **Writes.** Nothing a private site serves can change a bucket. The mirror is still read-only, everywhere.
- **Public sites.** `site` is unchanged.

## Anti-goals

- **A cached or stored copy of protected content that skips the check.** The check runs on every request, before the cache, and responses tell browsers and shared caches not to store them.
- **A token, a cookie or an email in a log.** The edge function logs only outcomes, such as "redirected to sign in" or "token expired".
- **A secret in the edge function.** Lambda@Edge has no environment variables, so anything it knows is in its code package. The app client is public and uses PKCE, so it has no secret to hide.
- **A project role that can reach the sign-in.** No role a project's repository can assume can update the distribution, the function, the user pool or a bucket policy.
- **A reader with the whole mirror.** A private site reads only the folders its grant names, and the mirror's bucket policy enforces that as well as the distribution's routes.

## Constraints

- **GitHub Free.** As in the mirror spec: a private repository in an organization on the Free plan can have no environment and no branch ruleset. A role that a private project assumes can trust only a ref, so `main` is unprotected, and anyone who can push to it can run code as that role.
- **The hub is public.** A private site's name, domain, user names and granted folder names show in the hub's configuration, logs and plan comments. A domain is public anyway, in certificate transparency logs. The sign-in protects the site, not the name.
- **Lambda@Edge.**
  - The function lives in `us-east-1`, and a distribution names a published version, never `$LATEST`.
  - No environment variables, so configuration is baked into the package.
  - A viewer-request function gets 5 seconds and 128 MB, and a generated response body is capped at 40 KB.
  - A cache behavior can't have both a CloudFront Function and a Lambda@Edge function on viewer request. So the edge function also does the static-site module's index rewrite.
  - Its execution role trusts `lambda.amazonaws.com` and `edgelambda.amazonaws.com`.
  - Its logs land in CloudWatch in whichever region served the request.
  - A function can't be deleted until CloudFront has removed its replicas, which takes hours.
- **CloudFront Functions can't verify Cognito's tokens.** Cognito signs with RS256, and the CloudFront Functions runtime offers only hashes and HMAC.
- **A cache behavior is chosen on the viewer's path, before the viewer-request function runs.** A URI the function rewrites is what the cache key and the origin see. The design leans on this to serve a mirror under a prefix of the site's own paths.
- **Cognito passkeys bind to a relying party ID** derived from the sign-in domain. Changing the domain later means every user registers their passkeys again. *(Amended 2026-12-02: this binds once passkeys are on, follow-up #9. Until then a new sign-in domain costs a new certificate and Cognito domain, not anyone's passkeys.)*
- **A Cognito custom domain needs its parent to resolve.** Cognito creates `sign-in.<zone>` only when `<zone>` has an A record, so the zone's apex needs one before the release that builds the pool. A public site at the apex gives it one. *(Amended 2026-12-02, from `user-pool`'s README.)*
- **The foundation's apply role manages no CloudFront, ACM, Lambda or Cognito today.** `foundation/manage` covers IAM, Route 53 and S3. A private site needs a new catalog policy for the platform's roles.
- **Every resource comes from a module family** pinned to an exact version (jaws AGENTS.md), so a private site is built in modules first. They go in a new family, `Jaws-Platform/jaws-private-site/aws` (repository `terraform-aws-jaws-private-site`), which leaves `jaws-static-site` and every public site untouched. *(Amended 2026-12-01, while planning, at the owner's request. The draft extended `jaws-static-site`.)*
- **No owner values in product files.** This document, the docs and the tests use placeholders (`tests/test_no_owner_values.py`).
- **The owner edits the hub's configuration.** An agent never prints or edits a file in the hub's `config/`. The first private site's entry, its users and the mirror's readers are the owner's edit.

## Approaches

**1. How a request is checked**
- **A. A Cognito user pool, checked by a Lambda@Edge function on viewer request (chosen by the owner, 2026-12-01).** The function handles the sign-in callback, verifies the session's token on every request, and rewrites URIs. It is the well-trodden pattern for CloudFront and Cognito, it needs no key material, and it gives one place to read the whole flow.
- B. Cognito, then CloudFront signed cookies. A callback Lambda trades the code for tokens and issues signed cookies, and CloudFront checks them itself with a trusted key group, with no code per request. The costs are a private key to keep in Secrets Manager and rotate, and an unsigned request returns 403, which the static-site module already maps to its 404 page. Not picked: more moving parts for one user's traffic.
- C. Identity Center as the identity provider, federated into Cognito by SAML. The owner's passkeys and the users in `aws.access` would be the site's sign-in too. Not picked now: it adds a customer-managed application in the management account, which only the owner's shell stack may touch, and it makes the site's sign-in depend on the AWS access portal. Later.
- D. A CloudFront Function checking an HMAC-signed cookie, with the key in a KeyValueStore. That still needs a callback endpoint to issue the cookie, and a second key to manage. Not picked.

**2. Who owns the distribution**
- **A. The hub builds it, and the repository only pushes files (my call).** The foundation builds, at the hub's release, the site's bucket, certificate, distribution, edge function, app client and DNS record. The repository gets one role, trusted on `main`, that uploads files under `prod/` and invalidates the cache. This is the mirror's approach A, and it is what makes goals 3 and 5 hold together.
- B. A site stack that the repository applies, with the sign-in attached. A private repository on the Free plan has no `prod` environment, so the apply role would trust an unprotected `main`. That role manages the distribution, so any push could detach the function. Not picked.

**3. How a mirror's documents reach the page**
- **A. A second origin on the mirror's bucket, scoped to the granted folders (chosen by the owner, 2026-12-01).** Nothing is copied. A document is current as soon as the mirror syncs. Both the distribution's routes and the mirror's bucket policy limit the site to its folders.
- B. Copy the granted folders into the site's bucket at build time. The site's CI would need to read the mirror, a second copy of sensitive files would exist, and documents would be stale until the next deploy. Not picked.

## Decided

### Names

- **The type is `private-site`** in the hub's registry, the CLI, the policy catalog and the workflows. **(my call)**
- **The bucket is `<name_root>-<project>`,** as a site's is, with `prod/` its only prefix.
- **The project's role is `<name_root>-<project>-ci-sync`,** from the mirror's `ci-sync-role`. It is the only role a private site's repository can assume. *(Amended 2026-12-01, while planning. The draft named a new `ci-deploy` role. The mirror's sync role already trusts one branch and accepts one class of policy, so a private site reuses it, and `platform-role`'s existing `sync`.)*
- **The edge function is `<name_root>-<project>-sign-in`,** with an execution role of `<name_root>-<project>-sign-in`.
- **The platform's user pool is `<name_root>-sign-in`.** There is one for the platform, shared by every private site. **(my call)**
- **The sign-in domain is `sign-in.<zone>`,** a Cognito custom domain in the platform's zone. **(my call)** Passkeys bind to it, so it is the one name here that is costly to change ([Questions](#questions-for-the-owner)). *(Amended 2026-12-02: they will bind to it once passkeys are on, #9, so it is still the name to settle first.)*
- **Each private site's Cognito group is its project key.**

### The hub's entries

A private site's entry:

```yaml
projects:
  example-owner:
    owner_id: "<owner-id>"
    projects:
      internal:
        description: The team's internal site
        type: private-site
        repository: internal
        repository_id: "<repository-id>"
        domain: internal.example.com
        sign_in:
          users: [example-user]      # keys of aws.access.users
```

- `private-site` is a sixth project type.
- A private site needs `domain` and `sign_in`, and only a private site may have `sign_in`. It has no `instance_types`, `task_profiles`, `datasets`, `max_run_cost_usd`, `databricks` or `mirror`. Each is a configuration error otherwise.
- `domain` is in the platform's zone, as a site's must be, and differs from every other project's domain and from `sign-in.<zone>`.
- **`sign_in.users` names keys of `aws.access.users`** (the identity spec's list). **(my call)** A user's email and name are already there, so a private site adds no personal detail to the hub, and "who may sign in" sits in the same list as "who may get into AWS". A private site with a user who isn't in `aws.access.users`, or with no users, is an error. A platform with a private site needs an `aws.access` section.
- A user listed on two private sites signs in once and can open both.

The mirror's entry gains `readers`:

```yaml
      paperwork:
        description: Business documents, mirrored to S3
        type: mirror
        repository: paperwork
        repository_id: "<repository-id>"
        mirror:
          readers:
            internal: [documents/formation/, documents/compliance/]
```

- `readers` maps a private-site project on this platform to one or more folders of the mirror.
- Each folder is a key prefix in the bucket: relative, ending in `/`, with no `..` segment, not the bucket's root, and no two of one reader's overlapping.
- *(Amended 2026-12-02, from the overnight build.)* Each segment of a folder is made of `[A-Za-z0-9._-]` only, and none is `.` or `..`. A folder becomes a CloudFront path pattern, where `*` and `?` are wildcards, and an IAM resource in the mirror's bucket policy, and this is the one set every layer accepts. The registry, the `distribution` module and the sign-in function enforce it. `private-bucket`'s `cloudfront_readers` accepts a wider set today and will enforce it too (follow-up Jaws-Platform/terraform-aws-jaws-foundation#32).
- *(Amended 2026-12-02.)* A private site serves at most 24 mirror folders in total, across all its mirrors: CloudFront's default quota of 25 cache behaviors, less the site's own.
- A folder doesn't have to exist yet. It can be granted before its first document arrives.
- A reader that isn't a `private-site` project is an error. Role readers are the mirror spec's later form, and would take another key.
- Removing a folder from `readers` revokes it at the hub's release. The site's routes and the bucket policy both lose it.

### What a request goes through

Every cache behavior of a private site's distribution runs the edge function on viewer request. In order:

1. **`/_auth/callback`:** Cognito sends the browser here after a sign-in. The function checks `state` against the state cookie it set, trades the code at Cognito's token endpoint with the PKCE verifier, verifies the ID token (below), and sets the session cookies. It then redirects to the path the user first asked for, which it carried in `state`. Only a path on this domain is honored.
2. **`/_auth/sign-out`:** clears the session cookies and redirects to Cognito's logout endpoint, which ends the Cognito session too.
3. **Any other path with a valid ID token** passes, after the URI rewrites below.
4. **An expired ID token with a refresh token** is refreshed at Cognito's token endpoint. The function answers with a `302` to the same path and query, setting the new cookie, and the browser's next request passes at step 3. A failed refresh falls through to step 5. *(Amended 2026-12-01, while planning. The draft let the request pass with the new cookie, but a viewer-request function that passes a request can't add a header to the response.)*
5. **Anything else** gets a `302` to Cognito's managed login, with a fresh `state`, a PKCE challenge and the state cookie. A request that isn't a `GET` or `HEAD` gets a `401` instead.

**A valid ID token** is a JWT whose signature verifies against the pool's JWKS (fetched at cold start and cached for the life of the instance), whose `iss` is the pool, whose `aud` is the site's app client, whose `token_use` is `id`, which hasn't expired, and whose `cognito:groups` holds the site's group. The group check is what keeps a user of one private site out of another.

**The session cookies** are `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`, on the site's own domain. They hold the ID token and the refresh token. **(my call)**

**Session lengths:** the ID token lasts 1 hour and the refresh token 12 hours. **(my call)** So a session ends at most 12 hours after its sign-in, and a user removed from the pool loses access within an hour of the hub's release. An administrator can end a session at once with Cognito's global sign-out, which `docs/private-sites.md` documents.

**URI rewrites,** after the check:
- On the site's own behavior: `/dir/` becomes `/dir/index.html`, and `/dir` without an extension becomes `/dir/index.html`, as the static-site module's CloudFront Function does today. *(Amended 2026-12-02: `/` becomes `/index.html` too. The distribution has no `default_root_object`. The function rewrites a listing to the mirror bucket's root, `/`, and a root object applied after that rewrite would turn every listing into a `GetObject` of `index.html`.)*
- On a mirror's behavior: the prefix `/files/<mirror>/` is removed, so the origin sees the mirror's own key.
- On a mirror's behavior, for a path ending in `/`: a listing ([below](#listing-a-folder)). *(Amended 2026-12-02: a recursive one. The query is `list-type=2&prefix=<folder>`, plus the viewer's `continuation-token` if it sent one, with no `delimiter`.)*

**Every response** gets a response headers policy: the managed security headers, plus `Cache-Control: private, no-store` and `X-Robots-Tag: noindex`, both overriding the origin's. **(my call)** CloudFront may still cache the site's own pages at the edge, because the check runs before the cache. Mirror behaviors don't cache at all ([below](#serving-a-mirror)).

### Serving a mirror

For each mirror that names the site in `readers`, the distribution gains:
- **An origin** for the mirror's bucket, with its own origin access control, and no origin path. *(Amended 2026-12-02: the origin access control is named `<bucket>/files/<key>`, where `<bucket>` is the site's bucket, `<name_root>-<project>`, and `<key>` the mirror's project key. Names are unique in the account and at most 64 characters, and no bucket name or key holds a `/`, so no two collide. The site's own is `<bucket>/prod`.)*
- **A cache behavior for each granted folder,** on the path `/files/<mirror>/<folder>*`, for example `/files/paperwork/documents/formation/*`. A request under the mirror but outside every granted folder matches no mirror behavior. It falls to the site's default behavior and gets the site's 404. **(my call: the `/files/<mirror>/` prefix keeps two mirrors with the same folder names apart, and keeps a mirror's paths out of the site's own)** *(Amended 2026-12-02: there is no custom error page, so "the site's 404" is S3's own error. CloudFront fetches a custom error page without running viewer-request functions, so the page would be served to anyone. A site that wants a friendly 404 renders it client-side.)*
- **Caching is off** on those behaviors (the managed `CachingDisabled` policy). A replaced document is never served stale, and a document is read rarely enough that the cache saves nothing. *(Amended 2026-12-02: errors included. A mirror behavior caches no error response, and the distribution has no custom error response that would set an error caching time, so a document uploaded a moment after a miss is served at once.)*

The mirror's bucket policy gains, for each reader:
- `s3:GetObject` on `arn:aws:s3:::<mirror bucket>/<folder>*` for each granted folder, to the principal `cloudfront.amazonaws.com`, on the condition that `AWS:SourceArn` is that site's distribution.
- `s3:ListBucket` on the bucket for the same principal and distribution, on the condition that `s3:prefix` is under one of the granted folders.

The mirror bucket uses SSE-S3, which CloudFront's origin access control reads with no key policy. A mirror's encryption must not change to SSE-KMS without also changing this design.

The site's build must not place files under `files/`. `jaws private-site deploy` refuses an artifact that has any, naming them. **(my call)**

### Listing a folder

A site needs to know which documents a folder holds, and a reader may not see the catalog of the whole mirror.

- A `GET` to a granted folder's path ending in `/`, for example `/files/paperwork/documents/formation/`, is a listing.
- The edge function rewrites it to the bucket's root, with the query `list-type=2&prefix=<folder>&delimiter=/`, carrying any `continuation-token` the viewer sent and dropping every other query parameter.
- The origin access control signs that as `ListObjectsV2`, and the bucket policy's prefix condition allows it.
- The site's pages fetch the listing and render it. Its response is S3's XML: key names, sizes, ETags and dates.
- *(Amended 2026-12-02, from the overnight build: listings are recursive. The query is `list-type=2&prefix=<folder>`, plus the viewer's `continuation-token` if it sent one, and no `delimiter`. A listing returns every key under the granted folder, its sub-folders' included, in pages of up to 1,000 keys, and a site groups the keys by path itself. The draft's `delimiter=/` showed a sub-folder only as a common prefix, which the site could see but never list, since the function lists only a granted folder itself. The distribution's listing origin request policy still forwards `delimiter`, which is harmless: the function never sends one.)*

This keeps listing behind the same check and the same folder boundary, with no extra function or role. It is unproven ([below](#not-yet-proven)). If S3 or CloudFront won't sign or allow it, the fallback is a second Lambda@Edge function on origin request for listing paths, with its own role holding the same prefix-scoped `s3:ListBucket`. Its 1 MB response limit is ample for a folder.

### What the foundation builds

**Once for the platform,** when any private site exists, in a new `foundation/sign-in.tf`:
- **The user pool `<name_root>-sign-in`,** on Cognito's Essentials tier:
  - Admin-only creation, so no self sign-up.
  - MFA required: TOTP, or a passkey where Cognito counts it as MFA. *(Amended 2026-12-02: TOTP only, for now. See goal 7.)*
  - Passkeys allowed, with the relying party ID set from the sign-in domain. *(Amended 2026-12-02: not yet. The password is the only first factor, and the pool has no WebAuthn configuration until follow-up #9.)*
  - Email as the recovery channel, through Cognito's default sender.
  - Deletion protection on, and `prevent_destroy`.
- **The custom domain `sign-in.<zone>`** for Cognito's managed login, with its ACM certificate in `us-east-1` and its alias record in the platform's zone. *(Amended 2026-12-02: the zone's apex must already have an A record. See Constraints.)*
- **A user for each user named by any private site's `sign_in`.** Its user name is the `aws.access.users` key and its email is that entry's. Cognito sends the invitation with a temporary password. A user whom no site names any longer is deleted at the next release, and the plan names them.
- **A group for each private site,** with the site's `sign_in.users` as members.

**For each private site,** in a new `foundation/private-sites.tf`:
- **The bucket,** through the family's `site-bucket`:
  - Only the sync role writes `prod/`, and only the admins write anything else or change the bucket's configuration.
  - Only the site's distribution and the admins read objects. A public site's bucket leaves reads open because its content is public anyway. A private site's isn't.
- **The app client:**
  - Public: no secret, with PKCE required.
  - The authorization code grant only.
  - Callback `https://<domain>/_auth/callback`, and sign-out URL `https://<domain>/`.
  - The token lengths above.
- **The edge function `<name_root>-<project>-sign-in`:** Node.js, from the module's source, with a configuration file baked into its package. *(Amended 2026-12-02: the runtime is `nodejs24.x`, which Lambda@Edge supports and Lambda supports until 2028-04-30. After that date a change to the function's configuration, such as a granted folder or a domain, can't be deployed unless the module moves the function to a newer runtime.)* The file holds the pool's ID and region, the client's ID, the sign-in domain, the site's group and domain, and each mirror's granted folders, so that it rewrites only paths the distribution routes to a mirror. A new version is published whenever the package changes. Its execution role allows writing logs and nothing else.
- **The distribution,** through the family's `distribution`:
  - The bucket's `prod/` as its default origin.
  - The edge function on viewer request for every behavior. It also does the index rewrite that a public site's CloudFront Function does.
  - The mirror origins and behaviors above.
  - The private response headers policy.
  - *(Amended 2026-12-02.)* No custom error responses and no `default_root_object`. See "Serving a mirror" and the URI rewrites above.
- **The certificate and alias records** for `domain`, as a site has today.
- **The sync role `<name_root>-<project>-ci-sync`,** below.

The foundation already holds every input: the registry for the site, its users and the mirrors' readers, `aws.access` for the users' details, and its own zone.

### Who can do what

| Who | Site files | Mirror files | Distribution, function, pool, policies |
|---|---|---|---|
| A signed-in user in the site's group | read, through CloudFront | read the granted folders, through CloudFront | nothing |
| Anyone else, through the site's domain | nothing: a redirect to sign in | nothing | nothing |
| The project's `ci-sync`, from its `main` | add, replace and remove under `prod/`; never read | nothing | create invalidations on its own distribution only; list every distribution's metadata *(Amended 2026-12-02)* |
| The site's distribution | read `prod/` | read and list the granted folders | n/a |
| The edge function's role | nothing | nothing | write its own logs |
| The platform's plan role, from the hub's pull requests | can list | can list | read |
| The platform's apply role, at the hub's release | its policy allows it | its policy allows it | write |
| The account's administrators | everything | everything | everything |

- **The sync role** is trusted for the project repository's `ref:refs/heads/main` only, through GitHub's immutable subject, as a mirror's is. A new catalog policy, `private-site/deploy`, of the `sync` class, grants:
  - `s3:ListBucket` on the bucket, under `prod/`;
  - `s3:PutObject` and `s3:DeleteObject` on `prod/*`;
  - `cloudfront:CreateInvalidation` on the site's distribution, named by its exact ARN. *(Amended 2026-12-01: the draft matched it by the `Project` tag, but a resource the foundation builds carries the foundation's tags, as the mirror spec found.)*
  - *(Amended 2026-12-02, the controller's ruling while planning 05.)* `cloudfront:ListDistributions` on `*`, as the statement `FindSiteDistribution`, so the deploy can find its distribution's ID: no role the project can assume reads the foundation's outputs. The action takes no resource, so the role can read the metadata of every distribution in the account, such as aliases, origins and settings, but never an object. `CreateInvalidation` stays pinned to the one ARN.
  - and the hub image's pull grant.
- **What an unprotected `main` reaches.** Anyone who can push to the repository's `main` can replace the site's pages. They can't read a document they couldn't already, add a user, open a folder, or switch the sign-in off. On a site with one author, the owner accepts this as for the mirror ([Questions](#questions-for-the-owner)). *(Amended 2026-12-02: "can't read a document they couldn't already" is false. A site's pages run as same-origin script with the signed-in visitor's session. So whoever can push the site's `main` can publish a page that reads every folder granted to the site, and sends it anywhere, the next time a signed-in user opens it. The same holds for an HTML file in a granted mirror folder, which whoever can push the mirror's `main` controls. They still can't add a user, open a folder or switch the sign-in off. A CSP sandbox on mirror responses is Jaws-Platform/terraform-aws-jaws-private-site#14, for the owner to decide.)*
- **The platform's roles** need two new catalog policies, `private-site/read` for the plan role and `private-site/manage` for the apply role. It covers CloudFront distributions, origin access controls, response headers policies and functions; ACM certificates; Lambda functions and their replication; Cognito user pools, domains, clients, users and groups; and `iam:PassRole` for the edge function's role. Each is scoped to `<name_root>-*` names or the platform's tags wherever the service allows. Cognito pools, clients and distributions have IDs, not names, so the builder scopes by tag where IAM supports it and documents what it can't scope.

### The project's file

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

- A file with a `private_site` section, and no `domain`, `site`, `dev`, `preview`, `components` or `mirror`, is a private-site project. Its kind is `private-site`.
- The domain and the users are the hub's, not the file's, so the repository can't change them. The section is empty today and reserves room for settings the project may own later. **(my call)**
- The CLI checks the file against the hub's entry: the project must be a `private-site` project there, under the same repository. This is the check the mirror spec added for its own type.

### The command

| Command | Role it expects | What it does |
|---|---|---|
| `validate` | none | Validates the file, offline, as today |
| `private-site deploy <dir>` | `ci-sync` | Compares the built site with `prod/`, uploads what changed, removes what is gone, then invalidates the paths it changed and writes the run summary |

- It reuses the mirror's sync engine (`src/jaws/sync.py`): same bytes means the same ETag, uploads come first and deletes last, a partial run exits non-zero, and content types come from its table.
- It runs only at the head of `main`, with the mirror sync's stale-run check, so a re-run of an old run can't move the site backwards.
- It refuses an artifact with files under `files/`, and a symbolic link.
- It runs no Terraform.
- *(Amended 2026-12-02.)* It finds its distribution as the one whose aliases hold the site's `domain`, paging through `ListDistributions`. With none, or more than one, it stops before it uploads anything.

### The workflow

One reusable workflow in Jaws, `private-site-deploy.yml`, built like `mirror-sync.yml`:
- **Inputs:** the platform's identity (`platform-image`, `account-id`, `name-root`), `artifact`, `check-prefix` and `debug`.
- **Events:** a push to the default branch only. It refuses any other event before it assumes a role.
- **Concurrency:** one deploy at a time, in the group `private-site-deploy` on the job, never cancelling one in progress.
- **Steps:** check Jaws out at its own commit; check the caller out with the job's token; download the artifact; build the role with `platform-role`'s existing `sync`; resolve the image; run `private-site deploy`; upload `.jaws/`.
- **A role that can't be assumed fails the run.**

The hub adds a project-facing caller of the same name. A project's workflow builds the site and calls it:

```yaml
# .github/workflows/deploy.yml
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

### What the hub never does

- No hub run reads a private site's repository. `platform-ci.yml`'s project plans don't take `private-site` into their matrix, since the foundation plans everything a private site has.
- `platform-bot-apply.yml` and `platform-databricks-apply.yml` refuse a private site, as they refuse any project of another type.

A test holds each.

### Monitoring and cost

- **Logs.** The edge function logs one line per decision, with the outcome and the path, never a cookie, a token, a code or an email. Its log groups appear in the regions that served requests, named `/aws/lambda/us-east-1.<function>`. Their retention is left to the builder ([below](#left-to-the-builder)).
- **Alarms.** None at first. `docs/private-sites.md` says where to look when a sign-in fails.
- **Cost.** For a site with one or a few users, the costs are CloudFront requests, Lambda@Edge invocations and Cognito monthly active users, each expected to be near zero ([Not yet proven](#not-yet-proven)). Every resource carries the foundation's tags, and its module's name as `Component`, so its cost shows in the platform's views.

### Giving a private site up

By hand, and documented, as for a mirror. **(my call)**
- Removing the entry deletes the distribution, the role and the app client. The function can't be deleted until CloudFront drops its replicas, so the first release may fail on it, and a later one finishes. `docs/private-sites.md` says so.
- The bucket keeps `prevent_destroy`, which `site-bucket` hard-codes. The owner releases it from the foundation's state first. *(Amended 2026-12-02: the draft said "as a site's does". A public site's bucket doesn't hard-code it.)*
- Removing the last private site leaves the user pool in place, because it has deletion protection. Deleting it is the owner's choice.

### Docs

- A new `docs/private-sites.md` covers:
  - the type, the hub's entry and the project's file;
  - the sign-in, from the user's side: the invitation, the first sign-in, setting up MFA and a passkey *(Amended 2026-12-02: setting up TOTP; a passkey once #9 lands)*;
  - who can do what;
  - granting a mirror folder;
  - ending a session at once;
  - reading the edge function's logs;
  - giving a site up.
- `docs/mirrors.md` gains readers, and drops "nothing reads the copy".
- `README.md`, `docs/platform-workflows.md` and `docs/tagging.md` gain the type where they list the others. `docs/identity.md` notes that `aws.access.users` also feeds private sites' sign-in.

### The order of work

1. **`terraform-aws-jaws-private-site`, a new family:**
   - `site-bucket`: the private site's bucket.
   - `distribution`: the certificate, the distribution with its mirror origins and private headers, and the records.
   - `user-pool`: the pool, the domain and its certificate, users and groups.
   - `sign-in-function`: the function's source, package, role and version, and the app client.
   - The root module: one private site, composing `site-bucket`, `sign-in-function` and `distribution` against a pool.
   - Release 0.1.0, and publish to the Registry. *(Amended 2026-12-02: 0.1.0 shipped the empty scaffold, so the modules release as 0.2.0.)*
2. **`terraform-aws-jaws-foundation`:** `private-bucket` gains CloudFront readers, folder-scoped for `GetObject` and prefix-scoped for `ListBucket`. Release.
3. **`terraform-aws-jaws-ci`:** the policies `private-site/deploy` (class `sync`, accepted by `ci-sync-role`), `private-site/read` and `private-site/manage`. Release.
4. **`jaws`:**
   - The registry's type, `sign_in` and `mirror.readers`.
   - `foundation/sign-in.tf` and `foundation/private-sites.tf`, and readers in `foundation/mirrors.tf`.
   - The project file's kind, the `private-site deploy` command and the workflow.
   - The docs and the tests, the fixture included.
   - Release.
5. **The hub:** take that release through its upgrade pull request, add the caller, and update the counts its AGENTS.md and tests hold. The owner adds the private site's entry, its users and the mirror's readers. The hub's release then builds the pool, the site and its access.
6. **The owner, once:** accept the invitation, sign in, and register MFA and a passkey. *(Amended 2026-12-02: register TOTP. A passkey follows #9.)*
7. **The consumer:** the internal site's repository, its pages and its deploy workflow, designed in that project. It adds its workflow after step 5's release, once its role exists.

## Questions for the owner

Each has a default above. These are the ones that are hard to change later or that set the risk. **The owner took every default on 2026-12-01.**

1. **The type's name.** A new type `private-site` (default), or a `private: true` flag on `site`. A flag reads well in the hub, but a private site shares almost nothing with a site's stack, roles or workflows.
2. **The sign-in domain.** `sign-in.<zone>` (default). Passkeys registered there are lost if it changes. *(Amended 2026-12-02: once passkeys are on, #9. Until then nothing registered is lost.)*
3. **Session length.** At most 12 hours before a fresh sign-in (default), and removal taking effect within an hour.
4. **Deploying from an unprotected `main`.** Accept it, as for the mirror (default). The alternatives are a paid GitHub plan that protects `main` for private repositories, or a public repository for the site's code. With documents served from the mirror, the code may hold nothing sensitive, but the site's own pages might.
5. **The first grants.** Which mirror folders the internal site reads first. The category layout suggests public-record folders before any financial one.

## Left to the builder

- **The edge function's code layout and dependencies.** Hand-written JWT and PKCE handling, or a small library such as `aws-jwt-verify`, bundled.
- **How the package is built in Terraform** (`archive_file`, or a pre-built artifact in the module), and how the configuration file reaches it.
- **Log retention for the edge function's regional log groups,** which Lambda creates on first use.
- **The exact Cognito settings** for passkeys and MFA together, the invitation's wording, and whether the Cognito-hosted pages need any branding. *(Amended 2026-12-02: settled for now as goal 7 says.)*
- **How `private-site/manage` scopes Cognito and CloudFront actions,** and a note of what it can't scope.
- **The tests' layout,** and the exit codes, which follow the CLI's existing ones.
- **Commit scopes.** The existing ones should fit (`cli`, `foundation`, `workflows`, `repo`).

## Not yet proven

- **Listing through the origin access control.** That CloudFront signs `GET /?list-type=2&prefix=…` to the bucket's root for a behavior whose path isn't `/`, after the function rewrites the URI, and that S3 honors the `s3:prefix` condition for the CloudFront service principal. The first build proves it, or takes the fallback above.
- **Cognito's passkey relying party ID on a custom domain,** and whether a passkey sign-in satisfies required MFA. *(Amended 2026-12-02: answered from AWS's documentation while building `user-pool`. With managed login, the relying party ID defaults to the custom domain. A passkey satisfies required MFA only when `FactorConfiguration` is `MULTI_FACTOR_WITH_USER_VERIFICATION`. Neither was tried against a live pool, and passkeys wait for #9.)*
- **The AWS provider's coverage** of the user pool's Essentials tier, passkey settings and managed login. *(Amended 2026-12-02: 6.74 covers the Essentials tier, `web_authn_configuration` and managed login version 2. It has no `FactorConfiguration`, which is why goal 7 changed.)*
- **Cost.** Cognito's Essentials pricing and free tier, read from AWS's pages when building.
- **Lambda@Edge's latency** on a cold start, including the JWKS fetch.
- **The deploy role from a private Free repository's `main`.** The mirror's `ci-sync` proves the same trust first.
