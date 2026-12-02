"""The accounts' contacts from configuration: the alternate contacts (`aws.contacts`
and each account's `contacts`) and the primary contact (`aws.primary_contact` and each
account's `primary_contact`), the variables of the `accounts/` stack and its plan's
summary.

Opt-in: with neither configured, `render_tfvars` refuses before any AWS call, and the
stack has no resources. Each configured alternate contact is one
`aws_account_alternate_contact`, and each account's primary contact one
`aws_account_primary_contact`, written from the organization's management account. A
contact removed from the configuration is no longer managed and keeps its value in AWS:
the plan leaves its resource out (`-target` on the configured ones), and `jaws accounts
apply` then drops it from the state without deleting it. Log messages never carry a
contact's values; the plan's summary shows the primary contact's changed fields, old and
new, on the terminal only, since they decide the account's recovery.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from botocore.exceptions import ClientError

from . import identity
from .errors import ConfigError, RunError
from .platform import PlatformStack, PlatformTerraform

if TYPE_CHECKING:
    from logging import Logger

    from .settings import AlternateContact, PrimaryContact, Settings

STACK = "accounts"
STATE_KEY = "project=accounts/env=prod/accounts-prod.tfstate"
RESOURCE = "aws_account_alternate_contact.this"
PRIMARY_RESOURCE = "aws_account_primary_contact.this"
#: The last part of a primary contact's key, `<account name>/primary`: never a
#: contact type (CONTACT_TYPES), so the two kinds of key never meet.
PRIMARY = "primary"
_ADDRESS = re.compile(rf'^{re.escape(RESOURCE)}\["(?P<key>.+)"\]$')
_PRIMARY_ADDRESS = re.compile(rf'^{re.escape(PRIMARY_RESOURCE)}\["(?P<account>.+)"\]$')

#: The primary contact's fields: the stack's variable, GetContactInformation's key and
#: the configuration's key, in the order the summary shows them.
PRIMARY_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("full_name", "FullName", "full_name"),
    ("company_name", "CompanyName", "company_name"),
    ("website_url", "WebsiteUrl", "website_url"),
    ("address_line_1", "AddressLine1", "address.line1"),
    ("address_line_2", "AddressLine2", "address.line2"),
    ("address_line_3", "AddressLine3", "address.line3"),
    ("city", "City", "address.city"),
    ("district_or_county", "DistrictOrCounty", "address.district_or_county"),
    ("state_or_region", "StateOrRegion", "address.state_or_region"),
    ("postal_code", "PostalCode", "address.postal_code"),
    ("country_code", "CountryCode", "address.country_code"),
    ("phone", "PhoneNumber", "phone"),
)


def contacts(settings: Settings) -> dict[str, dict[str, AlternateContact]]:
    """The managed alternate contacts by account and type; with no primary contact
    either, none is a configuration error."""
    found = settings.aws.alternate_contacts()
    if not found and not settings.aws.primary_contacts():
        raise ConfigError(
            "no account contacts in the configuration: describe them under aws.contacts, "
            "aws.primary_contact, or an account's contacts or primary_contact in "
            "config/aws.yaml"
        )
    return found


def primary_contact_vars(contact: PrimaryContact) -> dict[str, str | None]:
    """A primary contact as the stack's variable holds it, optional fields None."""
    address = contact.address
    return {
        "full_name": contact.full_name,
        "company_name": contact.company_name,
        "website_url": contact.website_url,
        "address_line_1": address.line1,
        "address_line_2": address.line2,
        "address_line_3": address.line3,
        "city": address.city,
        "district_or_county": address.district_or_county,
        "state_or_region": address.state_or_region,
        "postal_code": address.postal_code,
        "country_code": address.country_code,
        "phone": contact.phone,
    }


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
    """A contact's key: `<account name>/<type>`, or `<account name>/primary`."""
    return f"{account}/{kind}"


def address(contact_key: str) -> str:
    account, _, kind = contact_key.rpartition("/")
    if kind == PRIMARY:
        return f'{PRIMARY_RESOURCE}["{account}"]'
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
    primary = {
        account: {"account_id": registry[account].account_id, **primary_contact_vars(contact)}
        for account, contact in settings.aws.primary_contacts().items()
    }
    return {
        "region": region(settings),
        "management_account_id": identity.management_account_id(settings),
        "contacts": rendered,
        "primary_contacts": primary,
    }


def configured(tfvars: Mapping[str, Any]) -> list[str]:
    """The keys of every configured contact: alternate, then primary."""
    return list(tfvars["contacts"]) + [key(a, PRIMARY) for a in tfvars["primary_contacts"]]


def released(state: Iterable[str], tfvars: Mapping[str, Any]) -> list[str]:
    """The keys of contacts in the state that the configuration no longer has: Jaws
    stops managing them and leaves their values in AWS."""
    wanted = set(configured(tfvars))
    found: list[str] = []
    for line in state:
        contact_key = _state_key(line)
        if contact_key is not None and contact_key not in wanted:
            found.append(contact_key)
    return found


def _state_key(address_: str) -> str | None:
    """The contact key of a resource address, or None for anything else."""
    match = _ADDRESS.match(address_)
    if match:
        return match["key"]
    primary = _PRIMARY_ADDRESS.match(address_)
    if primary:
        return key(primary["account"], PRIMARY)
    return None


def targets(tfvars: Mapping[str, Any], released_keys: list[str]) -> list[str]:
    """The plan's `-target`s: none while nothing is released, so the plan is whole;
    otherwise each configured contact, so the released ones are not planned for
    deletion."""
    if not released_keys:
        return []
    return [address(k) for k in configured(tfvars)]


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
    #: The primary contacts' changed fields by key: (configuration key, old, new).
    fields: dict[str, list[tuple[str, str | None, str | None]]] = field(default_factory=dict)

    @property
    def has_changes(self) -> bool:
        return bool(self.sets or self.updates or self.replaces or self.deletes or self.released)


def summarize(plan: Mapping[str, Any], released_keys: list[str]) -> Summary:
    summary = Summary(released=list(released_keys))
    for change in plan.get("resource_changes") or []:
        name = _state_key(change.get("address", ""))
        if name is None:
            continue
        actions = list(change.get("change", {}).get("actions", []))
        if "delete" in actions and "create" in actions:
            summary.replaces.append(name)
        elif actions == ["create"]:
            summary.sets.append(name)
        elif actions == ["update"]:
            summary.updates.append(name)
        elif actions == ["delete"]:
            summary.deletes.append(name)
    return summary


def written_primary(summary: Summary) -> list[str]:
    """The primary contacts the plan writes, by key: the ones whose fields to show."""
    return [
        k
        for k in summary.sets + summary.updates + summary.replaces
        if k.rpartition("/")[2] == PRIMARY
    ]


def read_primary(client: Any, account_id: str, management_account_id: str) -> dict[str, Any]:
    """An account's primary contact as AWS has it, in the stack's variable's keys. The
    management account's own is read without AccountId, as it is written."""
    kwargs = {} if account_id == management_account_id else {"AccountId": account_id}
    try:
        info = client.get_contact_information(**kwargs).get("ContactInformation") or {}
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
            info = {}
        else:
            raise RunError(
                f"could not read account {account_id}'s primary contact: "
                f"{exc.response.get('Error', {}).get('Code', 'error')}"
            ) from exc
    return {var: info.get(api) for var, api, _ in PRIMARY_FIELDS}


def primary_changes(
    wanted: Mapping[str, Any], current: Mapping[str, Any]
) -> list[tuple[str, str | None, str | None]]:
    """The fields the plan changes, as (configuration key, old, new). AWS writes the
    whole record, so a field the configuration leaves out is cleared."""
    return [
        (label, current.get(var) or None, wanted.get(var) or None)
        for var, _, label in PRIMARY_FIELDS
        if (current.get(var) or None) != (wanted.get(var) or None)
    ]


def _label(contact_key: str) -> str:
    account, _, kind = contact_key.rpartition("/")
    return f"{account}: {'primary contact' if kind == PRIMARY else kind}"


def _value(value: str | None) -> str:
    return "(none)" if value is None else repr(value)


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
            for k in keys:
                lines.append(f"  {_label(k)}")
                if k in summary.fields:
                    changes = summary.fields[k]
                    lines += [f"    {f}: {_value(old)} -> {_value(new)}" for f, old, new in changes]
                    if not changes:
                        lines.append("    no field changes: AWS already has these values")
    if not summary.has_changes:
        lines.append("No changes.")
    return "\n".join(lines)
