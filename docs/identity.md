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

The stack itself is `identity/` in this repository, shipped in the image at `/opt/jaws/stacks/identity`. It keeps its state in an owner-only bucket in the management account, `<name_root>-owner-access-state-<management account ID>`, at `project=identity/env=prod/identity-prod.tfstate`.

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
| `users.<user name>.grants` | `{}` | Account name (from `aws.accounts`) to a list of `administrator` and `read_only`. A user with no grants exists but can reach nothing. |

Prefer a user name that isn't an email address. Jaws names users by user name in every message and never prints an email, but a user name that is an address shows up in the portal, in session ARNs and in logs.

A partial `roles` keeps the defaults for whatever it leaves out.

## The rules

Jaws refuses a configuration, before it touches AWS, that:

- grants an account that isn't in `aws.accounts`, a kind other than `administrator` or `read_only`, or a kind twice for one account;
- gives `administrator` in the management account to a user who isn't `owner: true`. Administrator there controls Organizations, Identity Center and billing, so it can grant anything or remove the owner's access;
- has no owner holding `administrator` in the management account;
- sets an `administrator.session_duration` longer than `read_only.session_duration`, so that the role that can change the environment expires first;
- gives an account an `admin_role_arn` whose role isn't of the administrator permission set (`AWSReservedSSO_<administrator name>_...`), which would drop the owner from the bucket exemptions.

**What owners are for.** The production state bucket, and the owner-only bucket in the management account, exempt the administrator role only for owners' sessions. Another user's administrator session is denied there, even for `s3:PutBucketPolicy`. The read-only role is denied on those buckets too.

**Sessions.** The Identity Center sign-in lasts up to 12 hours (the console setting). Each role's credentials last its `session_duration`. The AWS CLI, Terraform and boto3 renew credentials on their own until the sign-in runs out, then run `aws sso login` again. A `terraform apply` running when the sign-in expires can fail partway: sign in and run it again.

## Running it

The commands run where the other owner-shell commands run. `plan` and `apply` accept only an owner's administrator session of the management account, or its root user. `profiles` accepts any session in the management account that isn't CI, including the read-only profile. All of them refuse when `GITHUB_ACTIONS` or `CI` is set, and when the credentials are a CI role's. There is no override.

**From a checkout** of this repository, with the hub's configuration:

```sh
export JAWS_CONFIG=<hub>/config
export JAWS_STACKS_ROOT=$PWD        # the stack is identity/ in the repository root
export AWS_PROFILE=<management>-admin
aws sso login --profile "$AWS_PROFILE"
uv run jaws identity plan
uv run jaws identity apply
```

`JAWS_STACKS_ROOT` matters: without it Jaws looks for the stack in `./stacks/identity`.

**In the hub's image**, where the stack is at `/opt/jaws/stacks/identity`, pass the owner's credentials as environment variables:

```sh
aws configure export-credentials --profile <management>-admin --format env > jaws.env
docker run --rm --env-file jaws.env <hub image> jaws identity plan
docker run --rm -it --env-file jaws.env <hub image> jaws identity apply
rm jaws.env
```

`apply` needs `-it`: it refuses without a terminal, because it asks you to type `yes`. The credentials last at most the administrator role's session, so run the commands soon after exporting. Mount the hub's configuration at `/etc/jaws/config` if the image doesn't hold it.

A plan lists every user, assignment and permission set it imports, creates, updates, deletes or replaces. The prompt of `apply` names every user it deletes and everything it replaces. It applies exactly the plan you saw.

## Onboarding a person

1. The owner adds the person under `aws.access.users` in the hub's `config/aws.yaml`, with their grants (a read-only grant in one account is the usual start), in a hub pull request.
2. The owner merges it, then runs `jaws identity plan` and reads it: it should create the user and one assignment per grant, and nothing else.
3. The owner runs `jaws identity apply` and types `yes`. Identity Center emails the person a one-time password.
4. The person opens the access portal URL the apply prints, signs in with the one-time password, sets a password, and registers two MFA devices (a passkey and an authenticator app), so that losing one isn't a lockout.
5. The owner runs `jaws identity profiles <user name>` and sends the output (it holds no secret). A person can run `jaws identity profiles` themselves only with a session in the management account. They add the blocks to `~/.aws/config`. Then `aws sso login --sso-session <name root>` signs them in to every account at once.

Add only the blocks you need to an existing `~/.aws/config`: appending the whole output repeats the ones already there.

## Offboarding

Remove the user from `aws.access.users` in a hub pull request, merge it, and run `jaws identity plan`. It names the user under "Deletes the Identity Center user". `jaws identity apply` names them again in its prompt; type `yes`. That deletes their Identity Center user, their passkeys and all their assignments. To end only some of their access, remove the grants and leave the user.

## Daily use

Each grant becomes a profile named `<account>-readonly` or `<account>-admin`, all sharing one SSO session named after the name root, so one sign-in covers them.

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

The first plan of an existing platform should import the user, the administrator permission set, its policy attachment and its assignments, and the state bucket's resources; create the read-only set, its policies and its assignments; update in place only the bucket policy, descriptions and tags; and delete or replace nothing. The bucket policy shows as `(known after apply)` because the role lookup waits for the new assignments. Stop and ask if a plan replaces or deletes anything you didn't mean to.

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
3. Run `jaws identity plan` and read it against the first-plan description above. Then run `jaws identity apply`. Run `jaws identity profiles` and replace the old blocks in `~/.aws/config`.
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
