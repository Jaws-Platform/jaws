"""The accounts' alternate contacts from configuration (`aws.contacts` and each
account's `contacts`): the variables of the `accounts/` stack and its plan's summary.

Opt-in: with no contacts configured, `contacts` refuses before any AWS call, and the
stack has no resources. Each configured contact is one `aws_account_alternate_contact`,
written from the organization's management account. A contact removed from the
configuration is no longer managed and keeps its value in AWS: the plan leaves its
resource out (`-target` on the configured ones), and `jaws accounts apply` then drops it
from the state without deleting it. Messages never carry a contact's values.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from . import identity
from .errors import ConfigError
from .platform import PlatformStack, PlatformTerraform

if TYPE_CHECKING:
    from logging import Logger

    from .settings import AlternateContact, Settings

STACK = "accounts"
STATE_KEY = "project=accounts/env=prod/accounts-prod.tfstate"
RESOURCE = "aws_account_alternate_contact.this"
_ADDRESS = re.compile(rf'^{re.escape(RESOURCE)}\["(?P<key>.+)"\]$')


def contacts(settings: Settings) -> dict[str, dict[str, AlternateContact]]:
    """The managed contacts by account and type; none is a configuration error."""
    found = settings.aws.alternate_contacts()
    if not found:
        raise ConfigError(
            "no alternate contacts in the configuration: describe them under aws.contacts "
            "or an account's contacts in config/aws.yaml"
        )
    return found


def region(settings: Settings) -> str:
    """The owner-only state bucket's region, the identity stack's: alternate contacts
    are global."""
    access = settings.aws.access
    if access is not None and access.region:
        return access.region
    return settings.state.region


def backend(settings: Settings) -> str:
    """backend.hcl for the accounts stack: the owner-only bucket in the management
    account (the identity stack's), under this stack's own key."""
    return (
        f'bucket       = "{identity.state_bucket(settings)}"\n'
        f'key          = "{STATE_KEY}"\n'
        f'region       = "{region(settings)}"\n'
        "use_lockfile = true\n"
        "encrypt      = true\n"
    )


def key(account: str, kind: str) -> str:
    """A contact's key in the stack: `<account name>/<type>`."""
    return f"{account}/{kind}"


def address(contact_key: str) -> str:
    return f'{RESOURCE}["{contact_key}"]'


def render_tfvars(settings: Settings) -> dict[str, Any]:
    """The accounts stack's variables (accounts/variables.tf)."""
    registry = settings.aws.registry
    rendered: dict[str, dict[str, str]] = {}
    for account, kinds in contacts(settings).items():
        for kind, contact in kinds.items():
            rendered[key(account, kind)] = {
                "account_id": registry[account].account_id,
                "type": kind.upper(),
                "name": contact.name,
                "title": contact.title,
                "email": contact.email,
                "phone": contact.phone,
            }
    return {
        "region": region(settings),
        "management_account_id": identity.management_account_id(settings),
        "contacts": rendered,
    }


def released(state: Iterable[str], tfvars: Mapping[str, Any]) -> list[str]:
    """The keys of contacts in the state that the configuration no longer has: Jaws
    stops managing them and leaves their values in AWS."""
    wanted = set(tfvars["contacts"])
    found: list[str] = []
    for line in state:
        match = _ADDRESS.match(line)
        if match and match["key"] not in wanted:
            found.append(match["key"])
    return found


def targets(tfvars: Mapping[str, Any], released_keys: list[str]) -> list[str]:
    """The plan's `-target`s: none while nothing is released, so the plan is whole;
    otherwise each configured contact, so the released ones are not planned for
    deletion."""
    if not released_keys:
        return []
    return [address(k) for k in tfvars["contacts"]]


# -- the runner -----------------------------------------------------------------------


class AccountsTerraform(PlatformTerraform):
    """Terraform for the `accounts/` stack, in the management account and its own key
    of the owner-only state bucket."""

    #: Its variables and plan hold every contact's name, email and phone.
    log_contents = False

    def __init__(self, settings: Settings, logger: Logger, tfvars: Mapping[str, Any]) -> None:
        super().__init__(
            PlatformStack(STACK, state_project="accounts", databricks=False),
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


@dataclass
class Summary:
    """The plan's changes by contact key (`<account>/<type>`), and the contacts the
    apply stops managing."""

    sets: list[str] = field(default_factory=list)
    updates: list[str] = field(default_factory=list)
    replaces: list[str] = field(default_factory=list)
    deletes: list[str] = field(default_factory=list)
    released: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.sets or self.updates or self.replaces or self.deletes or self.released)


def summarize(plan: Mapping[str, Any], released_keys: list[str]) -> Summary:
    summary = Summary(released=list(released_keys))
    for change in plan.get("resource_changes") or []:
        match = _ADDRESS.match(change.get("address", ""))
        if match is None:
            continue
        actions = list(change.get("change", {}).get("actions", []))
        name = match["key"]
        if "delete" in actions and "create" in actions:
            summary.replaces.append(name)
        elif actions == ["create"]:
            summary.sets.append(name)
        elif actions == ["update"]:
            summary.updates.append(name)
        elif actions == ["delete"]:
            summary.deletes.append(name)
    return summary


def _label(contact_key: str) -> str:
    account, _, kind = contact_key.rpartition("/")
    return f"{account}: {kind}"


def render_summary(summary: Summary) -> str:
    lines: list[str] = []
    for title, keys in (
        ("Sets, overwriting what AWS has", summary.sets),
        ("Updates", summary.updates),
        ("Replaces", summary.replaces),
        ("Deletes", summary.deletes),
        ("Stops managing, leaving the value in AWS", summary.released),
    ):
        if keys:
            lines.append(f"{title} ({len(keys)}):")
            lines += [f"  {_label(k)}" for k in keys]
    if not summary.has_changes:
        lines.append("No changes.")
    return "\n".join(lines)
