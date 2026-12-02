"""IAM Identity Center access from configuration (`aws.access`): what exists
already, drift, and the variables of the `identity/` stack.

`discover` reads Identity Center for only the users and permission sets the
configuration names, so the stack can adopt them instead of creating them. It
refuses a user whose email changed (the stack would overwrite it) and warns of
access the configuration does not describe, which the stack leaves alone.
`render_tfvars` turns the configuration and what was found into the stack's
`terraform.tfvars.json`. Messages never carry an email.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from botocore.exceptions import ClientError

from . import aws
from .errors import ConfigError, PreflightError
from .platform import PlatformStack, PlatformTerraform
from .settings import ROLE_KINDS, AccessSection, Settings

if TYPE_CHECKING:
    from logging import Logger

    from mypy_boto3_identitystore import IdentityStoreClient
    from mypy_boto3_sso_admin import SSOAdminClient
    from mypy_boto3_sts import STSClient

STACK = "identity"
STATE_KEY = "project=identity/env=prod/identity-prod.tfstate"
#: Denied to the read-only role on every resource: reading a secret's value.
READ_ONLY_DENY_ACTIONS = ("secretsmanager:GetSecretValue", "kms:Decrypt")

_MANAGED_POLICIES = {
    "administrator": "arn:aws:iam::aws:policy/AdministratorAccess",
    "read_only": "arn:aws:iam::aws:policy/ReadOnlyAccess",
}
_DESCRIPTIONS = {
    "administrator": "Administrator access, granted by Jaws from aws.access",
    "read_only": "Read-only access, granted by Jaws from aws.access",
}


def access(settings: Settings) -> AccessSection:
    found = settings.aws.access
    if found is None:
        raise ConfigError(
            "no aws.access in the configuration: describe the people and roles in config/aws.yaml"
        )
    return found


def region(settings: Settings) -> str:
    return access(settings).region or settings.state.region


def management_account_id(settings: Settings) -> str:
    management = settings.aws.management
    if management is None:
        raise ConfigError(
            "the registry (aws.organizations or aws.accounts) has no account of type management: "
            "Identity Center lives there"
        )
    return management[1].account_id


def state_bucket(settings: Settings) -> str:
    return f"{settings.context.name_root}-owner-access-state-{management_account_id(settings)}"


def backend(settings: Settings) -> str:
    """backend.hcl for the identity stack: its own bucket in the management account."""
    return (
        f'bucket       = "{state_bucket(settings)}"\n'
        f'key          = "{STATE_KEY}"\n'
        f'region       = "{region(settings)}"\n'
        "use_lockfile = true\n"
        "encrypt      = true\n"
    )


@dataclass(frozen=True)
class Instance:
    arn: str
    identity_store_id: str

    @property
    def portal_url(self) -> str:
        return f"https://{self.identity_store_id}.awsapps.com/start"


def instance(sso_admin: SSOAdminClient) -> Instance:
    try:
        found = [
            item
            for page in sso_admin.get_paginator("list_instances").paginate()
            for item in page["Instances"]
        ]
    except ClientError as exc:
        raise PreflightError(f"cannot list the IAM Identity Center instances: {exc}") from exc
    if len(found) != 1:
        raise PreflightError(
            f"expected exactly one IAM Identity Center instance in this region, found {len(found)}"
        )
    return Instance(arn=found[0]["InstanceArn"], identity_store_id=found[0]["IdentityStoreId"])


@dataclass(frozen=True)
class Grant:
    user: str
    permission_set: str
    account_id: str


def grants(settings: Settings) -> list[Grant]:
    """Every grant, in file order; within an account, administrator before read_only."""
    found: list[Grant] = []
    accounts = settings.aws.registry
    for name, user in access(settings).users.items():
        for account, kinds in user.grants.items():
            for kind in ROLE_KINDS:
                if kind in kinds:
                    found.append(Grant(name, kind, accounts[account].account_id))
    return found


@dataclass
class Discovery:
    users: dict[str, str] = field(default_factory=dict)
    permission_sets: dict[str, str] = field(default_factory=dict)
    managed_policies: list[tuple[str, str]] = field(default_factory=list)
    inline_policies: list[str] = field(default_factory=list)
    assignments: list[Grant] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _not_found(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException"


def _find_users(
    settings: Settings, inst: Instance, identitystore: IdentityStoreClient
) -> dict[str, str]:
    found: dict[str, str] = {}
    for name, user in access(settings).users.items():
        try:
            user_id = identitystore.get_user_id(
                IdentityStoreId=inst.identity_store_id,
                AlternateIdentifier={
                    "UniqueAttribute": {"AttributePath": "userName", "AttributeValue": name}  # type: ignore[typeddict-item]
                },
            )["UserId"]
        except ClientError as exc:
            if _not_found(exc):
                continue
            raise
        described = identitystore.describe_user(
            IdentityStoreId=inst.identity_store_id, UserId=user_id
        )
        actual = described.get("UserName", "")
        if actual != name:
            if actual.casefold() == name.casefold():
                raise ConfigError(
                    f"user {name} in the configuration differs only in case from {actual} in "
                    "Identity Center; use the existing spelling, or remove that user there"
                )
            raise ConfigError(
                f"user {name} matched Identity Center user {actual}, which is another name"
            )
        emails = {e.get("Value", "").casefold() for e in described.get("Emails", [])}
        if user.email.casefold() not in emails:
            raise ConfigError(
                f"user {name} exists in Identity Center with another email; adopting it would "
                "overwrite that email. Change the email in aws.access to the existing one, or "
                "change it in Identity Center first"
            )
        found[name] = user_id
    return found


def _find_permission_sets(
    settings: Settings, inst: Instance, sso_admin: SSOAdminClient, found: Discovery
) -> None:
    by_name = {
        settings_role.name: kind
        for kind in ROLE_KINDS
        for settings_role in (access(settings).roles.by_kind(kind),)
    }
    paginator = sso_admin.get_paginator("list_permission_sets")
    arns = [
        arn for page in paginator.paginate(InstanceArn=inst.arn) for arn in page["PermissionSets"]
    ]
    for arn in arns:
        described = sso_admin.describe_permission_set(InstanceArn=inst.arn, PermissionSetArn=arn)
        kind = by_name.get(described["PermissionSet"].get("Name", ""))
        if kind is None:
            continue
        found.permission_sets[kind] = arn
        _policies(inst, sso_admin, found, kind, arn)


def _policies(
    inst: Instance, sso_admin: SSOAdminClient, found: Discovery, kind: str, arn: str
) -> None:
    wanted = _MANAGED_POLICIES[kind]
    paginator = sso_admin.get_paginator("list_managed_policies_in_permission_set")
    for page in paginator.paginate(InstanceArn=inst.arn, PermissionSetArn=arn):
        for policy in page["AttachedManagedPolicies"]:
            if policy.get("Arn") == wanted:
                found.managed_policies.append((kind, wanted))
            else:
                found.warnings.append(
                    f"permission set {kind} has the managed policy {policy.get('Arn')}, "
                    "which the configuration does not describe; it is left alone"
                )
    references = sso_admin.get_paginator(
        "list_customer_managed_policy_references_in_permission_set"
    )
    for refs in references.paginate(InstanceArn=inst.arn, PermissionSetArn=arn):
        for ref in refs["CustomerManagedPolicyReferences"]:
            found.warnings.append(
                f"permission set {kind} has the customer managed policy {ref.get('Name')}, "
                "which the configuration does not describe; it is left alone"
            )
    inline = sso_admin.get_inline_policy_for_permission_set(
        InstanceArn=inst.arn, PermissionSetArn=arn
    )
    if inline.get("InlinePolicy"):
        if kind == "read_only":
            found.inline_policies.append(kind)
        else:
            found.warnings.append(
                f"permission set {kind} has an inline policy, which the configuration "
                "does not describe; it is left alone"
            )
    try:
        sso_admin.get_permissions_boundary_for_permission_set(
            InstanceArn=inst.arn, PermissionSetArn=arn
        )
    except ClientError as exc:
        if not _not_found(exc):
            raise
    else:
        found.warnings.append(
            f"permission set {kind} has a permissions boundary, which the configuration "
            "does not describe; it is left alone"
        )


def _find_assignments(
    settings: Settings, inst: Instance, sso_admin: SSOAdminClient, found: Discovery
) -> None:
    wanted = set(grants(settings))
    kinds = {arn: kind for kind, arn in found.permission_sets.items()}
    for name, user_id in found.users.items():
        paginator = sso_admin.get_paginator("list_account_assignments_for_principal")
        pages = paginator.paginate(InstanceArn=inst.arn, PrincipalId=user_id, PrincipalType="USER")
        for page in pages:
            for held in page["AccountAssignments"]:
                # Only the user's own direct assignment is importable; access
                # inherited through a group is reported by the per-set scan.
                if held.get("PrincipalType") != "USER" or held.get("PrincipalId") != user_id:
                    continue
                kind = kinds.get(held.get("PermissionSetArn", ""))
                grant = Grant(name, kind or "", held.get("AccountId", ""))
                if kind is not None and grant in wanted:
                    found.assignments.append(grant)
                else:
                    found.warnings.append(
                        f"user {name} holds {kind or 'another permission set'} in account "
                        f"{grant.account_id}, which the configuration does not grant; "
                        "it is left alone"
                    )
    known = set(found.users.values())
    for kind, arn in found.permission_sets.items():
        accounts = sso_admin.get_paginator("list_accounts_for_provisioned_permission_set")
        for account_page in accounts.paginate(InstanceArn=inst.arn, PermissionSetArn=arn):
            for account in account_page["AccountIds"]:
                lister = sso_admin.get_paginator("list_account_assignments")
                for page in lister.paginate(
                    InstanceArn=inst.arn, AccountId=account, PermissionSetArn=arn
                ):
                    for held in page["AccountAssignments"]:
                        principal = held.get("PrincipalType", "").lower()
                        if held.get("PrincipalId") in known and principal == "user":
                            continue
                        found.warnings.append(
                            f"a {principal} ({held.get('PrincipalId')}) holds {kind} in "
                            f"account {account}, which the configuration does not describe; "
                            "it is left alone"
                        )


def discover(
    settings: Settings,
    inst: Instance,
    sso_admin: SSOAdminClient,
    identitystore: IdentityStoreClient,
) -> Discovery:
    """What Identity Center already has of what the configuration names."""
    found = Discovery()
    found.users = _find_users(settings, inst, identitystore)
    _find_permission_sets(settings, inst, sso_admin, found)
    _find_assignments(settings, inst, sso_admin, found)
    return found


def _read_only_policy() -> str:
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {"Effect": "Deny", "Action": list(READ_ONLY_DENY_ACTIONS), "Resource": "*"}
            ],
        }
    )


def render_tfvars(settings: Settings, inst: Instance, found: Discovery) -> dict[str, Any]:
    """The identity stack's variables (identity/variables.tf)."""
    section = access(settings)
    permission_sets: dict[str, dict[str, Any]] = {}
    for kind in ROLE_KINDS:
        role = section.roles.by_kind(kind)
        permission_sets[kind] = {
            "name": role.name,
            "description": _DESCRIPTIONS[kind],
            "session_duration": role.iso_duration,
            "managed_policy_arns": [_MANAGED_POLICIES[kind]],
        }
    permission_sets["read_only"]["inline_policy"] = _read_only_policy()

    def row(grant: Grant) -> dict[str, str]:
        return {
            "user": grant.user,
            "permission_set": grant.permission_set,
            "account_id": grant.account_id,
        }

    users: dict[str, dict[str, Any]] = {}
    for name, user in section.users.items():
        users[name] = {
            "given_name": user.given_name,
            "family_name": user.family_name,
            "email": user.email,
        }
        if user.display_name is not None:
            users[name]["display_name"] = user.display_name
    return {
        "region": region(settings),
        "management_account_id": management_account_id(settings),
        "state_bucket": state_bucket(settings),
        "context": {
            "name_root": settings.context.name_root,
            "organization": settings.context.organization,
            "owner": settings.context.owner,
            "repository": settings.platform.repositories[0].repository,
            "managed_by": settings.context.managed_by,
            "tags": dict(settings.context.tags),
        },
        "users": users,
        "permission_sets": permission_sets,
        "assignments": [row(g) for g in grants(settings)],
        "owners": list(section.owners),
        "adopt": {
            "users": dict(found.users),
            "permission_sets": dict(found.permission_sets),
            "managed_policies": [
                {"permission_set": kind, "policy_arn": arn} for kind, arn in found.managed_policies
            ],
            "inline_policies": list(found.inline_policies),
            "assignments": [row(g) for g in found.assignments],
        },
    }


# -- the owner's shell ----------------------------------------------------------------

_ASSUMED_ROLE = re.compile(
    r"^arn:aws[a-z-]*:sts::\d{12}:assumed-role/(?P<role>[^/]+)/(?P<session>.+)$"
)


def check_owner_shell(
    sts: STSClient,
    settings: Settings,
    environ: Mapping[str, str],
    require_owner: bool = True,
    command: str = "jaws identity",
) -> str:
    """The caller's ARN, once it is the owner's shell: not CI, the management account,
    not a CI role and, unless `require_owner` is false, root or an owner's session of
    the administrator permission set. `command` names the command in its refusals."""
    if environ.get("GITHUB_ACTIONS") or environ.get("CI"):
        raise PreflightError(f"{command} runs only from the owner's shell, never in CI")
    management_name = profile_name((settings.aws.management or ("management",))[0])
    # The profile `jaws identity profiles` writes; before that, the owner's own.
    profile = (
        f"the management account's administrator profile ({management_name}-admin once "
        "`jaws identity profiles` has set it up)"
    )
    account, arn = aws.caller_identity(sts)
    expected = management_account_id(settings)
    if account != expected:
        raise PreflightError(
            f"the credentials ({arn}) belong to account {account}, but {command} runs in "
            f"the management account {expected}: use {profile}"
        )
    name_root = settings.context.name_root
    match = _ASSUMED_ROLE.match(arn)
    role = match["role"] if match else ""
    if re.fullmatch(rf"{re.escape(name_root)}-[^/]*-ci-[^/]*", role):
        raise PreflightError(
            f"{arn} is a CI role; {command} runs from the owner's shell: use {profile}"
        )
    if not require_owner:
        return arn
    if arn == f"arn:aws:iam::{account}:root":
        return arn
    admin = access(settings).roles.administrator.name
    if (
        match is None
        or not re.fullmatch(rf"AWSReservedSSO_{re.escape(admin)}_[0-9a-f]+", role)
        or match["session"] not in access(settings).owners
    ):
        raise PreflightError(
            f"{arn} is not an owner's administrator session: "
            f"use {profile}, as an owner signed in with {admin}"
        )
    return arn


def caller_user(arn: str) -> str:
    """The user of an Identity Center session ARN (its session name)."""
    match = _ASSUMED_ROLE.match(arn)
    if match is None or not match["role"].startswith("AWSReservedSSO_"):
        raise ConfigError(f"{arn} is not an Identity Center session: name the user")
    return match["session"]


_SUFFIXES = {"administrator": "admin", "read_only": "readonly"}


def profile_name(account: str) -> str:
    """An account's profile name: a flat registry's name as written, a grouped
    account's `<organization>/<type>` in lowercase kebab case (`acme-production`)."""
    return account.lower().replace("/", "-")


def profiles(settings: Settings, user: str, portal_url: str) -> str:
    """The ~/.aws/config blocks for one user's grants."""
    users = access(settings).users
    if user not in users:
        raise ConfigError(f"unknown user {user}: the configured users are {', '.join(users)}")
    mine = [grant for grant in grants(settings) if grant.user == user]
    if not mine:
        raise ConfigError(f"{user} has no grants in aws.access")
    root = settings.context.name_root
    sso_region = region(settings)
    names = {a.account_id: profile_name(name) for name, a in settings.aws.registry.items()}
    blocks = [
        f"[sso-session {root}]\nsso_start_url = {portal_url}\nsso_region = {sso_region}\n"
        "sso_registration_scopes = sso:account:access\n"
    ]
    roles = access(settings).roles
    for grant in mine:
        blocks.append(
            f"[profile {names[grant.account_id]}-{_SUFFIXES[grant.permission_set]}]\n"
            f"sso_session = {root}\nsso_account_id = {grant.account_id}\n"
            f"sso_role_name = {getattr(roles, grant.permission_set).name}\n"
            f"region = {sso_region}\n"
        )
    return "\n".join(blocks)


# -- the runner -----------------------------------------------------------------------


class IdentityTerraform(PlatformTerraform):
    """Terraform for the `identity/` stack, in the management account and its own state."""

    #: Its variables and plan name every user's email: kept out of the debug log.
    log_contents = False

    def __init__(self, settings: Settings, logger: Logger, tfvars: Mapping[str, Any]) -> None:
        super().__init__(
            PlatformStack(STACK, state_project="identity", databricks=False),
            settings,
            logger,
            tfvars=tfvars,
        )

    def backend(self) -> str:
        return backend(self.settings)

    def _environment(self) -> Mapping[str, str]:
        env = dict(super()._environment())
        env["AWS_REGION"] = env["AWS_DEFAULT_REGION"] = region(self.settings)
        return env


# -- the plan's summary ---------------------------------------------------------------

USER_TYPE = "aws_identitystore_user"


@dataclass
class Summary:
    imports: list[str] = field(default_factory=list)
    creates: list[str] = field(default_factory=list)
    updates: list[str] = field(default_factory=list)
    deletes: list[str] = field(default_factory=list)
    replaces: list[str] = field(default_factory=list)
    #: Users the apply removes from Identity Center, by deletion or replacement.
    deleted_users: list[str] = field(default_factory=list)
    #: Every other resource the apply deletes (not replaces): assignments, policies.
    deleted_others: list[str] = field(default_factory=list)

    @property
    def deletes_text(self) -> str:
        """What the apply deletes, for its prompt: the users by name, the rest counted."""
        text = ", ".join(self.deleted_users) or "nobody"
        others = len(self.deleted_others)
        if others:
            text += f" (and {others} other resource{'' if others == 1 else 's'})"
        return text

    @property
    def has_changes(self) -> bool:
        return bool(self.imports or self.creates or self.updates or self.deletes or self.replaces)


def summarize(plan: dict[str, Any]) -> Summary:
    summary = Summary()
    for change in plan.get("resource_changes") or []:
        address = change["address"]
        body = change.get("change", {})
        actions = list(body.get("actions", []))
        if body.get("importing"):
            summary.imports.append(address)
        if (
            "delete" in actions
            and body.get("importing") is None
            and change.get("type") == USER_TYPE
        ):
            summary.deleted_users.append(str(change.get("index", address)))
        if "delete" in actions and "create" in actions:
            summary.replaces.append(address)
        elif actions == ["create"]:
            summary.creates.append(address)
        elif actions == ["update"]:
            summary.updates.append(address)
        elif actions == ["delete"]:
            summary.deletes.append(address)
            if change.get("type") != USER_TYPE:
                summary.deleted_others.append(address)
    return summary


def render_summary(summary: Summary, warnings: list[str]) -> str:
    lines: list[str] = []
    if summary.deleted_users:
        lines.append("Deletes the Identity Center user:")
        lines += [f"  {name}" for name in summary.deleted_users]
    for title, addresses in (
        ("Imports", summary.imports),
        ("Creates", summary.creates),
        ("Updates", summary.updates),
        ("Deletes", summary.deletes),
        ("Replaces", summary.replaces),
    ):
        if addresses:
            lines.append(f"{title} ({len(addresses)}):")
            lines += [f"  {address}" for address in addresses]
    if not summary.has_changes:
        lines.append("No changes.")
    if warnings:
        lines.append("Not managed by Jaws (left alone):")
        lines += [f"  {warning}" for warning in warnings]
    return "\n".join(lines)
