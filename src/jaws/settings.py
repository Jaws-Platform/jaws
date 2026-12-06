"""The tool configuration: the `config/` directory, loaded once and passed to every command.

It describes how the tool runs (Terraform version, module family pins, state bucket,
organisation constants, ECR, sync headers), the accounts it knows, and every project
onboarded to it, as opposed to what one project is, which lives in each project
repository's jaws.yaml.

The directory's YAML files are read as one document: each file holds some of its
top-level sections, and a section may be in only one file. Which file holds a section
is organisation only (config/README.md lists them); one file holding every section is
read the same way.
"""

from __future__ import annotations

import ipaddress
import os
import re
import zoneinfo
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StrictBool,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from .components import check_prefixes
from .email.catalog import CAPABILITIES
from .errors import ConfigError

ENV_CONFIG_PATH = "JAWS_CONFIG"
IMAGE_CONFIG_PATH = Path("/etc/jaws/config")
LOCAL_CONFIG_PATH = Path("config")
NO_CONFIGURATION = (
    f"no tool configuration: {ENV_CONFIG_PATH} is not set, and neither {IMAGE_CONFIG_PATH} "
    f"nor ./{LOCAL_CONFIG_PATH} exists. The Jaws image holds none of its own: run your "
    f"platform's image, which adds it at {IMAGE_CONFIG_PATH}, or set {ENV_CONFIG_PATH}"
)

_DURATION = re.compile(r"^(\d+)([smh])$")
_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600}


def parse_duration(value: str) -> int:
    """Seconds for a Terraform-style duration such as `120s`, `15m` or `1h`."""
    match = _DURATION.match(value)
    if not match:
        raise ValueError(f"{value!r} is not a duration like 120s, 15m or 1h")
    return int(match.group(1)) * _DURATION_UNITS[match.group(2)]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ToolSection(_Section):
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    log_format: Literal["console", "json"] = "console"


class TerraformSection(_Section):
    lock_timeout: str = "120s"
    plan_timeout: str = "15m"

    @field_validator("lock_timeout", "plan_timeout")
    @classmethod
    def _duration(cls, value: str) -> str:
        parse_duration(value)
        return value

    @property
    def plan_timeout_seconds(self) -> int:
        return parse_duration(self.plan_timeout)


class StateSection(_Section):
    bucket: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
    region: str = Field(pattern=r"^[a-z]{2}-[a-z]+-\d$")
    key_template: str

    @field_validator("key_template")
    @classmethod
    def _placeholders(cls, value: str) -> str:
        for placeholder in ("{project}", "{environment}"):
            if placeholder not in value:
                raise ValueError(f"key_template must contain {placeholder}")
        if value.startswith("/") or "*" in value or "?" in value:
            raise ValueError("key_template must be a relative key without IAM wildcards")
        return value


#: What an account in the registry is for. A management account holds AWS
#: Organizations and IAM Identity Center; the others can hold workloads.
ACCOUNT_TYPES = ("management", "development", "staging", "production")
_ACCOUNT_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
#: A GitHub organization or user name, as GitHub spells it.
_GITHUB_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")


AccountType = Literal["management", "development", "staging", "production"]

#: The alternate contacts AWS keeps for every account, as `aws.contacts` and an
#: account's `contacts` name them.
CONTACT_TYPES: tuple[str, ...] = ("billing", "security", "operations")
#: The characters AWS accepts in an alternate contact's phone number.
_CONTACT_PHONE = re.compile(r"^[\s0-9()+-]+$")


class AlternateContact(_Section):
    """One alternate contact of an account. AWS requires all four fields, and
    these are its length limits (PutAlternateContact)."""

    name: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=50)
    email: str = Field(max_length=254)
    phone: str = Field(min_length=1, max_length=25)

    @field_validator("name", "title")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return _check_emails((value,))[0]

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str) -> str:
        if not _CONTACT_PHONE.fullmatch(value) or not any(c.isdigit() for c in value):
            raise ValueError(
                f"{value!r} is not a phone number: digits, spaces and the characters + - ( )"
            )
        return value


class AlternateContacts(_Section):
    """The alternate contacts Jaws manages (`aws.contacts`, or an account's
    `contacts`). Each type is optional: one left out is not managed, never cleared."""

    billing: AlternateContact | None = None
    security: AlternateContact | None = None
    operations: AlternateContact | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_null_type(cls, data: Any) -> Any:
        # `security: null` is kept free for an explicit deletion, should one ever be
        # needed (docs/identity.md); until then it is refused rather than read as unset.
        if isinstance(data, dict):
            for kind in CONTACT_TYPES:
                if kind in data and data[kind] is None:
                    raise ValueError(
                        f"{kind} is null: set all four fields, or leave {kind} out to "
                        "leave that contact unmanaged"
                    )
        return data

    def managed(self) -> dict[str, AlternateContact]:
        """The set contacts, by type, in CONTACT_TYPES order."""
        found: dict[str, AlternateContact] = {}
        for kind in CONTACT_TYPES:
            contact = getattr(self, kind)
            if contact is not None:
                found[kind] = contact
        return found


#: An ISO 3166-1 alpha-2 country code's shape, as AWS's ContactInformation takes it.
_COUNTRY_CODE = re.compile(r"^[A-Z]{2}$")
#: A website: an http or https URL with a host and no spaces.
_WEBSITE_URL = re.compile(r"^https?://[^\s/?#]+(?:[/?#]\S*)?$")


def _not_blank(value: str | None) -> str | None:
    if value is not None and not value.strip():
        raise ValueError("must not be blank")
    return value


class PrimaryContactAddress(_Section):
    """The primary contact's mailing address. AWS requires `line1`, `city`,
    `postal_code` and `country_code`, and these are its length limits
    (PutContactInformation)."""

    line1: str = Field(min_length=1, max_length=60)
    line2: str | None = Field(default=None, min_length=1, max_length=60)
    line3: str | None = Field(default=None, min_length=1, max_length=60)
    city: str = Field(min_length=1, max_length=50)
    district_or_county: str | None = Field(default=None, min_length=1, max_length=50)
    state_or_region: str | None = Field(default=None, min_length=1, max_length=50)
    postal_code: str = Field(min_length=1, max_length=20)
    country_code: str

    @field_validator(
        "line1", "line2", "line3", "city", "district_or_county", "state_or_region", "postal_code"
    )
    @classmethod
    def _filled(cls, value: str | None) -> str | None:
        return _not_blank(value)

    @field_validator("country_code")
    @classmethod
    def _country(cls, value: str) -> str:
        if not _COUNTRY_CODE.fullmatch(value):
            raise ValueError(
                f"{value!r} is not a country code: two capital letters (ISO 3166-1 alpha-2), "
                "such as US"
            )
        return value


class PrimaryContact(_Section):
    """An account's primary contact (`aws.primary_contact`, or an account's
    `primary_contact`). AWS writes it as one whole record and cannot clear it, so a
    configured contact is always complete: an override replaces the default whole."""

    full_name: str = Field(min_length=1, max_length=50)
    company_name: str | None = Field(default=None, min_length=1, max_length=50)
    website_url: str | None = Field(default=None, max_length=256)
    address: PrimaryContactAddress
    phone: str = Field(min_length=1, max_length=20)

    @field_validator("full_name", "company_name")
    @classmethod
    def _filled(cls, value: str | None) -> str | None:
        return _not_blank(value)

    @field_validator("website_url")
    @classmethod
    def _website(cls, value: str | None) -> str | None:
        if value is not None and not _WEBSITE_URL.fullmatch(value):
            raise ValueError(f"{value!r} is not a URL: http:// or https:// and a host")
        return value

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str) -> str:
        if not _CONTACT_PHONE.fullmatch(value) or not any(c.isdigit() for c in value):
            raise ValueError(
                f"{value!r} is not a phone number: digits, spaces and the characters + - ( )"
            )
        return value


class OrganizationAccount(_Section):
    """One account of a grouped registry (`aws.organizations.<organization>.<type>`):
    the key it sits under is its type."""

    account_id: str = Field(pattern=r"^\d{12}$")
    #: The owner's Identity Center admin role in the account: the break-glass
    #: principal of the hardened bucket policies, for the primary account.
    admin_role_arn: str | None = Field(
        default=None,
        pattern=r"^arn:aws:iam::\d{12}:role/aws-reserved/sso\.amazonaws\.com/AWSReservedSSO_[A-Za-z0-9_-]+$",
    )
    description: str | None = None
    #: This account's own alternate contacts, each over `aws.contacts` of its type.
    contacts: AlternateContacts | None = None
    #: This account's own primary contact, replacing `aws.primary_contact` whole.
    primary_contact: PrimaryContact | None = None

    @model_validator(mode="after")
    def _admin_role_is_in_the_account(self) -> Self:
        if self.admin_role_arn and not self.admin_role_arn.startswith(
            f"arn:aws:iam::{self.account_id}:role/"
        ):
            raise ValueError(
                f"admin_role_arn {self.admin_role_arn} is not a role in account {self.account_id}"
            )
        return self


class Account(OrganizationAccount):
    """One account in the registry: `aws.accounts.<name>`, or a grouped account
    (`aws.organizations.<organization>.<type>`) as `<organization>/<type>`."""

    type: AccountType


#: The kinds of access a user can be granted in an account; each is a permission set.
ROLE_KINDS: tuple[str, ...] = ("administrator", "read_only")
_ROLE_NAME = re.compile(r"[A-Za-z0-9_-]{1,32}")
_USER_NAME = re.compile(r"[A-Za-z0-9+=,.@_-]{1,128}")
_SSO_ROLE_PATH = "role/aws-reserved/sso.amazonaws.com/"


class AccessRole(_Section):
    """A permission set (`aws.access.roles.<kind>`): its name and session length."""

    name: str
    session_duration: str

    @field_validator("name")
    @classmethod
    def _name_characters(cls, value: str) -> str:
        if not _ROLE_NAME.fullmatch(value):
            raise ValueError(
                f"{value!r} is not a permission set name: 1 to 32 characters from A-Z a-z 0-9 _ -"
            )
        return value

    @field_validator("session_duration")
    @classmethod
    def _whole_hours(cls, value: str) -> str:
        if not re.fullmatch(r"\d+h", value) or not 1 <= parse_duration(value) // 3600 <= 12:
            raise ValueError(
                f"{value!r} is not a session duration: whole hours from 1h to 12h, like 8h"
            )
        return value

    @property
    def hours(self) -> int:
        return parse_duration(self.session_duration) // 3600

    @property
    def iso_duration(self) -> str:
        return f"PT{self.hours}H"


class AdministratorRole(AccessRole):
    name: str = "AdministratorAccess"
    session_duration: str = "1h"


class ReadOnlyRole(AccessRole):
    name: str = "ReadOnlyAccess"
    session_duration: str = "8h"


class AccessRoles(_Section):
    administrator: AdministratorRole = AdministratorRole()
    read_only: ReadOnlyRole = ReadOnlyRole()

    def by_kind(self, kind: str) -> AccessRole:
        if kind not in ROLE_KINDS:
            raise KeyError(kind)
        role: AccessRole = getattr(self, kind)
        return role


class AccessUser(_Section):
    """One person with Identity Center access (`aws.access.users.<name>`)."""

    given_name: str = Field(min_length=1)
    family_name: str = Field(min_length=1)
    email: str
    display_name: str | None = None
    #: Strict, as the stack reads it: `yes`, `1` or `"true"` is refused, not taken as true.
    owner: StrictBool = False
    #: Account name to the kinds of access held there.
    grants: dict[str, tuple[Literal["administrator", "read_only"], ...]] = {}

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        return _check_emails((value,))[0]

    @field_validator("grants")
    @classmethod
    def _each_kind_once(
        cls, value: dict[str, tuple[Literal["administrator", "read_only"], ...]]
    ) -> dict[str, tuple[Literal["administrator", "read_only"], ...]]:
        for account, kinds in value.items():
            for kind in ROLE_KINDS:
                if kinds.count(kind) > 1:
                    raise ValueError(f"lists {kind} twice for {account}")
        return value


class AccessSection(_Section):
    """The people and permission sets of IAM Identity Center (`aws.access`)."""

    region: str | None = Field(default=None, pattern=r"^[a-z]{2}-[a-z]+-\d$")
    roles: AccessRoles = AccessRoles()
    users: dict[str, AccessUser] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> AccessSection:
        admin, read_only = self.roles.administrator, self.roles.read_only
        if admin.name == read_only.name:
            raise ValueError(
                f"roles administrator and read_only are both named {admin.name}; "
                "each permission set needs its own name"
            )
        if admin.hours > read_only.hours:
            raise ValueError(
                f"roles administrator.session_duration {admin.session_duration} is longer "
                f"than read_only.session_duration {read_only.session_duration}"
            )
        folded: dict[str, str] = {}
        emails: dict[str, str] = {}
        for name, user in self.users.items():
            if not _USER_NAME.fullmatch(name):
                raise ValueError(
                    f"user name {name!r} must be 1 to 128 characters from A-Z a-z 0-9 + = , . @ _ -"
                )
            if name.lower() in folded:
                raise ValueError(f"users {folded[name.lower()]} and {name} differ only in case")
            folded[name.lower()] = name
            email = user.email.lower()
            if email in emails:
                raise ValueError(f"users {emails[email]} and {name} share an email")
            emails[email] = name
        return self

    @property
    def owners(self) -> tuple[str, ...]:
        return tuple(name for name, user in self.users.items() if user.owner)


class AwsSection(_Section):
    """The account registry (config/aws.yaml): every account jaws knows about,
    and `primary`, the one it builds in.

    The registry is written one of two ways. `accounts` is flat: each account under a
    name of its own, with its `type`. `organizations` groups the accounts by the GitHub
    organization that owns them, the owners of config/projects.yaml, and the key under
    an organization is the account's type: the account is named `<organization>/<type>`
    in `primary` and in the grants of `access`. `registry` reads both the same way."""

    primary: str
    accounts: dict[str, Account] = {}
    organizations: dict[
        str, Annotated[dict[AccountType, OrganizationAccount], Field(min_length=1)]
    ] = {}
    access: AccessSection | None = None
    #: The platform's default alternate contacts, for every account in the registry.
    contacts: AlternateContacts | None = None
    #: The platform's default primary contact, for every account in the registry.
    primary_contact: PrimaryContact | None = None

    @field_validator("accounts")
    @classmethod
    def _accounts_are_named(cls, value: dict[str, Account]) -> dict[str, Account]:
        for name in value:
            if not _ACCOUNT_NAME.match(name):
                raise ValueError(f"account name {name!r} must be lowercase kebab-case")
        return value

    @field_validator("organizations")
    @classmethod
    def _organizations_are_github_owners(
        cls, value: dict[str, dict[AccountType, OrganizationAccount]]
    ) -> dict[str, dict[AccountType, OrganizationAccount]]:
        for name in value:
            if not _GITHUB_OWNER.fullmatch(name):
                raise ValueError(
                    f"organization name {name!r} must be a GitHub organization, as GitHub "
                    "spells it: letters, digits and inner hyphens"
                )
        return value

    @model_validator(mode="after")
    def _registry_is_one_shape_of_distinct_accounts(self) -> AwsSection:
        if self.accounts and self.organizations:
            raise ValueError(
                "the registry is aws.accounts or aws.organizations, not both: "
                "list every account in one of them"
            )
        registry = self.registry
        if not registry:
            raise ValueError("aws has no accounts: list them in aws.organizations or aws.accounts")
        seen: dict[str, str] = {}
        for name, account in registry.items():
            if account.account_id in seen:
                raise ValueError(
                    f"accounts {seen[account.account_id]} and {name} are both "
                    f"{account.account_id}: every account in the registry is distinct"
                )
            seen[account.account_id] = name
        management = [n for n, a in registry.items() if a.type == "management"]
        if len(management) > 1:
            raise ValueError(
                f"accounts {', '.join(management)} are all of type management; "
                "an organization has one management account"
            )
        return self

    @model_validator(mode="after")
    def _primary_is_a_workload_account(self) -> AwsSection:
        if self.primary not in self.registry:
            raise ValueError(
                f"primary {self.primary!r} is not in the registry ({', '.join(self.registry)})"
            )
        if self.primary_account.type == "management":
            raise ValueError(
                f"primary {self.primary!r} is the management account; jaws builds in a "
                "development, staging or production account"
            )
        return self

    @model_validator(mode="after")
    def _access_fits_the_registry(self) -> AwsSection:
        access = self.access
        if access is None:
            return self
        management = self.management
        if management is None:
            raise ValueError(
                "aws.access needs an account of type management: Identity Center lives there"
            )
        for user_name, user in access.users.items():
            unknown = [a for a in user.grants if a not in self.registry]
            if unknown:
                raise ValueError(
                    f"user {user_name} grants an account not in the registry: {', '.join(unknown)}"
                )
            if "administrator" in user.grants.get(management[0], ()) and not user.owner:
                raise ValueError(
                    f"{user_name} holds administrator in the management account "
                    f"({management[0]}) but is not owner: true"
                )
        if not any(
            "administrator" in access.users[o].grants.get(management[0], ()) for o in access.owners
        ):
            raise ValueError(
                "no user with owner: true holds administrator in the management account "
                f"({management[0]})"
            )
        prefix = f"AWSReservedSSO_{access.roles.administrator.name}_"
        for name, account in self.registry.items():
            arn = account.admin_role_arn
            if arn and not arn.split(_SSO_ROLE_PATH, 1)[-1].startswith(prefix):
                raise ValueError(
                    f"admin_role_arn of {name} is not a role of the administrator "
                    f"permission set {access.roles.administrator.name}"
                )
        return self

    @property
    def registry(self) -> dict[str, Account]:
        """Every account by name, in file order: `aws.accounts` as written, or each
        account of `aws.organizations` as `<organization>/<type>`."""
        if self.accounts:
            return dict(self.accounts)
        return {
            f"{organization}/{account_type}": Account(
                type=account_type, **account.model_dump(exclude_unset=True)
            )
            for organization, accounts in self.organizations.items()
            for account_type, account in accounts.items()
        }

    @property
    def management(self) -> tuple[str, Account] | None:
        """The management account's name and entry, if the registry has one."""
        for name, account in self.registry.items():
            if account.type == "management":
                return name, account
        return None

    @property
    def primary_account(self) -> Account:
        """The account jaws builds in: its foundation and every project."""
        return self.registry[self.primary]

    @property
    def account_id(self) -> str:
        """The primary account's ID."""
        return self.primary_account.account_id

    @property
    def admin_role_arn(self) -> str | None:
        """The owner's admin role in the primary account."""
        return self.primary_account.admin_role_arn

    def of_type(self, account_type: str) -> dict[str, Account]:
        """The registry's accounts of one type, by name, in file order."""
        return {n: a for n, a in self.registry.items() if a.type == account_type}

    def alternate_contacts(self) -> dict[str, dict[str, AlternateContact]]:
        """The alternate contacts Jaws manages, by account name and contact type.

        An account's contact of a type is its own `contacts.<type>`, else
        `aws.contacts.<type>`, else unmanaged. An account with none managed is left
        out, and with no `contacts` anywhere this is empty: nothing is managed."""
        default = self.contacts.managed() if self.contacts else {}
        found: dict[str, dict[str, AlternateContact]] = {}
        for name, account in self.registry.items():
            own = account.contacts.managed() if account.contacts else {}
            resolved = {
                kind: own.get(kind) or default[kind]
                for kind in CONTACT_TYPES
                if kind in own or kind in default
            }
            if resolved:
                found[name] = resolved
        return found

    def primary_contacts(self) -> dict[str, PrimaryContact]:
        """The primary contacts Jaws manages, by account name.

        An account's primary contact is its own `primary_contact`, whole, else
        `aws.primary_contact`, else unmanaged. With neither anywhere this is empty:
        nothing is managed."""
        found: dict[str, PrimaryContact] = {}
        for name, account in self.registry.items():
            contact = account.primary_contact or self.primary_contact
            if contact is not None:
                found[name] = contact
        return found


#: The tag keys that a project file, jaws, the modules, Databricks or a task set
#: themselves, so `context.tags` may not use them. The sources, which this module
#: cannot import: `site.REQUIRED_TAGS` and `site.TOOL_TAGS`,
#: `project.DATABRICKS_RESERVED_TAGS`, and `tasks.task_tags`.
RESERVED_TAG_KEYS = (
    "Project",
    "Environment",
    "Repository",
    "Owner",
    "Organization",
    "ManagedBy",
    "Name",
    "Component",
    "Purpose",
    "Profile",
    "Lifecycle",
    "CostCenter",
    "Workspace",
    "Vendor",
    "Creator",
    "ClusterName",
    "ClusterId",
    "Workflow",
    "RunId",
    "TaskId",
    "MaxLifetimeHours",
    "PullRequest",
    "Campaign",
)

#: What RunInstances and Databricks accept in a tag (the set `tasks._TAG_VALUE_UNSAFE` keeps).
_TAG_KEY = re.compile(r"^[A-Za-z0-9 +\-=._:/@]{1,128}$")
_TAG_VALUE = re.compile(r"^(?=.*\S)[A-Za-z0-9 +\-=._:/@]{1,256}$")


class ContextSection(_Section):
    #: The root of every name the tool gives (`<name_root>-<project>-...`, the
    #: `<name_root>-infra-ci-*` roles). Names never come from tags; the platform's
    #: own stacks take their `Project` tag from it.
    name_root: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    #: The Organization tag of the tool's own stacks: the GitHub owner of this
    #: repository. A project's resources carry its own owner (`projects`).
    organization: str = Field(pattern=_GITHUB_OWNER.pattern)
    owner: str = Field(pattern=_GITHUB_OWNER.pattern)
    #: The ManagedBy tag the tool stamps on everything it builds.
    managed_by: str = Field(default="JAWS", pattern=r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$")
    #: The platform's own tags, stamped on every resource after a project file's.
    #: A project file may not state them, and no key may be one jaws sets itself.
    tags: dict[str, str] = {}

    @field_validator("tags")
    @classmethod
    def _tags_are_ones_every_service_accepts(cls, value: dict[str, str]) -> dict[str, str]:
        problems: list[str] = []
        reserved = {key.casefold() for key in RESERVED_TAG_KEYS}
        spellings: dict[str, list[str]] = {}
        for key in value:
            spellings.setdefault(key.casefold(), []).append(key)
        # IAM compares tag keys without case, and refuses a role with both spellings.
        for keys in spellings.values():
            if len(keys) > 1:
                names = ", ".join(f"context.tags.{key}" for key in keys)
                problems.append(f"{names}: tag keys are compared without case; keep one")
        for key, tag_value in value.items():
            if key.casefold() in reserved:
                problems.append(f"context.tags.{key}: jaws or a stack sets this tag itself")
            elif key.lower().startswith("aws:"):
                problems.append(f"context.tags.{key}: AWS reserves keys that start with aws:")
            elif not _TAG_KEY.fullmatch(key):
                problems.append(
                    f"context.tags.{key}: a key is 1 to 128 letters, digits, spaces "
                    "or + - = . _ : / @"
                )
            elif not _TAG_VALUE.fullmatch(tag_value):
                problems.append(
                    f"context.tags.{key}: a value is 1 to 256 letters, digits, spaces or "
                    "+ - = . _ : / @, and not blank"
                )
        if problems:
            raise ValueError("; ".join(problems))
        return value


class BrandSection(_Section):
    """How the platform presents itself where people read the tool's output."""

    #: The name in the header of every PR comment and the title of CLI annotations.
    #: The footer keeps "Built with Jaws".
    name: str = Field(default="Jaws", pattern=r"^\S(?:.{0,38}\S)?$")
    #: Shown before the name in the comment header: an emoji, short text, or an
    #: `https://` image URL. None shows the name alone. A brand that sets its `name`
    #: and not its `mark` gets None, never the shark.
    mark: str | None = "🦈"
    #: The first word of the project-facing workflows' job names (`<prefix> plan`,
    #: `<prefix> release`, `<prefix> preview deploy`, `<prefix> preview remove`).
    #: The site workflows take it as their `check-prefix` input, and `jaws platform check`
    #: holds each hub caller's `check-prefix` to it.
    check_prefix: str = Field(
        default="jaws", max_length=30, pattern=r"^[A-Za-z0-9]+(?:[ ._-][A-Za-z0-9]+)*$"
    )

    @model_validator(mode="before")
    @classmethod
    def _no_inherited_mark(cls, data: Any) -> Any:
        if isinstance(data, dict) and "name" in data and "mark" not in data:
            return {**data, "mark": None}
        return data

    @field_validator("mark")
    @classmethod
    def _mark_is_short_text_or_an_image(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if value.startswith("https://"):
            ok = len(value) <= 512 and re.fullmatch(r"https://[^\s\"'<>]+", value) is not None
        else:
            ok = (
                1 <= len(value) <= 8
                and not re.search(r"\s", value)
                and not value.startswith("http")
            )
        if not ok:
            raise ValueError(
                "an emoji or text of at most 8 characters, or an https:// image URL; null for none"
            )
        return value


class PlatformRepository(_Section):
    #: As GitHub's OIDC subject spells it: IAM compares the name case-sensitively.
    repository: str = Field(
        pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9._-]{1,100}$"
    )
    owner_id: str = Field(pattern=r"^[0-9]+$")
    repository_id: str = Field(pattern=r"^[0-9]+$")
    #: Keep trusting GitHub's name subject form `repo:<owner>/<name>:...` beside the
    #: immutable one, for a repository that still issues it (`jaws platform subjects`
    #: says which do). Remove it once the repository has opted in on GitHub.
    trust_name_subject: bool = False


class PlatformHub(_Section):
    repository: str = Field(
        pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9._-]{1,100}$"
    )
    #: The hub's private ECR repository (not `ecr.repository`).
    image: str = Field(pattern=r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")


class PlatformSection(_Section):
    """The repositories whose own workflows plan and apply the platform, and its hub."""

    #: Each once, in order: the first is the platform's own.
    repositories: tuple[PlatformRepository, ...] = Field(min_length=1)
    hub: PlatformHub | None = None

    @model_validator(mode="after")
    def _repositories_and_hub(self) -> PlatformSection:
        seen: set[str] = set()
        for entry in self.repositories:
            if entry.repository in seen:
                raise ValueError(
                    f"platform.repositories: {entry.repository} is listed twice; "
                    "each repository is trusted once"
                )
            seen.add(entry.repository)
        if self.hub is not None and self.hub.repository not in seen:
            raise ValueError(
                f"platform.hub.repository {self.hub.repository} is not one of "
                "platform.repositories; the hub is trusted under its entry's IDs"
            )
        return self


_TXT_NAME = re.compile(
    r"^[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?)*$"
)


class DnsSection(_Section):
    zone: str = Field(pattern=r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
    zone_id: str = Field(pattern=r"^Z[A-Z0-9]{5,31}$")
    #: TXT records of the zone's owner: "@" or a name relative to the zone.
    txt_records: dict[str, tuple[str, ...]] = {}

    @model_validator(mode="after")
    def _txt_records_are_well_formed(self) -> DnsSection:
        for name, values in self.txt_records.items():
            if name != "@" and (
                not _TXT_NAME.match(name) or name == self.zone or name.endswith(f".{self.zone}")
            ):
                raise ValueError(
                    f"dns.txt_records: {name!r} must be @ or a lowercase record name "
                    f"relative to {self.zone}"
                )
            if not values or any(not 1 <= len(v) <= 255 or '"' in v for v in values):
                raise ValueError(
                    f"dns.txt_records.{name} needs at least one string of 1 to 255 "
                    "characters without double quotes"
                )
        return self


class EcrSection(_Section):
    #: The old `jaws-cli` image's repository. A platform whose image is its hub's leaves
    #: it out, and the foundation creates no such repository.
    repository: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
    keep_release_images: int = Field(ge=1)
    expire_untagged_after_days: int = Field(ge=1)


class SyncSection(_Section):
    cache_control: str = "public, max-age=3600"  # assets without a content hash
    preview_cache_control: str = "public, max-age=300"
    #: Pages: always fresh after a publish.
    html_cache_control: str = "public, max-age=0, must-revalidate"
    #: `site.immutable_paths`.
    immutable_cache_control: str = "public, max-age=31536000, immutable"


class BotSection(_Section):
    """How bot projects run: the health check and the records layout prefix."""

    #: Bot projects (components: container-image + lichess-bot): the container
    #: must log this within `health_seconds` after a deploy, or it is rolled back.
    health_log_pattern: str = "awaiting challenges"
    health_seconds: int = Field(default=90, ge=10, le=600)
    records_prefix: str = Field(pattern=r"^([a-z0-9][a-z0-9-]*/)+$")
    #: Zones of the bot VPC's public subnets, in order (the bot uses the first).
    #: Spot tasks try each, so list every zone that offers their type; append
    #: only, since subnets are numbered by position.
    availability_zones: tuple[str, ...] = Field(min_length=1, max_length=6)
    #: How long a build waits for a release's assets to be attached: release
    #: workflows publish first and upload their build outputs afterwards.
    asset_wait: str = "30m"
    #: The pinned Amazon Linux 2023 image per architecture, by its Amazon-owned image
    #: name (e.g. al2023-ami-2023.9.20251027.0-kernel-6.1-x86_64). A bot's instance
    #: changes OS only when its pin changes; an architecture without a pin follows
    #: the latest image, which replaces the instance on every Amazon release.
    amis: dict[Literal["x86_64", "arm64"], str] = {}

    @field_validator("asset_wait")
    @classmethod
    def _asset_wait(cls, value: str) -> str:
        parse_duration(value)
        return value

    @property
    def asset_wait_seconds(self) -> int:
        return parse_duration(self.asset_wait)

    @field_validator("amis")
    @classmethod
    def _ami_names(cls, value: dict[str, str]) -> dict[str, str]:
        for architecture, name in value.items():
            if name.startswith("ami-") or not re.fullmatch(r"[A-Za-z0-9._()/-]{3,128}", name):
                raise ValueError(
                    f"{architecture}: {name!r} must be an Amazon image name like "
                    f"al2023-ami-2023.9.20251027.0-kernel-6.1-{architecture}, not an ID"
                )
            if not name.endswith(f"-{architecture}"):
                raise ValueError(f"{architecture}: {name!r} must end in -{architecture}")
        return value


class TaskLimits(_Section):
    """What any project file may ask for. `project.py` checks files against these."""

    #: Longest a task may run. GitHub stops a job at six hours.
    max_hours: int = Field(ge=1)
    max_vcpus: int = Field(ge=1)
    root_volume_gb: int = Field(ge=1)


class DatasetRetention(_Section):
    """The centrally approved retention of one dataset bucket.

    A consumer's dataset component must request exactly these values.
    """

    #: The dataset's `prefix` that `write_once` and `expire_prefixes` are
    #: relative to. Required when any retention is set; the file's own prefix
    #: must then equal it. An empty entry imposes no prefix.
    prefix: str | None = None
    write_once: tuple[str, ...] = ()
    expire_prefixes: dict[str, int] = {}
    expire_noncurrent_days: int | None = None
    versioning: bool = False

    @field_validator("prefix")
    @classmethod
    def _prefix(cls, value: str | None) -> str | None:
        if value is not None:
            check_prefixes((value,))
        return value

    @field_validator("write_once")
    @classmethod
    def _write_once(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return check_prefixes(value)

    @field_validator("expire_prefixes")
    @classmethod
    def _expire_prefixes(cls, value: dict[str, int]) -> dict[str, int]:
        check_prefixes(tuple(value))
        return value

    @model_validator(mode="after")
    def _retention_needs_a_prefix(self) -> DatasetRetention:
        relative = self.write_once or self.expire_prefixes
        if (relative or self.expire_noncurrent_days is not None) and self.prefix is None:
            raise ValueError(
                "prefix is required when write_once, expire_prefixes or "
                "expire_noncurrent_days is set: the dataset prefix they apply to"
            )
        return self


#: The default CIDR of the bot VPC; a Databricks project's `vpc_cidr` may not overlap it.
BOT_VPC_CIDR = "10.0.0.0/16"
#: The longest project name with a `databricks` entry: IAM role names are limited
#: to 64 characters and `<name_root>-<project>-databricks-cross-account` must fit.
DATABRICKS_PROJECT_NAME_MAX = 21
PLACEHOLDER_UUID = "00000000-0000-0000-0000-000000000000"

_KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_UUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _check_emails(value: tuple[str, ...]) -> tuple[str, ...]:
    for email in value:
        if not _EMAIL.match(email):
            raise ValueError(f"{email!r} is not an email address")
    return value


class DatabricksPolicy(_Section):
    """One cluster policy, centrally reviewed; a project lists the names it gets."""

    description: str
    #: The Databricks policy definition: attribute path to its rule.
    definition: dict[str, Any]


class DatabricksProject(_Section):
    """What one project's Databricks workspace is approved for."""

    compute_policies: tuple[str, ...]
    cost_center: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    #: Allocated centrally so IP capacity is owned here and overlaps are checkable.
    vpc_cidr: str
    #: Workspace admins, by email. Central because admins can change cluster policies,
    #: entitlements and grants; plain users are listed in the project's own file.
    admins: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _users_moved(cls, data: Any) -> Any:
        if isinstance(data, dict) and "users" in data:
            raise ValueError(
                "`users` no longer lives in the tool configuration: "
                "list the workspace users in the "
                "project's own jaws.yaml, under the databricks-workspace "
                "component (users: [name@example.com]); only admins are set here"
            )
        return data

    @field_validator("vpc_cidr")
    @classmethod
    def _vpc_cidr(cls, value: str) -> str:
        try:
            network = ipaddress.IPv4Network(value, strict=True)
        except ValueError as exc:
            raise ValueError(f"vpc_cidr {value!r} is not an IPv4 network: {exc}") from exc
        if not 16 <= network.prefixlen <= 20:
            raise ValueError(f"vpc_cidr {value!r} must be between /16 and /20")
        return value

    @field_validator("admins")
    @classmethod
    def _emails(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _check_emails(value)


class DatabricksSection(_Section):
    """The Databricks account the workspace projects live in (the `databricks:` section)."""

    #: False until the owner has created the service principal and set its secret;
    #: the foundation's Databricks resources and the live checks wait for true.
    enabled: bool
    account_id: str = Field(pattern=_UUID)
    client_id: str = Field(pattern=_UUID)
    #: The SSM parameter holding the service principal's client secret. When the platform
    #: leaves it out, `/<name_root>/databricks/client-secret` (`databricks_defaults`).
    secret_parameter: str
    #: The account's metastore. When left out, `<name_root>-us-east-1`.
    metastore_name: str
    metastore_admins: tuple[str, ...] = Field(min_length=1)
    #: The pinned Amazon Linux 2023 arm64 image name of the NAT instance.
    nat_ami: str
    #: The deployment-name prefix Databricks configured for this account, if any. With
    #: one, a workspace's URL is `<prefix>-<project>`; without, Databricks picks the URL.
    deployment_name_prefix: str | None = Field(default=None, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    #: The audit-log bucket. When left out, `<name_root>-databricks-audit-logs`.
    audit_bucket: str
    events_prefix: str = Field(default="events/", pattern=r"^([a-z0-9][a-z0-9-]*/)+$")
    compute_policies: dict[str, DatabricksPolicy] = {}
    readiness_timeout: str = "20m"
    #: The shared-objects host's URL (foundation/databricks.tf, `databricks_shared_host`):
    #: the workspace the data-access stack binds and grants onboarded datasets through.
    #: Databricks picks it when the workspace is created; the foundation checks it matches.
    shared_host_url: str | None = Field(
        default=None, pattern=r"^https://[a-z0-9.-]+\.cloud\.databricks\.com$"
    )

    @field_validator("metastore_admins")
    @classmethod
    def _emails(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _check_emails(value)

    @field_validator("nat_ami")
    @classmethod
    def _nat_ami(cls, value: str) -> str:
        if value.startswith("ami-") or not re.fullmatch(r"[A-Za-z0-9._()/-]{3,128}", value):
            raise ValueError(f"{value!r} must be an Amazon image name, not an ID")
        if not value.endswith("-arm64"):
            raise ValueError(f"{value!r} must be an arm64 image (end in -arm64)")
        return value

    @field_validator("compute_policies")
    @classmethod
    def _policy_names(cls, value: dict[str, DatabricksPolicy]) -> dict[str, DatabricksPolicy]:
        for name in value:
            if not _KEBAB.match(name):
                raise ValueError(f"compute_policies: name {name!r} must be kebab-case")
            if "autotermination_minutes" not in value[name].definition:
                raise ValueError(
                    f"compute_policies.{name}.definition must set autotermination_minutes "
                    "(the workspace module rejects a policy without it)"
                )
        return value

    @field_validator("readiness_timeout")
    @classmethod
    def _readiness_timeout(cls, value: str) -> str:
        parse_duration(value)
        return value

    @model_validator(mode="after")
    def _filled_in_once_enabled(self) -> DatabricksSection:
        """Once enabled, no placeholder may remain: the foundation would make the
        @example.com addresses metastore admins (its plan refuses the same)."""
        if not self.enabled:
            return self
        ids = {
            "account_id": "the Databricks account ID",
            "client_id": "the service principal's application (client) ID",
        }
        problems = [
            f"databricks.{name} is still the nil UUID placeholder; fill in {what}"
            for name, what in ids.items()
            if getattr(self, name).lower() == PLACEHOLDER_UUID
        ]
        admins = [e for e in self.metastore_admins if e.lower().endswith("@example.com")]
        if admins:
            problems.append(
                f"databricks.metastore_admins still holds the placeholder {', '.join(admins)}; "
                "replace it with the owner's real email (an account user)"
            )
        if problems:
            raise ValueError("; ".join(problems) + " (or set databricks.enabled back to false)")
        return self

    @property
    def readiness_timeout_seconds(self) -> int:
        return parse_duration(self.readiness_timeout)

    @property
    def has_placeholder_ids(self) -> bool:
        """True while `account_id` or `client_id` is still the nil UUID."""
        return PLACEHOLDER_UUID in (self.account_id.lower(), self.client_id.lower())


def monitoring_secrets_prefix(name_root: str) -> str:
    """Where the monitoring stack's owner-set secrets live in SSM: the Grafana admin
    and each Slack channel's webhook (`jaws monitoring secrets`). Never Terraform's.
    They live under the platform's name root, `/jaws/monitoring/` for the `jaws` root."""
    return f"/{name_root}/monitoring/"


def databricks_defaults(name_root: str) -> dict[str, str]:
    """The Databricks names a platform that leaves them out gets: they follow its name root.
    The foundation and scripts/databricks-credentials.sh derive the same names."""
    # The region is the product constant (databricks_names.REGION), spelled here to keep
    # this module free of the import.
    return {
        "secret_parameter": f"/{name_root}/databricks/client-secret",
        "metastore_name": f"{name_root}-us-east-1",
        "audit_bucket": f"{name_root}-databricks-audit-logs",
    }


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
#: The monitoring module's alert thresholds (spec 6.8) by name: True for a
#: warning and critical pair, False for a warning alone. An override replaces
#: the module's whole pair, so it states both.
MONITORING_THRESHOLDS = {
    "cpu_percent": True,
    "cpu_credits_percent": True,
    "memory_percent": True,
    "swap_percent": True,
    "disk_percent": True,
    "disk_full_days": True,
    "inodes_percent": True,
    "prometheus_size_percent": False,
    "prometheus_history_days": False,
    "container_restarts": True,
    "tls_days": True,
    "os_release_update_days": False,
    "normalizer_hours": True,
    "aws_charge_days": True,
    "databricks_delivery_hours": True,
    "cost_sync_hours": True,
    "anomaly_ratio": True,
    "untagged_daily_usd": False,
    "budget_spent_percent": True,
    "budget_forecast_percent": False,
}
#: The budget levels, percentages of each budget: above 0 (they may be over
#: 100), and a warning below its critical.
_BUDGET_THRESHOLDS = ("budget_spent_percent", "budget_forecast_percent")
#: The monitoring module's alert rules by name (its README's rule keys in snake
#: case), each of which monitoring.alerts can turn on or off. Every rule is on
#: unless set false, except cpu_credits, which the module keeps off unless set
#: true.
MONITORING_ALERTS = (
    "cpu",
    "cpu_credits",
    "memory",
    "swap",
    "oom_kill",
    "disk",
    "disk_full",
    "inodes",
    "prometheus_history",
    "target_down",
    "container_restarts",
    "tls_expiry",
    "rule_eval_failures",
    "os_release",
    "cost_sync_late",
    "normalizer_late",
    "normalizer_failed",
    "aws_charges_stale",
    "databricks_stale",
    "task_run_overdue",
    "task_run_over_ceiling",
    "budget_forecast",
    "budget_spent",
    "anomaly",
    "untagged_new",
)
_ON_HOUR = re.compile(r"^([01][0-9]|2[0-3]):00$")
_OFF_HOUR = re.compile(r"^(([01][0-9]|2[0-3]):00|24:00)$")
_MONITORING_AMI = re.compile(r"^al2023-ami-.+-arm64$")
#: A Graviton (arm64) type, which an arm64 image needs: a `g` after the
#: generation (t9g, m8gd, c7gn, g5g), never c7i or g6.
_GRAVITON_TYPE = re.compile(r"^[a-z]+[0-9]+[a-z]*g[a-z]*\.[a-z0-9]+$")
_S3_BUCKET = r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$"
_SLACK_CHANNEL = re.compile(r"^[a-z][a-z0-9-]{0,29}$")
_SSM_NAME = re.compile(r"^/[A-Za-z0-9_.\-/]+$")
_FQDN = r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"

_Usd = Annotated[float, Field(gt=0)]


class MonitoringSchedule(_Section):
    """The node's off-hours (spec 6.10): on from `on` to `off` on `days`, in
    `timezone`, and stopped otherwise. Raw cron is deliberately not accepted."""

    timezone: str
    days: tuple[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"], ...] = Field(min_length=1)
    on: str
    #: Up to 24:00, the midnight that ends the day.
    off: str

    @field_validator("timezone")
    @classmethod
    def _iana_zone(cls, value: str) -> str:
        problem = (
            f"monitoring.schedule.timezone {value!r} is not an IANA time zone, "
            "such as America/Denver"
        )
        try:
            zoneinfo.ZoneInfo(value)
        except zoneinfo.ZoneInfoNotFoundError:
            if not zoneinfo.available_timezones():
                problem += " (this system has no time zone database to check it against: tzdata)"
            raise ValueError(problem) from None
        except ValueError:
            raise ValueError(problem) from None
        return value

    @field_validator("days")
    @classmethod
    def _unique_days(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        twice = sorted({d for d in value if value.count(d) > 1}, key=WEEKDAYS.index)
        if twice:
            raise ValueError(f"monitoring.schedule.days lists {', '.join(twice)} more than once")
        return value

    @field_validator("on", "off", mode="before")
    @classmethod
    def _quoted(cls, value: Any, info: ValidationInfo) -> Any:
        if isinstance(value, int):
            raise ValueError(
                f'monitoring.schedule.{info.field_name} must be quoted, such as "20:00": '
                f"YAML reads a bare 20:00 as a number of minutes ({value})"
            )
        return value

    @field_validator("on")
    @classmethod
    def _on_hour(cls, value: str) -> str:
        if not _ON_HOUR.match(value):
            raise ValueError(
                f"monitoring.schedule.on {value!r} must be a whole hour, HH:00, from 00:00 to 23:00"
            )
        return value

    @field_validator("off")
    @classmethod
    def _off_hour(cls, value: str) -> str:
        if not _OFF_HOUR.match(value):
            raise ValueError(
                f"monitoring.schedule.off {value!r} must be a whole hour, HH:00, or 24:00 "
                "for the midnight that ends the day"
            )
        return value

    @model_validator(mode="after")
    def _one_window_a_day(self) -> MonitoringSchedule:
        on, off = int(self.on[:2]), int(self.off[:2])
        if off <= on:
            raise ValueError(
                f"monitoring.schedule.off {self.off} is not after monitoring.schedule.on "
                f"{self.on}: the node runs from on to off within each day, so there are no "
                "overnight windows (off may be 24:00, the midnight that ends the day)"
            )
        if (on, off) == (0, 24):
            raise ValueError(
                "monitoring.schedule.on 00:00 and monitoring.schedule.off 24:00 would start and "
                "stop the node at the same midnight; leave out monitoring.schedule to run all day"
            )
        if off - on < 4:
            raise ValueError(
                f"monitoring.schedule.off {self.off} is {off - on} hours after "
                f"monitoring.schedule.on {self.on}; the node runs at least 4 hours a day"
            )
        return self


class MonitoringBudgets(_Section):
    """Monthly budgets in USD: by provider, the total, by project, and by account
    (ID or name). Without a total, the module budgets the providers' sum."""

    total: _Usd | None = None
    providers: dict[Literal["aws", "databricks"], _Usd] = {}
    projects: dict[str, _Usd] = {}
    accounts: dict[str, _Usd] = {}


class GuardrailsSustainedVcpus(_Section):
    """More than `vcpus` running continuously for more than `hours`: a backstop
    for anything the other guardrails miss."""

    vcpus: int = Field(ge=1)
    #: None: the longest task (tasks.limits.max_hours) plus two.
    hours: int | None = Field(default=None, ge=1)


class MonitoringGuardrails(_Section):
    """The AWS-side spending guardrails (jaws-monitoring's guardrails module):
    alerts and checks AWS runs itself, so they work while the node is off and
    whatever started an instance. `daily_usd` and `sustained_vcpus` are off
    unless set; the rest default to on."""

    #: Where AWS sends the budget and anomaly alerts.
    emails: tuple[str, ...] = Field(min_length=1, max_length=10)
    #: An AWS Budget on the account's monthly spend, at the AWS budget and the
    #: budget alert levels.
    budgets: StrictBool = True
    #: A daily AWS Budget, for a spike a monthly budget hides.
    daily_usd: _Usd | None = None
    #: AWS Cost Anomaly Detection on the account, emailing a daily summary of
    #: anything above cost.anomaly_floor_usd.
    anomaly_detection: StrictBool = True
    #: End task instances past their lifetime, every 5 minutes.
    task_sweep: StrictBool = True
    #: Alert on a running instance no Jaws stack or `task run` started.
    unaccounted_instances: StrictBool = True
    sustained_vcpus: GuardrailsSustainedVcpus | None = None

    @field_validator("emails")
    @classmethod
    def _emails(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _check_emails(value)


class MonitoringCost(_Section):
    """The cost half of the platform: the billing bucket (the foundation's) and
    the providers whose bills land in it."""

    #: Bucket names are global, so it carries the account ID.
    bucket: str = Field(pattern=_S3_BUCKET)
    #: Deny overwrites and deletes under raw/; on once the first deliveries are checked.
    protect_raw: bool = False
    #: The organization's AWS bill, which the platform's owner exports into the bucket.
    aws: bool = True
    #: Databricks' billing, exported by a job on the shared workspace.
    databricks: bool = False
    budgets: MonitoringBudgets = MonitoringBudgets()
    #: A day must also be this many USD over its 14-day median to be an anomaly.
    anomaly_floor_usd: float = Field(default=2, ge=0)
    #: AWS's own alerts and checks; None sets up none of them.
    guardrails: MonitoringGuardrails | None = None

    @property
    def aws_budget_usd(self) -> float | None:
        """The AWS budget: cost.budgets.providers.aws, or the total without it."""
        return self.budgets.providers.get("aws", self.budgets.total)

    @model_validator(mode="after")
    def _a_provider(self) -> MonitoringCost:
        if not (self.aws or self.databricks):
            raise ValueError(
                "monitoring.cost.aws and monitoring.cost.databricks are both false; turn one on, "
                "or leave out monitoring.cost for a host-only node"
            )
        for provider in self.budgets.providers:
            if not getattr(self, provider):
                raise ValueError(
                    f"monitoring.cost.budgets.providers.{provider} budgets a provider whose bill "
                    f"is off (monitoring.cost.{provider} is false); turn it on or remove the budget"
                )
        if self.guardrails is not None and self.guardrails.budgets and self.aws_budget_usd is None:
            raise ValueError(
                "monitoring.cost.guardrails.budgets needs an AWS budget to set the AWS Budget "
                "to: set monitoring.cost.budgets.providers.aws (or budgets.total), or set "
                "guardrails.budgets to false"
            )
        return self


class MonitoringSlack(_Section):
    """Where alerts go: each channel is the SSM parameter holding its Slack
    incoming-webhook URL, and each route sends an area's alerts to a channel."""

    channels: dict[str, str] = Field(min_length=1)
    routes: dict[Literal["host", "pipeline", "cost"], str]

    @field_validator("channels")
    @classmethod
    def _channels(cls, value: dict[str, str]) -> dict[str, str]:
        for name in value:
            if not _SLACK_CHANNEL.match(name):
                raise ValueError(
                    f"monitoring.slack.channels.{name}: a channel is named with a lowercase "
                    "letter, then lowercase letters, digits or - (at most 30)"
                )
        return value

    @model_validator(mode="after")
    def _routes_name_channels(self) -> MonitoringSlack:
        if "host" not in self.routes:
            raise ValueError(
                "monitoring.slack.routes.host is required: the root notification policy "
                "sends host alerts, and every area without a route, there"
            )
        for area, channel in self.routes.items():
            if channel not in self.channels:
                raise ValueError(
                    f"monitoring.slack.routes.{area} names channel {channel!r}, which is not in "
                    f"monitoring.slack.channels ({', '.join(self.channels)})"
                )
        return self


class MonitoringThreshold(_Section):
    warning: float
    critical: float | None = None


class MonitoringSection(_Section):
    """The monitoring and cost platform (config/monitoring.yaml): the node the
    monitoring/ stack runs, the foundation's billing bucket, and where alerts go.
    Each optional part is off while it is left out."""

    instance_type: str = "t9g.medium"
    #: The pinned Amazon Linux 2023 arm64 image, by name: patching is a PR bumping it.
    ami: str
    #: Public HTTPS at this name in the dns zone; None keeps the node private.
    domain: str | None = Field(default=None, pattern=_FQDN)
    #: Daily snapshots of the data volume.
    snapshots: bool = False
    #: None runs the node all day.
    schedule: MonitoringSchedule | None = None
    #: None is a host-only node: no cost data, dashboards or rules.
    cost: MonitoringCost | None = None
    #: None notifies nobody: alerts show in Grafana only.
    slack: MonitoringSlack | None = None
    #: Overrides of the module's thresholds, by name.
    thresholds: dict[str, MonitoringThreshold] = {}
    #: Alert rules turned on or off, by name: every rule is on unless set false,
    #: except cpu_credits, which is off unless set true (the module's defaults).
    alerts: dict[str, StrictBool] = {}

    @field_validator("alerts")
    @classmethod
    def _alerts(cls, value: dict[str, bool]) -> dict[str, bool]:
        for name in value:
            if name not in MONITORING_ALERTS:
                raise ValueError(
                    f"monitoring.alerts.{name} is not one of the module's alert rules "
                    f"({', '.join(MONITORING_ALERTS)})"
                )
        return value

    @field_validator("instance_type")
    @classmethod
    def _graviton(cls, value: str) -> str:
        if not _GRAVITON_TYPE.match(value):
            raise ValueError(
                f"monitoring.instance_type {value!r} must be a Graviton (arm64) type such as "
                "t9g.medium: monitoring.ami is an arm64 image"
            )
        return value

    @field_validator("ami")
    @classmethod
    def _ami(cls, value: str) -> str:
        if not _MONITORING_AMI.match(value):
            raise ValueError(
                f"monitoring.ami {value!r} must be an Amazon Linux 2023 arm64 image name, "
                "al2023-ami-<release>-kernel-<version>-arm64, not an ID"
            )
        return value

    @field_validator("thresholds")
    @classmethod
    def _thresholds(cls, value: dict[str, MonitoringThreshold]) -> dict[str, MonitoringThreshold]:
        for name, threshold in value.items():
            if name not in MONITORING_THRESHOLDS:
                raise ValueError(
                    f"monitoring.thresholds.{name} is not one of the module's thresholds "
                    f"({', '.join(MONITORING_THRESHOLDS)})"
                )
            paired = MONITORING_THRESHOLDS[name]
            if paired and threshold.critical is None:
                raise ValueError(
                    f"monitoring.thresholds.{name} needs both warning and critical: an "
                    "override replaces the module's pair"
                )
            if not paired and threshold.critical is not None:
                raise ValueError(f"monitoring.thresholds.{name} has a warning only, no critical")
            if name in _BUDGET_THRESHOLDS:
                levels = [threshold.warning, threshold.critical]
                if any(level is not None and level <= 0 for level in levels):
                    raise ValueError(
                        f"monitoring.thresholds.{name} levels are percentages of each budget, "
                        "above 0 (they may be over 100)"
                    )
                if threshold.critical is not None and threshold.warning >= threshold.critical:
                    raise ValueError(
                        f"monitoring.thresholds.{name} warning {threshold.warning:g} must be "
                        f"below its critical {threshold.critical:g}"
                    )
        return value


#: A mailbox or alias name's boolean look-alikes: YAML 1.1 reads them as booleans, and
#: Terraform's yamldecode reads a bare `on:` key as "true".
_YAML_BOOLEAN_NAMES = frozenset({"y", "n", "yes", "no", "on", "off", "true", "false"})
_EMAIL_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")
_DKIM_SELECTOR = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_ZOHO_VERIFICATION = re.compile(r"^zoho-verification=zb[0-9a-z]+\.zmverify\.zoho\.com$")
_ZOHO_ORGANIZATION_ID = re.compile(r"^[0-9]{1,19}$")
#: A TXT value is at most 255 characters per string; a 2048-bit DKIM key is longer, so
#: the foundation splits it. This is the longest value it accepts.
_DKIM_MAX_LENGTH = 2048


class EmailMailbox(_Section):
    """A seat at the email provider (`email.mailboxes.<name>`)."""

    display_name: str = Field(min_length=1)
    #: Strict, as Terraform reads it: `yes` or `"true"` is refused, not taken as true.
    disabled: StrictBool = False


class EmailSpf(_Section):
    #: Other services that send mail as the domain, as SPF `include` domains.
    include: tuple[str, ...] = ()

    @field_validator("include")
    @classmethod
    def _domains(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for entry in value:
            if not re.match(_FQDN, entry):
                raise ValueError(f"{entry!r} is not a lowercase domain")
        return value


class EmailDmarc(_Section):
    policy: Literal["none", "quarantine", "reject"] = "none"
    #: The mailbox or alias that receives the aggregate reports (`rua`).
    reports: str | None = None


class ZohoSettings(_Section):
    """What Zoho issued for the organization (`email.zoho`); none of it is secret."""

    datacenter: Literal["us"]
    organization_id: str
    verification: str
    #: Selector to the TXT value Zoho generated for it.
    dkim: dict[str, str] = {}

    @field_validator("organization_id")
    @classmethod
    def _organization_id(cls, value: str) -> str:
        if not _ZOHO_ORGANIZATION_ID.match(value):
            raise ValueError(f"{value!r} is not an organization ID: 1 to 19 digits")
        return value

    @field_validator("verification")
    @classmethod
    def _verification(cls, value: str) -> str:
        if not _ZOHO_VERIFICATION.match(value):
            raise ValueError(
                f"{value!r} is not Zoho's verification value: "
                "zoho-verification=zb<token>.zmverify.zoho.com"
            )
        return value

    @field_validator("dkim")
    @classmethod
    def _dkim(cls, value: dict[str, str]) -> dict[str, str]:
        for selector, record in value.items():
            if not _DKIM_SELECTOR.match(selector):
                raise ValueError(f"dkim selector {selector!r} is not a DNS label")
            if not record.startswith("v=DKIM1;"):
                raise ValueError(f"dkim.{selector} must start with v=DKIM1;")
            if '"' in record:
                raise ValueError(f"dkim.{selector} must not hold a double quote")
            if len(record) > _DKIM_MAX_LENGTH:
                raise ValueError(f"dkim.{selector} is longer than {_DKIM_MAX_LENGTH} characters")
        return value


class EmailSection(_Section):
    """Organizational email (config/email.yaml): the mailboxes and aliases on the
    platform's domain. Leaving the section out turns the feature off."""

    provider: Literal["zoho"]
    domain: str = Field(pattern=_FQDN)
    mailboxes: dict[str, EmailMailbox] = {}
    #: Alias name to the mailbox that receives its mail.
    aliases: dict[str, str] = {}
    spf: EmailSpf = EmailSpf()
    dmarc: EmailDmarc = EmailDmarc()
    zoho: ZohoSettings | None = None

    def address(self, name: str) -> str:
        return f"{name}@{self.domain}"

    @model_validator(mode="after")
    def _provider_block_and_limits(self) -> EmailSection:
        if self.provider == "zoho" and self.zoho is None:
            raise ValueError("email.zoho: provider zoho needs its zoho block")
        capabilities = CAPABILITIES[self.provider]
        folded: dict[str, str] = {}
        declared = [("mailboxes", n) for n in self.mailboxes] + [
            ("aliases", n) for n in self.aliases
        ]
        for kind, name in declared:
            if not _EMAIL_NAME.match(name):
                raise ValueError(
                    f"email.{kind}: {name!r} must be lowercase letters, digits, . _ and -, "
                    "starting and ending with a letter or digit"
                )
            if name in _YAML_BOOLEAN_NAMES:
                raise ValueError(
                    f"email.{kind}: {name!r} is read as a boolean by YAML 1.1 and by Terraform; "
                    "pick another name"
                )
            if name in capabilities.reserved_names:
                raise ValueError(f"email.{kind}: {name!r} is refused by {self.provider}")
            if name.lower() in folded:
                raise ValueError(
                    f"email: {name!r} is both a mailbox and an alias"
                    if folded[name.lower()] != kind
                    else f"email.{kind}: {name!r} is declared twice"
                )
            folded[name.lower()] = kind
        count: dict[str, int] = {}
        for alias, target in self.aliases.items():
            if target in self.aliases:
                raise ValueError(f"email.aliases.{alias}: {target!r} is another alias")
            if target not in self.mailboxes:
                raise ValueError(f"email.aliases.{alias}: {target!r} is not a declared mailbox")
            count[target] = count.get(target, 0) + 1
        limit = capabilities.max_aliases
        for target, number in count.items():
            if limit is not None and number > limit:
                raise ValueError(
                    f"email.aliases: mailbox {target} has {number} aliases; "
                    f"{self.provider} allows at most {limit} aliases on a mailbox"
                )
        reports = self.dmarc.reports
        if reports is not None and reports not in folded:
            raise ValueError(f"email.dmarc.reports: {reports!r} is not a declared mailbox or alias")
        if self.dmarc.policy != "none" and self.zoho is not None and not self.zoho.dkim:
            raise ValueError(
                f"email.dmarc.policy {self.dmarc.policy} needs a DKIM selector in email.zoho.dkim"
            )
        return self


#: A folder a mirror grants a private site: a key prefix in the mirror's bucket, made of
#: segments of [A-Za-z0-9._-], each followed by `/`. It becomes a CloudFront path
#: pattern, where `*` and `?` are wildcards, an IAM resource in the bucket's policy and
#: a prefix the sign-in function matches, and this is the one set every layer accepts.
#: Test it with `fullmatch`, never `match`: `$` also matches before a trailing newline,
#: so `match` would admit "documents/\n".
MIRROR_FOLDER = re.compile(r"^([A-Za-z0-9._-]+/)+$")
#: The mirror folders one private site may serve, across all its mirrors: CloudFront's
#: default quota of 25 cache behaviors a distribution, less the site's own.
MAX_MIRROR_FOLDERS = 24
#: The longest path pattern CloudFront takes. A folder is served by the pattern
#: /files/<mirror>/<folder>*.
MAX_PATH_PATTERN = 255


class SignInSettings(_Section):
    """Who may sign in to a private site (`sign_in`)."""

    #: Keys of aws.access.users: a user's email and name are already there.
    users: tuple[str, ...] = Field(min_length=1)

    @field_validator("users")
    @classmethod
    def _each_user_once(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for user in value:
            if value.count(user) > 1:
                raise ValueError(f"lists {user} twice")
        return value


def _reader_folder_problem(reader: str, folders: tuple[str, ...]) -> str | None:
    """Why the folders a mirror grants `reader` would not be read alike by the edge
    function, the distribution's routes and the bucket policy, or None."""
    where = f"mirror.readers.{reader}"
    if not folders:
        return f"{where} grants no folder: give it at least one, or drop the reader"
    for index, folder in enumerate(folders):
        if not MIRROR_FOLDER.fullmatch(folder):
            return (
                f"{where}: folder {folder!r} is not a key prefix of segments of "
                "[A-Za-z0-9._-], each followed by /, such as documents/policies/"
            )
        if any(segment in (".", "..") for segment in folder.split("/")):
            return f"{where}: folder {folder!r} has a . or .. segment"
        for earlier in folders[:index]:
            if folder == earlier:
                return f"{where}: folder {folder!r} is listed twice"
            if folder.startswith(earlier) or earlier.startswith(folder):
                return f"{where}: folder {folder!r} overlaps {earlier!r}: grant one of the two"
    return None


class MirrorSettings(_Section):
    """What a mirror project's bucket is approved for (docs/mirrors.md).

    A mirror's bucket is always versioned and its current objects never expire, and it
    lives in the hub because whoever may set a bucket's lifecycle may erase its history.
    Its readers are the private sites that may serve folders of it.
    """

    #: Days before a noncurrent version expires. None keeps every version.
    expire_noncurrent_days: int | None = Field(default=None, ge=1)
    #: The private-site projects that may serve folders of this mirror, each with its
    #: folders (`MIRROR_FOLDER`), at /files/<mirror>/<folder>.
    readers: dict[str, tuple[str, ...]] = {}


class ProjectGuardrails(_Section):
    """What one project's task launch role and buckets are approved for.

    Reviewed in the platform's hub; the project's own file cannot widen any of it.
    """

    instance_types: tuple[str, ...] = ()
    task_profiles: tuple[str, ...] = ()
    datasets: dict[str, DatasetRetention] = {}
    #: Per-project override of `tasks.max_run_cost_usd`.
    max_run_cost_usd: float | None = None
    #: Present for a Databricks workspace project (needs the top-level `databricks`).
    databricks: DatabricksProject | None = None
    #: A mirror project's bucket settings. Only a mirror may have it, and it may leave it out.
    mirror: MirrorSettings | None = None


#: What a project is, which decides the stack and roles the foundation gives it:
#: a static site, a released Lichess bot, a research project (remote tasks and
#: datasets, never released; the bot stack without a release role), a
#: Databricks workspace, a mirror (a bucket that follows a repository; no
#: stack at all: the foundation builds its bucket and its two roles), or a
#: private site (a static site behind the platform's sign-in, which the
#: foundation builds whole; its repository only uploads files).
PROJECT_TYPES = ("site", "bot", "research", "databricks", "mirror", "private-site")
_PROJECT_KEY = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
#: What a project of a type that runs no tasks may not be approved for.
_TASK_FIELDS = ("instance_types", "task_profiles", "datasets", "max_run_cost_usd")


class OnboardedProject(ProjectGuardrails):
    """One project in config/projects.yaml: who it is, and what it is approved for
    (the guardrails it inherits)."""

    description: str = Field(min_length=1)
    type: Literal["site", "bot", "research", "databricks", "mirror", "private-site"]
    #: The repository's name under its owner (`projects.<owner>`).
    repository: str = Field(pattern=r"^[A-Za-z0-9._-]+$")
    #: Its numeric GitHub ID, which the CI roles' OIDC trust names.
    repository_id: str = Field(pattern=r"^\d+$")
    #: Keep trusting GitHub's name subject form `repo:<owner>/<name>:...` beside the
    #: immutable one, for a repository that still issues it (`jaws platform subjects`
    #: says which do). Remove it once the repository has opted in on GitHub.
    trust_name_subject: bool = False
    #: A site's or a private site's domain.
    domain: str | None = Field(
        default=None, pattern=r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
    )
    #: The sole production writer for a site, private site or mirror.
    production_publisher: Literal["apply", "core"] | None = None
    #: Who may sign in to a private site. Only a private site has it, and it must.
    sign_in: SignInSettings | None = None

    @model_validator(mode="after")
    def _fields_fit_the_type(self) -> OnboardedProject:
        if self.type in ("site", "private-site"):
            if self.domain is None:
                raise ValueError(f"a {self.type.replace('-', ' ')} needs its domain")
        elif self.domain is not None:
            raise ValueError(
                f"only a site or a private site has a domain, and this is a {self.type} project"
            )
        if self.production_publisher is not None and self.type not in (
            "site",
            "private-site",
            "mirror",
        ):
            raise ValueError("only a site, private site or mirror may set production_publisher")
        if self.type == "site":
            approved = [name for name in _TASK_FIELDS if getattr(self, name)]
            if approved:
                raise ValueError(
                    f"a site runs no tasks and has no datasets: drop {', '.join(approved)}"
                )
        if self.type == "private-site":
            if self.sign_in is None:
                raise ValueError("a private site needs its sign_in")
            if self.production_publisher == "apply":
                raise ValueError("a private site's production_publisher must be core or omitted")
            approved = [
                name for name in (*_TASK_FIELDS, "databricks", "mirror") if getattr(self, name)
            ]
            if approved:
                raise ValueError(
                    "a private site runs no tasks and has no datasets, databricks or mirror "
                    f"entry: drop {', '.join(approved)}"
                )
        elif self.sign_in is not None:
            raise ValueError(f"only a private site has sign_in, and this is a {self.type} project")
        if self.type == "mirror":
            if self.production_publisher == "apply":
                raise ValueError("a mirror's production_publisher must be core or omitted")
            approved = [name for name in _TASK_FIELDS if getattr(self, name)]
            if approved:
                raise ValueError(
                    f"a mirror runs no tasks and has no datasets: drop {', '.join(approved)}"
                )
            for reader, folders in (self.mirror.readers if self.mirror else {}).items():
                problem = _reader_folder_problem(reader, folders)
                if problem is not None:
                    raise ValueError(problem)
        elif self.mirror is not None:
            raise ValueError(f"only a mirror has a mirror entry, and this is a {self.type} project")
        if (self.databricks is None) == (self.type == "databricks"):
            raise ValueError(
                "a databricks project needs its databricks entry"
                if self.type == "databricks"
                else "only a databricks project has a databricks entry, and this is a "
                f"{self.type} project"
            )
        return self


#: Project keys the product owns: a project under one would take a feature's role names.
RESERVED_PROJECT_KEYS: tuple[str, ...] = ("email",)


class GithubOwner(_Section):
    """A GitHub organization or user (`projects.<owner>`) and the projects whose
    repositories it owns."""

    #: The owner's numeric GitHub ID (`gh api users/<owner> --jq .id`).
    owner_id: str = Field(pattern=r"^\d+$")
    projects: dict[str, OnboardedProject] = Field(min_length=1)

    @field_validator("projects")
    @classmethod
    def _keys_are_kebab_case(
        cls, value: dict[str, OnboardedProject]
    ) -> dict[str, OnboardedProject]:
        for key in value:
            if not _PROJECT_KEY.match(key):
                raise ValueError(f"project key {key!r} must be lowercase kebab-case")
            if key in RESERVED_PROJECT_KEYS:
                raise ValueError(
                    f"project key {key!r} is reserved: the {key} feature's roles and "
                    "parameters use that name"
                )
        return value


class TasksSection(_Section):
    """How `task run` sets up and follows task instances (component `task-runner`)."""

    #: The Rust toolchain every task instance installs with rustup. Pin a
    #: version: changing it is a new launch template version, not a rebuild.
    rust_toolchain: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]*$")
    #: Seconds between polls of a task's output and status.
    poll_seconds: int = Field(default=5, ge=1, le=60)
    #: Pinned images for task profiles, by key (a profile's `image`): the
    #: Amazon-owned image *name*, resolved to its ID by the bot stack. A
    #: profile's image changes only when its pin changes.
    images: dict[str, str] = {}
    #: What any project file may ask for.
    limits: TaskLimits
    #: Worst-case cost of one task; above it, the launch is refused.
    max_run_cost_usd: float = Field(gt=0)

    @field_validator("images")
    @classmethod
    def _image_names(cls, value: dict[str, str]) -> dict[str, str]:
        for key, name in value.items():
            if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", key):
                raise ValueError(f"images: key {key!r} must be kebab-case")
            if name.startswith("ami-") or not re.fullmatch(r"[A-Za-z0-9._()/ -]{3,128}", name):
                raise ValueError(f"images.{key}: {name!r} must be an Amazon image name, not an ID")
        return value


class Settings(_Section):
    """The whole tool configuration (every file of config/)."""

    tool: ToolSection = ToolSection()
    terraform: TerraformSection = TerraformSection()
    state: StateSection
    aws: AwsSection
    context: ContextSection
    #: The platform's brand (config/tool.yaml); Jaws's own unless a platform sets one.
    brand: BrandSection = BrandSection()
    dns: DnsSection
    platform: PlatformSection
    ecr: EcrSection
    sync: SyncSection = SyncSection()
    bot: BotSection
    tasks: TasksSection
    #: Every onboarded project, grouped by the GitHub owner of its repository: the
    #: `projects` section. `projects` (the property) indexes them by key.
    owners: dict[str, GithubOwner] = Field(default_factory=dict, alias="projects")
    databricks: DatabricksSection | None = None
    #: The monitoring and cost platform (config/monitoring.yaml); None builds none of it.
    monitoring: MonitoringSection | None = None
    #: Organizational email (config/email.yaml); None builds none of it.
    email: EmailSection | None = None

    _projects: dict[str, OnboardedProject] = PrivateAttr(default_factory=dict)
    _project_owners: dict[str, str] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _index_projects(self) -> Settings:
        projects: dict[str, OnboardedProject] = {}
        owners: dict[str, str] = {}
        for owner, group in self.owners.items():
            if not _GITHUB_OWNER.match(owner):
                raise ValueError(f"projects: {owner!r} is not a GitHub organization or user name")
            for key, project in group.projects.items():
                if key in projects:
                    raise ValueError(
                        f"project {key!r} is onboarded under both {owners[key]} and {owner}: "
                        "a project key is unique across owners"
                    )
                projects[key] = project
                owners[key] = owner
        self._projects = projects
        self._project_owners = owners
        return self

    @model_validator(mode="after")
    def _mirror_buckets_are_free(self) -> Settings:
        """A mirror's bucket is <name_root>-<key>-mirror, a site's or a private site's
        <name_root>-<key>, and a dataset's whatever its project approves: no two may be
        one bucket."""
        name_root = self.context.name_root
        for key, project in self._projects.items():
            if project.type != "mirror":
                continue
            bucket = f"{name_root}-{key}-mirror"
            site = self._projects.get(f"{key}-mirror")
            if site is not None and site.type in ("site", "private-site"):
                raise ValueError(
                    f"the bucket {bucket} is the mirror {key}'s and the "
                    f"{site.type.replace('-', ' ')} {key}-mirror's: rename one of the two projects"
                )
            for other, entry in self._projects.items():
                if bucket in entry.datasets:
                    raise ValueError(
                        f"the bucket {bucket} is the mirror {key}'s and a dataset of {other}: "
                        "rename the dataset or the mirror"
                    )
        return self

    @model_validator(mode="after")
    def _private_sites_fit_the_platform(self) -> Settings:
        """A private site's users are people of aws.access, its domain is its own, its
        names fit, and the mirror folders it serves are within its distribution's quota."""
        projects = self._projects
        private = [key for key, project in projects.items() if project.type == "private-site"]
        name_root, zone, sign_in = self.context.name_root, self.dns.zone, self.sign_in_domain
        monitoring = self.monitoring.domain if self.monitoring is not None else None
        taken = "the platform's sign-in domain, which the private sites' user pool takes"
        for key in private:
            site = projects[key]
            assert site.domain is not None and site.sign_in is not None  # _fields_fit_the_type
            access = self.aws.access
            if access is None:
                raise ValueError(
                    f"private site {key}: its sign_in.users are keys of aws.access.users, and "
                    "there is no aws.access section (config/aws.yaml)"
                )
            for user in site.sign_in.users:
                if user not in access.users:
                    raise ValueError(
                        f"private site {key}: sign_in.users names {user}, which is not a key "
                        "of aws.access.users (config/aws.yaml)"
                    )
            domain = site.domain
            where = f"private site {key}: domain {domain}"
            if domain != zone and not domain.endswith(f".{zone}"):
                raise ValueError(
                    f"{where} is not the dns zone {zone} or a name in it (config/sites.yaml), "
                    "where the foundation creates its record"
                )
            if domain == sign_in:
                raise ValueError(f"{where} is {taken}")
            for other, project in projects.items():
                if other != key and project.domain == domain:
                    raise ValueError(f"{where} is project {other}'s domain too")
                if project.type != "site":
                    continue
                if domain == f"preview.{project.domain}":
                    # Its certificate's validation record, _<token>.preview.<domain>, is the
                    # one ACM gives the site's *.preview.<domain> certificate.
                    raise ValueError(
                        f"{where} is the site {other}'s preview name, whose records that site's "
                        "preview certificate and CI roles own"
                    )
                if domain.endswith(f".preview.{project.domain}"):
                    raise ValueError(
                        f"{where} is under preview.{project.domain}, whose records the site "
                        f"{other}'s CI roles may rewrite"
                    )
                if project.domain != zone and domain.endswith(f".{project.domain}"):
                    # static-site/deploy grants the site's CI roles _*.<its domain>, which
                    # holds this site's validation record, _<token>.<domain>. A site at the
                    # apex would refuse every private site: Jaws-Platform/jaws#418.
                    raise ValueError(
                        f"{where} is under {project.domain}, the site {other}'s domain, whose "
                        f"CI roles may write _*.{project.domain} and so rewrite this site's "
                        "certificate validation record. Only a site at the zone's apex is "
                        "exempt, an open decision: Jaws-Platform/jaws#418"
                    )
            if domain == monitoring:
                raise ValueError(f"{where} is monitoring.domain too")
            function = f"{name_root}-{key}-sign-in"
            if len(function) > 64:
                raise ValueError(
                    f"private site {key}: its sign-in function {function} is {len(function)} "
                    "characters; Lambda and IAM allow at most 64, so shorten the project key"
                )
        if private:
            for other, project in projects.items():
                if project.domain == sign_in:
                    raise ValueError(f"project {other}: domain {sign_in} is {taken}")
            if monitoring == sign_in:
                raise ValueError(f"monitoring.domain {sign_in} is {taken}")
        served: dict[str, int] = {}
        for mirror, project in projects.items():
            for reader, folders in (project.mirror.readers if project.mirror else {}).items():
                if reader not in private:
                    raise ValueError(
                        f"mirror {mirror}: mirror.readers names {reader}, which is not a "
                        "private-site project in config/projects.yaml"
                    )
                control = f"{name_root}-{reader}/files/{mirror}"
                if len(control) > 64:
                    raise ValueError(
                        f"private site {reader}: its origin access control for mirror {mirror}, "
                        f"{control}, is {len(control)} characters; CloudFront allows at most 64, "
                        "so shorten one of the two project keys"
                    )
                for folder in folders:
                    pattern = f"/files/{mirror}/{folder}*"
                    if len(pattern) > MAX_PATH_PATTERN:
                        raise ValueError(
                            f"mirror {mirror}: mirror.readers.{reader}: folder {folder!r} makes "
                            f"the path pattern {pattern} {len(pattern)} characters; CloudFront "
                            f"allows at most {MAX_PATH_PATTERN}"
                        )
                served[reader] = served.get(reader, 0) + len(folders)
        for reader, count in served.items():
            if count > MAX_MIRROR_FOLDERS:
                raise ValueError(
                    f"private site {reader} reads {count} mirror folders across its mirrors; "
                    f"it may read at most {MAX_MIRROR_FOLDERS}, CloudFront's default quota of "
                    "25 cache behaviors a distribution less the site's own"
                )
        return self

    @property
    def projects(self) -> dict[str, OnboardedProject]:
        """Every onboarded project by its key, whichever owner it is under."""
        return self._projects

    @property
    def sign_in_domain(self) -> str:
        """The platform's sign-in domain, its user pool's custom domain in the zone. Every
        private site signs in there."""
        return f"sign-in.{self.dns.zone}"

    def repository(self, project: str) -> str:
        """An onboarded project's repository, as `<owner>/<name>`."""
        return f"{self.owner(project)}/{self._projects[project].repository}"

    def owner(self, project: str) -> str:
        """The GitHub organization or user an onboarded project is registered under."""
        return self._project_owners[project]

    @model_validator(mode="after")
    def _databricks_consistency(self) -> Settings:
        projects = {n: g.databricks for n, g in self.projects.items() if g.databricks}
        if self.databricks is None:
            if projects:
                raise ValueError(
                    f"projects {', '.join(sorted(projects))} have a databricks entry "
                    "but no databricks section is configured (config/databricks.yaml)"
                )
            return self
        central = self.databricks.compute_policies
        taken: list[tuple[str, ipaddress.IPv4Network]] = [
            ("the bot VPC", ipaddress.IPv4Network(BOT_VPC_CIDR))
        ]
        for name, project in sorted(projects.items()):
            if len(name) > DATABRICKS_PROJECT_NAME_MAX:
                raise ValueError(
                    f"project {name!r} has a databricks entry, so its name may be at most "
                    f"{DATABRICKS_PROJECT_NAME_MAX} characters (IAM role name limit)"
                )
            for policy in project.compute_policies:
                if policy not in central:
                    raise ValueError(
                        f"projects.{name}.databricks: compute policy {policy!r} is not "
                        "defined under databricks.compute_policies"
                    )
            network = ipaddress.IPv4Network(project.vpc_cidr)
            for other, other_network in taken:
                if network.overlaps(other_network):
                    raise ValueError(
                        f"projects.{name}.databricks.vpc_cidr {project.vpc_cidr} overlaps "
                        f"{other} ({other_network})"
                    )
            taken.append((f"project {name!r}", network))
        return self

    @model_validator(mode="before")
    @classmethod
    def _databricks_names_follow_the_name_root(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        section, context = data.get("databricks"), data.get("context")
        if not isinstance(section, dict) or not isinstance(context, dict):
            return data
        name_root = context.get("name_root")
        if not isinstance(name_root, str):
            return data
        return {**data, "databricks": {**databricks_defaults(name_root), **section}}

    @model_validator(mode="after")
    def _slack_channels_are_the_platform_s_secrets(self) -> Settings:
        slack = self.monitoring.slack if self.monitoring is not None else None
        prefix = monitoring_secrets_prefix(self.context.name_root)
        for name, parameter in (slack.channels if slack is not None else {}).items():
            if not (parameter.startswith(prefix) and _SSM_NAME.match(parameter)):
                raise ValueError(
                    f"monitoring.slack.channels.{name} {parameter!r} must be an SSM parameter "
                    f"under {prefix}, such as {prefix}slack/{name}"
                )
        return self

    @model_validator(mode="after")
    def _monitoring_domain_in_the_zone(self) -> Settings:
        domain = self.monitoring.domain if self.monitoring is not None else None
        if domain is not None and not domain.endswith(f".{self.dns.zone}"):
            raise ValueError(
                f"monitoring.domain {domain} is not a name in the dns zone {self.dns.zone} "
                "(config/sites.yaml), where the stack creates its record"
            )
        return self

    @model_validator(mode="after")
    def _email_fits_the_zone(self) -> Settings:
        email = self.email
        if email is None:
            return self
        if email.domain != self.dns.zone:
            raise ValueError(
                f"email.domain {email.domain} is not dns.zone {self.dns.zone} (config/sites.yaml): "
                "email is hosted on the platform's zone in this release"
            )
        apex = self.dns.txt_records.get("@", ())
        if any(value.strip().lower().startswith("v=spf1") for value in apex):
            raise ValueError(
                "dns.txt_records: @ holds an SPF value, which email owns; two SPF records make "
                "every SPF check fail. Put other senders in email.spf.include"
            )
        if email.zoho is not None and email.zoho.verification in apex:
            raise ValueError(
                "dns.txt_records: @ holds email.zoho.verification, which email publishes "
                "itself; remove it from dns.txt_records (Route 53 refuses a duplicate value)"
            )
        owned = ["_dmarc"]
        if email.zoho is not None:
            owned += [f"{selector}._domainkey" for selector in email.zoho.dkim]
        for name in owned:
            if name in self.dns.txt_records:
                raise ValueError(f"dns.txt_records: {name} is owned by email; remove it")
        return self

    @model_validator(mode="after")
    def _hub_image_has_its_own_repository(self) -> Settings:
        hub = self.platform.hub
        if hub is None:
            return self
        root = self.context.name_root
        if not hub.image.startswith(f"{root}-"):
            raise ValueError(
                f"platform.hub.image {hub.image} must be named {root}-…: the foundation's "
                f"apply role manages only {root}-* repositories"
            )
        for key in self.projects:
            if hub.image == f"{root}-{key}":
                raise ValueError(
                    f"platform.hub.image {hub.image} is project {key!r}'s repository "
                    f"({root}-<project>): its release role could push the hub image"
                )
        if self.ecr.repository is not None and hub.image == self.ecr.repository:
            raise ValueError(
                f"platform.hub.image {hub.image} is ecr.repository's; "
                "the hub image needs its own repository"
            )
        return self

    def run_cost_ceiling(self, project: str) -> float:
        """The project's `max_run_cost_usd` override, else `tasks.max_run_cost_usd`."""
        guardrails = self.projects.get(project)
        if guardrails is not None and guardrails.max_run_cost_usd is not None:
            return guardrails.max_run_cost_usd
        return self.tasks.max_run_cost_usd

    def state_key(self, project: str, environment: str, stack: str | None = None) -> str:
        """The state key of a project's environment, or of one of its stacks.

        A Databricks project has several stacks (`account`, `workspace`); each gets
        `<project>-<environment>-<stack>` as its file name. Without `stack` the key
        is unchanged.
        """
        key = self.state.key_template.format(project=project, environment=environment)
        if stack is None:
            return key
        if not key.endswith(".tfstate"):
            raise ValueError("key_template must end in .tfstate to add a stack suffix")
        return f"{key.removesuffix('.tfstate')}-{stack}.tfstate"


class _ConfigLoader(yaml.SafeLoader):
    """YAML 1.2's booleans, true and false only. PyYAML follows YAML 1.1, where
    on, off, yes and no are booleans too, so the schedule's `on:` would be the key
    True; the workflows' yq reads config/ as YAML 1.2, and the CLI reads it as yq
    does. Terraform's yamldecode reads a bare `on:` key as "true", so monitoring/
    accepts either.

    A repeated key is refused, naming it and its line: PyYAML keeps the last of two
    equal keys without a word, and so does Terraform's yamldecode."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            if (
                not isinstance(key_node, yaml.ScalarNode)
                or key_node.tag == "tag:yaml.org,2002:merge"
            ):
                continue
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found a repeated key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


_ConfigLoader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_ConfigLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


def default_config_path() -> Path:
    """JAWS_CONFIG, else /etc/jaws/config, where a platform's image holds it, else ./config."""
    if ENV_CONFIG_PATH in os.environ:
        return Path(os.environ[ENV_CONFIG_PATH])
    if IMAGE_CONFIG_PATH.is_dir():
        return IMAGE_CONFIG_PATH
    return LOCAL_CONFIG_PATH


def load_document(path: Path) -> dict[str, Any]:
    """The tool configuration as one mapping of its top-level sections.

    `path` is the config directory, whose `*.yaml` files are merged (each section
    in one file only), or a single file holding every section.
    """
    return _load_document_with_origin(path)[0]


def _load_document_with_origin(path: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """`load_document`, and the name of the file each section came from."""
    if path.is_dir():
        files = sorted(path.glob("*.yaml"))
        strays = sorted(p.name for p in path.glob("*.yml"))
        if strays:
            raise ConfigError(f"{path}: {', '.join(strays)}: config files end in .yaml")
        if not files:
            raise ConfigError(f"{path}: no .yaml files in the tool configuration directory")
    elif path.is_file():
        files = [path]
    else:
        raise ConfigError(f"tool configuration not found at {path}")
    document: dict[str, Any] = {}
    origin: dict[str, str] = {}
    for file in files:
        try:
            raw = yaml.load(file.read_text(), Loader=_ConfigLoader)
        except yaml.YAMLError as exc:
            raise ConfigError(f"{file}: not valid YAML: {exc}") from exc
        if raw is None:
            continue
        if not isinstance(raw, dict):
            raise ConfigError(f"{file}: expected a mapping at the top level")
        for section, value in raw.items():
            if section in document:
                raise ConfigError(
                    f"{file}: section {section!r} is already in {origin[section]}; "
                    "each section lives in one file"
                )
            document[section] = value
            origin[section] = file.name
    return document, origin


def load_settings(path: Path | None = None, environ: dict[str, str] | None = None) -> Settings:
    """Load the tool configuration (`load_document`) and apply the JAWS_* overrides.

    Only `JAWS_LOG_LEVEL` and `JAWS_LOG_FORMAT` may be overridden: they are the
    knobs a person debugging locally needs, and nothing else about how the
    tool runs should vary between runs of the same image.
    """
    env = os.environ if environ is None else environ
    if (
        path is None
        and ENV_CONFIG_PATH not in os.environ  # as default_config_path reads it, not `environ`
        and not IMAGE_CONFIG_PATH.is_dir()
        and not LOCAL_CONFIG_PATH.exists()
    ):
        raise ConfigError(NO_CONFIGURATION)
    path = path or default_config_path()
    raw, origin = _load_document_with_origin(path)

    tool = dict(raw.get("tool") or {})
    if "JAWS_LOG_LEVEL" in env:
        tool["log_level"] = env["JAWS_LOG_LEVEL"]
    if "JAWS_LOG_FORMAT" in env:
        tool["log_format"] = env["JAWS_LOG_FORMAT"]
    raw["tool"] = tool

    terraform_section = raw.get("terraform")
    owned: list[str] = []
    for key, section, present, home in (
        ("library", "library", "library" in raw, "src/jaws/product.yaml"),
        (
            "terraform.version",
            "terraform",
            isinstance(terraform_section, dict) and "version" in terraform_section,
            "src/jaws/product.yaml",
        ),
        (
            "plan",
            "plan",
            "plan" in raw,
            "src/jaws/product.py (PLAN_COMMENT_MAX_BYTES)",
        ),
    ):
        if present:
            where = f" in {origin[section]}" if path.is_dir() else ""
            owned.append(f"{key}{where}: belongs in {home}")
    if owned:
        raise ConfigError(
            f"{path}: {'; '.join(owned)}; the Jaws release owns these, "
            "not the platform configuration"
        )
    for legacy in ("production", "management", "development"):
        if legacy in raw:
            raise ConfigError(
                f"{path}: {legacy}: the accounts are the registry in aws.accounts "
                "(config/aws.yaml), each with its type; aws.primary names the one jaws builds in"
            )
    aws = raw.get("aws")
    if isinstance(aws, dict) and "account_id" in aws:
        raise ConfigError(
            f"{path}: aws.account_id: the accounts are the registry in aws.accounts "
            "(config/aws.yaml); aws.primary names the one jaws builds in"
        )
    try:
        return Settings.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"{path}: {_format_validation_error(exc)}") from exc


def _format_validation_error(exc: ValidationError) -> str:
    lines = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "<root>"
        lines.append(f"{location}: {error['msg']}")
    return "; ".join(lines)
