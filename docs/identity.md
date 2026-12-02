# Identity Center access

Jaws manages who can sign in to a platform's AWS accounts through IAM Identity Center, and as which role. The platform's hub configures it in `config/aws.yaml`, under `aws.access`. Two roles ship:

- **Administrator** (`AdministratorAccess`), for changes. Sessions last 1 hour by default.
- **ReadOnly** (`ReadOnlyAccess`), for looking at a dashboard, a log or a failed plan. Sessions last 8 hours by default. An inline policy denies reading secret values (`secretsmanager:GetSecretValue`, `kms:Decrypt`), so it can't read a Secrets Manager secret or decrypt an SSM SecureString.

A person signing in to the AWS access portal sees exactly the accounts and roles the hub granted them. There is no IAM user and no access key. Root is the backup.

`jaws identity` does the work, from the owner's shell only: no CI role or workflow reaches Identity Center or the management account.

| Command | Does |
| --- | --- |
| `jaws identity plan` | Shows what the configuration would change in Identity Center. Exit code 2 when anything would change. |
| `jaws identity apply` | Plans, shows the changes, and applies that plan once you type `yes`. Needs a terminal. |
| `jaws identity profiles [<user>]` | Prints the `~/.aws/config` blocks for a user's grants. Without a user, the one signed in. |

The stack itself is `identity/` in this repository, shipped in the image at `/opt/jaws/stacks/identity`. It keeps its state in an owner-only bucket in the management account, `<name_root>-owner-access-state-<management account ID>`, at `project=identity/env=prod/identity-prod.tfstate`. The same bucket holds the state of `accounts/`, the accounts' alternate contacts, under its own key ([docs/accounts.md](accounts.md)).

That bucket must already exist, with a bucket policy: the backend can't create its own bucket, and the stack imports the bucket and every part of its configuration, the policy included, so a bare bucket fails the plan's imports. Jaws doesn't create it yet (a later `jaws bootstrap` will), so until then `jaws identity` supports only a platform whose owner-only bucket already exists with its policy, such as one migrating off `owner/owner-access/` (below).

## One-time console setup

As root of the management account, in the region of `aws.access.region` (by default the state's region, `us-east-1` on most platforms):

1. Open **IAM Identity Center** and choose **Enable**. The console offers to create an organization with this account as its management account: accept. Identity Center lives in one region, and this is it.

   Never run `aws sso-admin create-instance`. It creates an *account* instance, which cannot grant access to AWS accounts and cannot be converted later. Jaws never creates an instance either: it refuses to run unless there is exactly one.

2. In Identity Center's **Settings**:
   - **Authentication, Multi-factor authentication:** prompt users for MFA **every time they sign in**. Allow **security keys and built-in authenticators** and **authenticator apps**. If a user has no registered MFA device, **require them to register one at sign in**. Sign in with a passkey day to day (it only works on the real AWS domain, so it can't be phished) and keep an authenticator app as the backup.
   - **Authentication, Session duration:** user interactive sessions, **12 hours**. Each role's `session_duration` is also capped by this.
   - **Authentication, Standard authentication:** turn on **Send email OTP** for users created from the API. Jaws creates users without a password, and this emails each one a one-time password at first sign-in. (Otherwise, generate a one-time password for the user in the console after the apply.)
   - Keep the default identity source (the Identity Center directory) and the default access portal URL.

3. Optional, in **Account, IAM user and role access to Billing information**: **Activate**. Without it the console's Billing and Cost Explorer pages are closed to the administrator role. The Cost Explorer API that `jaws cost report` uses does not depend on it.

The organization changes nothing that exists. SCPs never apply to the management account. AWS adds its service-linked roles and Identity Center's SAML provider (`AWSSSO_*_DO_NOT_DELETE`) to IAM. Jaws does not manage the organization: with one account there is nothing to configure, and deleting an organization deletes the account's Cost Explorer data. Treat it as permanent.

## The `aws.access` keys

`aws.access` sits under `aws`, beside the account registry it refers to. It is optional: without it `jaws identity` refuses to run, and the foundation's state bucket keeps its role-only exemption.

```yaml
aws:
  primary: production
  access:
    roles:
      administrator:
        session_duration: 1h
      read_only:
        session_duration: 8h
    users:
      <user name>:
        given_name: <given name>
        family_name: <family name>
        email: <email>
        owner: true
        grants:
          management: [administrator, read_only]
          production: [administrator, read_only]
          development: [read_only]
  accounts:
    ...
```

| Key | Default | Rule |
| --- | --- | --- |
| `region` | the state's region (`state.region`) | The Identity Center instance's region. |
| `roles.administrator.name` | `AdministratorAccess` | The permission set's name and the role in the portal. Whole name from `A-Z a-z 0-9 _ -`, at most 32 characters. Keep the default on an existing platform: renaming the set gives its role a new suffix and breaks every bucket policy that names it. |
| `roles.administrator.session_duration` | `1h` | Whole hours from `1h` to `12h`. Never longer than `read_only`'s. |
| `roles.read_only.name` | `ReadOnlyAccess` | As above, and different from the administrator's. |
| `roles.read_only.session_duration` | `8h` | Whole hours from `1h` to `12h`. |
| `users.<user name>` | required, at least one user | The Identity Center user name, which a person signs in with: 1 to 128 characters from `A-Z a-z 0-9 + = , . @ _ -`. Two names may not differ only in case. |
| `users.<user name>.given_name`, `family_name` | required | Not empty. |
| `users.<user name>.email` | required | An address. No two users may share one: they would share its one-time passwords. |
| `users.<user name>.display_name` | `<given name> <family name>` | |
| `users.<user name>.owner` | `false` | Owners may hold `administrator` in the management account, and their sessions are the only ones the hardened state bucket policies exempt. |
| `users.<user name>.grants` | `{}` | Account name to a list of `administrator` and `read_only`: a name from `aws.accounts`, or `<organization>/<type>` from `aws.organizations` (`Example-Org/production`). A user with no grants exists but can reach nothing. |

Prefer a user name that isn't an email address. Jaws names users by user name in every message and never prints an email, but a user name that is an address shows up in the portal, in session ARNs and in logs.

A partial `roles` keeps the defaults for whatever it leaves out.

## The rules

Jaws refuses a configuration, before it touches AWS, that:

- grants an account that isn't in the registry (`aws.accounts` or `aws.organizations`), a kind other than `administrator` or `read_only`, or a kind twice for one account;
- gives `administrator` in the management account to a user who isn't `owner: true`. Administrator there controls Organizations, Identity Center and billing, so it can grant anything or remove the owner's access;
- has no owner holding `administrator` in the management account;
- sets an `administrator.session_duration` longer than `read_only.session_duration`, so that the role that can change the environment expires first;
- gives an account an `admin_role_arn` whose role isn't of the administrator permission set (`AWSReservedSSO_<administrator name>_...`), which would drop the owner from the bucket exemptions.

**What owners are for.** The production state bucket, and the owner-only bucket in the management account, exempt the administrator role only for owners' sessions. Another user's administrator session is denied there, even for `s3:PutBucketPolicy`. The read-only role is denied on those buckets too.

**Sessions.** The Identity Center sign-in lasts up to 12 hours (the console setting). Each role's credentials last its `session_duration`. The AWS CLI, Terraform and boto3 renew credentials on their own until the sign-in runs out, then run `aws sso login` again. A `terraform apply` running when the sign-in expires can fail partway: sign in and run it again.

## Running it

The commands run where the other owner-shell commands run. `plan` and `apply` accept only an owner's administrator session of the management account, or its root user. `profiles` accepts any session in the management account that isn't CI, including the read-only profile. All of them refuse when `GITHUB_ACTIONS` or `CI` is set, and when the credentials are a CI role's. There is no override.

Both ways below use the owner's admin profile of the management account, `<management>-admin` once `jaws identity profiles` has set it up. Until then, as in the migration, use your current admin profile of that account.

**From a checkout** of this repository, at its root, with the hub's configuration:

```sh
export JAWS_CONFIG=<hub>/config
export AWS_PROFILE=<management>-admin
aws sso login --profile "$AWS_PROFILE"
JAWS_STACK_DIR=$PWD/identity uv run jaws identity plan
JAWS_STACK_DIR=$PWD/identity uv run jaws identity apply
```

`JAWS_STACK_DIR` points these two commands at the stack, `identity/` in the repository root: without it Jaws looks for `./stacks/identity`. Set it on each command rather than exporting it, which would point every other jaws command in that shell at the identity stack too. The `terraform` on your `PATH` must be the version in `src/jaws/product.yaml` (`terraform.version`): Jaws refuses any other.

**In the hub's image**, where the stack is at `/opt/jaws/stacks/identity`, pass the owner's credentials as environment variables, from a temporary file outside any checkout:

```sh
creds=$(mktemp)    # in your temporary directory, readable only by you
aws configure export-credentials --profile <management>-admin --format env-no-export > "$creds"
docker run --rm --env-file "$creds" <hub image> identity plan
docker run --rm -it --env-file "$creds" <hub image> identity apply
rm -f "$creds"
```

- The image's entrypoint is `jaws`, so name only the command: `identity plan`, not `jaws identity plan`.
- `--format env-no-export` writes the `KEY=VALUE` lines that `--env-file` reads. `--format env` adds `export` to each, which Docker rejects.
- Keep the credentials out of the current directory: a hub checkout doesn't ignore such a file, so it could be committed. Remove the file when you're done.
- `apply` needs `-it`: it refuses without a terminal, because it asks you to type `yes`.
- The credentials last at most the administrator role's session, so run the commands soon after exporting.

The hub's image already holds the hub's configuration. Jaws's generic image holds none, so mount it read-only at `/etc/jaws/config` (`<hub>` is the hub checkout's absolute path):

```sh
docker run --rm --env-file "$creds" -v <hub>/config:/etc/jaws/config:ro public.ecr.aws/<alias>/jaws:<version> identity plan
```

A plan lists every user, assignment and permission set it imports, creates, updates, deletes or replaces. The prompt of `apply` names every user it deletes and everything it replaces, and counts the other resources it deletes, such as `This deletes: nobody (and 2 other resources); replaces: nothing.` It applies exactly the plan you saw.

**The state bucket's policy** names the administrator role by its exact ARN. Once the administrator permission set exists, every plan reads that role from IAM, so a plan that only adds or removes people and grants leaves the policy and `terraform_data.admin_role`, the gate that holds the ARN, unchanged. A change to who is an owner updates the policy's person check, and the plan shows the whole new policy. On a new platform, where Identity Center provisions the role during the first apply, that plan shows the policy as `(known after apply)`. The apply never writes the policy without the role: it stops before the policy if IAM doesn't list the role yet (run `jaws identity apply` again in a minute), or if, after the grants, IAM lists another administrator role than the one the plan read (run it again).

## Onboarding a person

1. The owner adds the person under `aws.access.users` in the hub's `config/aws.yaml`, with their grants (a read-only grant in one account is the usual start), in a hub pull request.
2. The owner merges it, then runs `jaws identity plan` and reads it: it should create the user and one assignment per grant, and nothing else. Nothing on the state bucket changes.
3. The owner runs `jaws identity apply` and types `yes`. Identity Center emails the person a one-time password.
4. The person opens the access portal URL the apply prints, signs in with the one-time password, sets a password, and registers two MFA devices (a passkey and an authenticator app), so that losing one isn't a lockout.
5. The owner runs `jaws identity profiles <user name>` and sends the output (it holds no secret). A person can run `jaws identity profiles` themselves only with a session in the management account. They add the blocks to `~/.aws/config`. Then `aws sso login --sso-session <name root>` signs them in to every account at once.

Add only the blocks you need to an existing `~/.aws/config`: appending the whole output repeats the ones already there.

## Offboarding

`aws.access.users` also feeds the private sites' sign-in: a private site's `sign_in.users` names its keys, and the platform's user pool holds each person any site names, with that entry's email ([private-sites.md](private-sites.md)). Offboarding a person a private site names starts with its `sign_in.users` and the cut-off there ([private-sites.md](private-sites.md#cutting-a-user-off)): a private site naming a key that is no longer in `aws.access.users` is a configuration error.

Remove the user from `aws.access.users` in a hub pull request, merge it, and run `jaws identity plan`. It names the user under "Deletes the Identity Center user" and lists their assignments under "Deletes". Nothing on the state bucket changes, unless the user was an owner: then the policy's person check drops their name. `jaws identity apply` names the user again in its prompt and counts the assignments; type `yes`. That deletes their Identity Center user, their passkeys and all their assignments. To end only some of their access, remove the grants and leave the user.

## Daily use

Each grant becomes a profile named `<account>-readonly` or `<account>-admin`, all sharing one SSO session named after the name root, so one sign-in covers them. In a registry grouped by organization, `<account>` is `<organization>-<type>` in lowercase (`example-org-production-admin` for `Example-Org/production`); moving a registry from `aws.accounts` to `aws.organizations` renames the profiles, so run `jaws identity profiles` again and replace the old blocks.

```sh
aws sso login --sso-session <name root>     # browser opens; passkey
export AWS_PROFILE=<account>-readonly       # the default, for looking
aws logs tail <group>
export AWS_PROFILE=<account>-admin          # only for changes
terraform plan
aws sso logout                              # end the session early
```

Use `<account>-readonly` by default and switch to `<account>-admin` only for a change. Until you sign in, nothing on your machine has AWS access, coding agents included. After you sign in, anything running as you can use the session until it ends, which is why the read-only profile is the default.

A tool that wants environment variables gets temporary ones:

```sh
eval "$(aws configure export-credentials --profile <account>-readonly --format env)"
```

The console is at the access portal URL: pick the account, then the role.

## What Jaws refuses and what it reports

Jaws adopts what exists instead of recreating it, so a platform that set Identity Center up by hand (or with its old stack) moves onto it in place.

- **Adopted by name:** a configured user that already exists (found by user name), a permission set that already exists with a configured name, its managed-policy attachments, the assignments of an adopted user and permission set to a granted account, and the owner-only state bucket with its configuration. Adoption never fails a plan because something doesn't exist yet: a new grant is created.
- **Refused:** adopting a user whose email differs from the configuration's, and a user whose name differs from an existing one only in case. The existing account may be a different person's, and adopting it would hand its passkeys to the configured grants. The plan fails and names the user. Correct the configuration, or rename or remove the user in the console.
- **Reported, and left alone:** the plan's summary lists these under "Not managed by Jaws (left alone)", and `apply` shows them again. Jaws neither imports nor removes them.
  - On an adopted permission set: any managed policy Jaws doesn't define, a customer-managed policy, an inline policy or a permissions boundary.
  - Any assignment of a managed user or permission set that no grant names, whether made before adoption or in the console since.

  Users and permission sets Jaws doesn't manage at all, such as an application's, aren't reported. Review the warnings before you apply: they are the difference between what the configuration says and what a person can actually reach.

The first plan of an existing platform should:

- import the user, the administrator permission set, its policy attachment and its assignments, and the state bucket's resources;
- create the read-only set, its policies and its assignments, and `terraform_data.admin_role`, the gate that holds the administrator role's ARN for the bucket policy;
- update in place only the bucket policy, descriptions and tags;
- delete or replace nothing.

The bucket policy shows in full, before you type `yes`: the TLS deny; `DenyAllButTheAdmins`, which exempts only the administrator role, by its exact ARN (`arn:aws:iam::<management account ID>:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_<administrator name>_<suffix>`), and root; and the person check, which denies that role's sessions unless `aws:userid` is like `*:<user name>` of an owner. Check that the ARN's role is the one you're signed in with (`aws sts get-caller-identity` shows `assumed-role/AWSReservedSSO_<administrator name>_<suffix>/<your user name>`) and that every owner is listed. Stop and ask if a plan replaces or deletes anything you didn't mean to.

## The emergency path

Root is untouched by Organizations and by Identity Center (it signs in separately), so each account's root user works when Identity Center is down or misconfigured. The state bucket policies keep root of their account exempt, and root never gets access keys. Give it a second MFA device kept offline.

For emergency CLI or Terraform work as root, `aws login` needs no setup:

```sh
aws login --profile root-login          # browser sign-in as root; up to 12 hours
```

Terraform's S3 backend doesn't read `aws login` sessions, so bridge it through a process-credentials profile in `~/.aws/config`:

```ini
[profile root-break-glass]
credential_process = aws configure export-credentials --profile root-login --format process
region = us-east-1
```

Then `AWS_PROFILE=root-break-glass jaws identity plan`, and `aws logout --profile root-login` when done. Use root when Identity Center is down or misconfigured, when a stale `admin_role_arn` locks the administrator role out of a bucket, and for root-only tasks such as the Billing access switch. If the permission set is ever recreated, its role gets a new suffix: update `admin_role_arn` in the registry by pull request, and use root until that release lands.

## Migrating off `owner/owner-access/`

A platform that managed its access with a hand-written `owner/owner-access/` root moves to `jaws identity` in place: the user keeps its passkeys, and the administrator permission set keeps its role and its ARN. The profile names change to `<account>-admin` and `<account>-readonly`, such as `management-admin`, replacing the old ones.

1. Release the Jaws version with `aws.access` and `jaws identity`, and upgrade the hub to it. With no `aws.access` in the hub, every plan shows no changes.
2. Add `aws.access` to the hub's `config/aws.yaml`: the owner's user name (its current Identity Center user name), the same given and family names and email, `owner: true`, and `grants` of `[administrator, read_only]` in each account. Merge it. Its foundation plan changes only the production state bucket's policy, which gains the person check. Check by hand that the owner can still read the state with the admin profile.

   If that check fails, the person check has locked the owner's sessions out of the production state bucket. Revert the hub pull request: the foundation's CI apply role is exempt from the person check, so the revert's release restores the policy. Or fix the policy as root (the emergency path above).
3. With your current admin profile of the management account (`<management>-admin` doesn't exist until `jaws identity profiles` sets it up at the end of this step), run `jaws identity plan` and read it against the first-plan description above. Then run `jaws identity apply`. Run `jaws identity profiles` and replace the old blocks in `~/.aws/config`.
4. Retire the old root. From the hub's root, initialize it and take everything out of its state, so that nothing can destroy the real resources:

   ```sh
   terraform -chdir=owner/owner-access init -backend-config=backend/prod.hcl
   terraform -chdir=owner/owner-access state list
   terraform -chdir=owner/owner-access state rm <every address state list printed>
   terraform -chdir=owner/owner-access state list      # prints nothing
   ```

   Give `state rm` every address `state list` printed, in one command. **Never apply the old root again.** A destroy or an apply of it would otherwise delete the user, the permission set and the bucket that `jaws identity` now owns. The old state object stays in the versioned bucket as history.
5. In a hub pull request, delete `owner/owner-access/` and its runbook, and the workflow job and dependency entry that name it. Its plans show no changes.
6. Check by hand: the portal shows both roles under every granted account, with 1-hour and 8-hour sessions; a test user with only `read_only` in one account sees only that, can't write, and is denied the hardened state and records buckets and any secret value; removing that user and applying deletes them.
