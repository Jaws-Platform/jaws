"""The accounts' alternate contacts from configuration (`aws.contacts` and each
account's `contacts`): the variables of the `accounts/` stack, its runner and its
plan's summary.

The stack runs only from the owner's shell, with the management account's admin
credentials, as the identity stack does, and keeps its state under its own key in
the identity stack's owners-only bucket. A contact that leaves the configuration is
no longer managed: `jaws accounts apply` forgets it from the state and leaves its
value in AWS, never clearing it. Messages never carry an email.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from . import identity
from .platform import PlatformStack, PlatformTerraform
from .settings import CONTACT_TYPES, Settings

if TYPE_CHECKING:
    from logging import Logger

STACK = "accounts"
STATE_KEY = "project=accounts/env=prod/accounts-prod.tfstate"
RESOURCE = "aws_account_alternate_contact.this"


def backend(settings: Settings) -> str:
    """backend.hcl for the accounts stack: its own key in the identity stack's bucket."""
    return (
        f'bucket       = "{identity.state_bucket(settings)}"\n'
        f'key          = "{STATE_KEY}"\n'
        f'region       = "{identity.region(settings)}"\n'
        "use_lockfile = true\n"
        "encrypt      = true\n"
    )


def contact_key(account_id: str, kind: str) -> str:
    """A contact's key in the stack: `<account ID>/<type>`."""
    return f"{account_id}/{kind}"


def address(key: str) -> str:
    return f'{RESOURCE}["{key}"]'


def names(settings: Settings) -> dict[str, str]:
    """Each contact key the registry can have, to `<account name> <type>`, for messages."""
    return {
        contact_key(account.account_id, kind): f"{name} {kind}"
        for name, account in settings.aws.registry.items()
        for kind in CONTACT_TYPES
    }


def render_tfvars(settings: Settings) -> dict[str, Any]:
    """The accounts stack's variables (accounts/variables.tf)."""
    registry = settings.aws.registry
    contacts: dict[str, dict[str, str]] = {}
    for name, resolved in settings.aws.alternate_contacts().items():
        account_id = registry[name].account_id
        for kind, contact in resolved.items():
            contacts[contact_key(account_id, kind)] = {
                "account_id": account_id,
                "type": kind,
                "name": contact.name,
                "title": contact.title,
                "email": contact.email,
                "phone": contact.phone,
            }
    return {
        "region": identity.region(settings),
        "management_account_id": identity.management_account_id(settings),
        "contacts": contacts,
    }


class AccountsTerraform(PlatformTerraform):
    """Terraform for the `accounts/` stack, in the management account and its own state."""

    #: Its variables and plan name every contact's email: kept out of the debug log.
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
        env["AWS_REGION"] = env["AWS_DEFAULT_REGION"] = identity.region(self.settings)
        return env


# -- the plan's summary ---------------------------------------------------------------


@dataclass
class Summary:
    creates: list[str] = field(default_factory=list)
    updates: list[str] = field(default_factory=list)
    #: Contacts no longer in the configuration: forgotten from the state, left in AWS.
    forgets: list[str] = field(default_factory=list)
    replaces: list[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(self.creates or self.updates or self.forgets or self.replaces)


def summarize(plan: dict[str, Any]) -> Summary:
    """The plan's changes, by the contact keys. A delete is a contact that left the
    configuration, which the apply forgets instead of clearing."""
    summary = Summary()
    for change in plan.get("resource_changes") or []:
        actions = list(change.get("change", {}).get("actions", []))
        key = str(change.get("index", change.get("address", "")))
        if "delete" in actions and "create" in actions:
            summary.replaces.append(key)
        elif actions == ["create"]:
            summary.creates.append(key)
        elif actions == ["update"]:
            summary.updates.append(key)
        elif actions == ["delete"]:
            summary.forgets.append(key)
    return summary


def render_summary(summary: Summary, labels: Mapping[str, str]) -> str:
    lines: list[str] = []
    for title, keys in (
        ("Sets", summary.creates),
        ("Updates", summary.updates),
        ("Replaces", summary.replaces),
        ("Stops managing (the value stays in AWS)", summary.forgets),
    ):
        if keys:
            lines.append(f"{title} ({len(keys)}):")
            lines += [f"  {labels.get(key, key)} ({key})" for key in keys]
    if not summary.has_changes:
        lines.append("No changes.")
    return "\n".join(lines)
