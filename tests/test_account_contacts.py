"""Alternate contacts in the account registry (`aws.contacts`, an account's `contacts`).

Opt-in: with no `contacts` nothing is managed. Each type resolves on its own, an
account's own contact over the platform's default, and a type set nowhere is left
alone. A contact has all four fields AWS requires, within its limits, and an unknown
type or field is refused rather than read as unmanaged.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from jaws.settings import AwsSection
from tests.conftest import fixture_config

SECURITY = {
    "name": "Security Team",
    "title": "Security",
    "email": "security@example.com",
    "phone": "+1-555-0101",
}
BILLING = {
    "name": "Finance Team",
    "title": "Billing",
    "email": "billing@example.com",
    "phone": "+1-555-0100",
}
ON_CALL = {
    "name": "On-call",
    "title": "Operations",
    "email": "ops@example.com",
    "phone": "+1 (555) 0102",
}


def _aws(**contacts: Any) -> dict[str, Any]:
    """The fixture's flat registry, without its contacts, and with these set."""
    aws: dict[str, Any] = copy.deepcopy(fixture_config()["aws"])
    aws.pop("contacts", None)
    for account in aws["accounts"].values():
        account.pop("contacts", None)
    for where, value in contacts.items():
        if where == "default":
            aws["contacts"] = value
        else:
            aws["accounts"][where]["contacts"] = value
    return aws


def _resolved(aws: dict[str, Any]) -> dict[str, dict[str, str]]:
    found = AwsSection.model_validate(aws).alternate_contacts()
    return {account: {k: c.name for k, c in kinds.items()} for account, kinds in found.items()}


def test_no_contacts_manages_nothing() -> None:
    assert AwsSection.model_validate(_aws()).alternate_contacts() == {}


def test_the_default_applies_to_every_account() -> None:
    assert _resolved(_aws(default={"security": SECURITY})) == {
        "management": {"security": "Security Team"},
        "production": {"security": "Security Team"},
        "development": {"security": "Security Team"},
    }


def test_an_account_overrides_one_type_at_a_time() -> None:
    other = {**SECURITY, "name": "Production Security"}
    aws = _aws(
        default={"billing": BILLING, "security": SECURITY},
        production={"operations": ON_CALL, "security": other},
    )
    assert _resolved(aws) == {
        "management": {"billing": "Finance Team", "security": "Security Team"},
        "production": {
            "billing": "Finance Team",
            "security": "Production Security",
            "operations": "On-call",
        },
        "development": {"billing": "Finance Team", "security": "Security Team"},
    }


def test_an_account_without_a_default_is_the_only_one_managed() -> None:
    assert _resolved(_aws(development={"operations": ON_CALL})) == {
        "development": {"operations": "On-call"}
    }


def test_a_grouped_registry_resolves_the_same() -> None:
    aws = _aws(default={"billing": BILLING})
    accounts = aws.pop("accounts")
    production = accounts["production"]
    production.pop("type")
    production["contacts"] = {"security": SECURITY}
    management = accounts["management"]
    management.pop("type")
    aws["organizations"] = {"Example-Org": {"management": management, "production": production}}
    aws["primary"] = "Example-Org/production"
    aws.pop("access")
    assert _resolved(aws) == {
        "Example-Org/management": {"billing": "Finance Team"},
        "Example-Org/production": {"billing": "Finance Team", "security": "Security Team"},
    }


@pytest.mark.parametrize(
    "contacts",
    [
        {"securty": SECURITY},
        {"primary": SECURITY},
        {"security": {**SECURITY, "fax": "+1-555-0199"}},
    ],
    ids=["misspelled type", "primary type", "unknown field"],
)
def test_an_unknown_type_or_field_is_refused(contacts: dict[str, Any]) -> None:
    for where in ("default", "production"):
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            AwsSection.model_validate(_aws(**{where: contacts}))


@pytest.mark.parametrize("missing", ["name", "title", "email", "phone"])
def test_an_incomplete_contact_is_refused(missing: str) -> None:
    contact = {k: v for k, v in SECURITY.items() if k != missing}
    for where in ("default", "production"):
        with pytest.raises(ValidationError, match="Field required"):
            AwsSection.model_validate(_aws(**{where: {"security": contact}}))


def test_a_null_type_is_refused_not_read_as_unmanaged() -> None:
    with pytest.raises(ValidationError, match="security is null"):
        AwsSection.model_validate(_aws(default={"security": None}))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "n" * 65),
        ("name", "  "),
        ("title", "t" * 51),
        ("title", ""),
        ("email", "not-an-email"),
        ("email", "a" * 243 + "@example.com"),
        ("phone", "555-CALL-NOW"),
        ("phone", "+1-555-0101-" + "0" * 14),
        ("phone", "+-()"),
    ],
)
def test_a_contact_outside_the_aws_limits_is_refused(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        AwsSection.model_validate(_aws(default={"security": {**SECURITY, field: value}}))


def test_the_aws_limits_themselves_are_accepted() -> None:
    contact = {
        "name": "n" * 64,
        "title": "t" * 50,
        "email": "a" * 242 + "@example.com",
        "phone": "+" + "1" * 24,
    }
    assert _resolved(_aws(production={"billing": contact})) == {"production": {"billing": "n" * 64}}


def test_the_neutral_fixture_shows_the_block() -> None:
    aws = fixture_config()["aws"]
    assert "contacts" in aws
    assert AwsSection.model_validate(aws).alternate_contacts()
