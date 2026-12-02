"""The primary contact in the account registry (`aws.primary_contact`, an account's
`primary_contact`).

Opt-in: with no `primary_contact` nothing is managed. An account's own replaces the
platform's default whole, never field by field, so every resolved contact is complete.
A contact has every field AWS requires, within its limits and formats, and an unknown
key is refused.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from jaws.settings import AwsSection
from tests.conftest import fixture_config

OWNER: dict[str, Any] = {
    "full_name": "Example Owner",
    "company_name": "Example Co",
    "website_url": "https://example.com",
    "address": {
        "line1": "1 Example Street",
        "city": "Example City",
        "state_or_region": "CA",
        "postal_code": "00000",
        "country_code": "US",
    },
    "phone": "+1-555-0100",
}
OPERATOR: dict[str, Any] = {
    "full_name": "Example Operator",
    "address": {
        "line1": "2 Example Street",
        "line2": "Suite 100",
        "city": "Example City",
        "postal_code": "00000",
        "country_code": "US",
    },
    "phone": "+1 (555) 0102",
}


def _aws(**contacts: Any) -> dict[str, Any]:
    """The fixture's flat registry, without its primary contacts, and with these set."""
    aws: dict[str, Any] = copy.deepcopy(fixture_config()["aws"])
    aws.pop("primary_contact", None)
    for account in aws["accounts"].values():
        account.pop("primary_contact", None)
    for where, value in contacts.items():
        if where == "default":
            aws["primary_contact"] = value
        else:
            aws["accounts"][where]["primary_contact"] = value
    return aws


def _names(aws: dict[str, Any]) -> dict[str, str]:
    found = AwsSection.model_validate(aws).primary_contacts()
    return {account: contact.full_name for account, contact in found.items()}


def _with(contact: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    changed = copy.deepcopy(contact)
    *parents, leaf = path.split(".")
    target = changed
    for part in parents:
        target = target[part]
    if value is _MISSING:
        target.pop(leaf)
    else:
        target[leaf] = value
    return changed


_MISSING = object()


def test_no_primary_contact_manages_nothing() -> None:
    assert AwsSection.model_validate(_aws()).primary_contacts() == {}


def test_the_default_applies_to_every_account() -> None:
    assert _names(_aws(default=OWNER)) == {
        "management": "Example Owner",
        "production": "Example Owner",
        "development": "Example Owner",
    }


def test_an_account_s_own_replaces_the_default_whole() -> None:
    found = AwsSection.model_validate(_aws(default=OWNER, production=OPERATOR)).primary_contacts()
    production = found["production"]
    assert production.full_name == "Example Operator"
    # Nothing of the default fills in what the account's own leaves out.
    assert production.company_name is None
    assert production.website_url is None
    assert production.address.state_or_region is None
    assert found["management"].company_name == "Example Co"


def test_an_account_s_own_without_a_default_manages_that_account_alone() -> None:
    assert _names(_aws(development=OPERATOR)) == {"development": "Example Operator"}


def test_a_grouped_registry_resolves_the_same() -> None:
    aws = _aws(default=OWNER)
    aws.pop("accounts")
    aws["primary"] = "Example-Org/production"
    aws.pop("access", None)
    aws["organizations"] = {
        "Example-Org": {
            "management": {"account_id": "111111111111"},
            "production": {"account_id": "222222222222", "primary_contact": OPERATOR},
        }
    }
    assert _names(aws) == {
        "Example-Org/management": "Example Owner",
        "Example-Org/production": "Example Operator",
    }


def test_the_fixture_shows_a_default_and_an_override() -> None:
    aws = AwsSection.model_validate(fixture_config()["aws"])
    assert {n: c.full_name for n, c in aws.primary_contacts().items()} == {
        "management": "Example Owner",
        "production": "Example Operator",
        "development": "Example Owner",
    }


@pytest.mark.parametrize(
    "path",
    [
        "full_name",
        "phone",
        "address",
        "address.line1",
        "address.city",
        "address.postal_code",
        "address.country_code",
    ],
)
def test_an_incomplete_contact_is_refused(path: str) -> None:
    with pytest.raises(ValidationError, match="Field required"):
        AwsSection.model_validate(_aws(default=_with(OWNER, path, _MISSING)))


@pytest.mark.parametrize("path", ["company_name", "website_url", "address.state_or_region"])
def test_the_optional_fields_may_be_left_out(path: str) -> None:
    aws = AwsSection.model_validate(_aws(default=_with(OWNER, path, _MISSING)))
    assert aws.primary_contacts()["management"].full_name == "Example Owner"


@pytest.mark.parametrize(
    ("path", "where"),
    [("fullname", "default"), ("address.zip", "default"), ("nickname", "production")],
)
def test_an_unknown_key_is_refused(path: str, where: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        AwsSection.model_validate(_aws(**{where: _with(OWNER, path, "x")}))


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("full_name", " ", "must not be blank"),
        ("full_name", "x" * 51, "at most 50 characters"),
        ("company_name", "x" * 51, "at most 50 characters"),
        ("website_url", "example.com", "is not a URL"),
        ("website_url", "ftp://example.com", "is not a URL"),
        ("website_url", "https://" + "x" * 250, "at most 256 characters"),
        ("phone", "call me", "is not a phone number"),
        ("phone", "+1-555-0100-0100-0100", "at most 20 characters"),
        ("address.line1", "x" * 61, "at most 60 characters"),
        ("address.city", "", "at least 1 character"),
        ("address.postal_code", "0" * 21, "at most 20 characters"),
        ("address.country_code", "us", "is not a country code"),
        ("address.country_code", "USA", "is not a country code"),
    ],
)
def test_a_field_outside_aws_s_limits_is_refused(path: str, value: Any, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        AwsSection.model_validate(_aws(default=_with(OWNER, path, value)))


def test_null_is_not_a_contact_to_clear() -> None:
    # AWS cannot clear a primary contact: null is the same as leaving it out.
    assert AwsSection.model_validate(_aws(default=None)).primary_contacts() == {}
