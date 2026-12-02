"""The account registry grouped by GitHub organization (`aws.organizations`).

An account is `<Organization>/<type>`: the key under its organization is its type.
The flat registry (`aws.accounts`) keeps working; a registry uses one or the other.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from jaws.errors import ConfigError
from jaws.identity import Grant, grants, profiles
from jaws.settings import Settings, load_settings
from tests.conftest import REPO_ROOT, repo_config

ADMIN = (
    "arn:aws:iam::{}:role/aws-reserved/sso.amazonaws.com/"
    "AWSReservedSSO_AdministratorAccess_0123456789abcdef"
)
PORTAL = "https://d-0123456789.awsapps.com/start"


def _grouped() -> dict[str, Any]:
    """The fixture's registry, grouped: the same three accounts, plus a second organization."""
    aws: dict[str, Any] = repo_config()["aws"]
    aws.pop("accounts")
    aws["primary"] = "Acme/production"
    aws["organizations"] = {
        "Acme": {
            "management": {"account_id": "111111111111", "description": "Organizations"},
            "production": {
                "account_id": "222222222222",
                "admin_role_arn": ADMIN.format("222222222222"),
                "description": "Everything jaws builds",
            },
            "development": {"account_id": "333333333333"},
        },
        "Other-Org": {
            "development": {"account_id": "123456789012"},
            "production": {"account_id": "111122223333"},
        },
    }
    aws["access"]["users"]["owner-one"]["grants"] = {
        "Acme/management": ["administrator", "read_only"],
        "Acme/production": ["administrator"],
        "Other-Org/production": ["read_only"],
    }
    return aws


def _load(tmp_path: Path, aws: dict[str, Any]) -> Settings:
    raw = repo_config()
    raw["aws"] = aws
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    return load_settings(path, environ={})


def test_a_grouped_registry_names_each_account_by_organization_and_type(tmp_path: Path) -> None:
    settings = _load(tmp_path, _grouped())
    registry = settings.aws.registry
    assert list(registry) == [
        "Acme/management",
        "Acme/production",
        "Acme/development",
        "Other-Org/development",
        "Other-Org/production",
    ]
    assert {name: a.type for name, a in registry.items()} == {
        "Acme/management": "management",
        "Acme/production": "production",
        "Acme/development": "development",
        "Other-Org/development": "development",
        "Other-Org/production": "production",
    }
    assert settings.aws.account_id == "222222222222"
    assert settings.aws.admin_role_arn == ADMIN.format("222222222222")
    assert settings.aws.management is not None
    assert settings.aws.management[0] == "Acme/management"
    assert list(settings.aws.of_type("production")) == ["Acme/production", "Other-Org/production"]


def test_the_flat_registry_is_the_registry_as_written(settings: Settings) -> None:
    assert list(settings.aws.registry) == ["management", "production", "development"]
    assert settings.aws.registry == settings.aws.accounts


def test_a_registry_is_flat_or_grouped_not_both(tmp_path: Path) -> None:
    aws = _grouped()
    aws["accounts"] = repo_config()["aws"]["accounts"]
    with pytest.raises(ConfigError, match=r"aws\.accounts or aws\.organizations, not both"):
        _load(tmp_path, aws)


def test_a_registry_has_an_account(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"] = {}
    aws.pop("access")
    with pytest.raises(ConfigError, match=r"no accounts: list them in aws\.organizations"):
        _load(tmp_path, aws)


def test_an_organization_has_an_account(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"]["Empty-Org"] = {}
    with pytest.raises(ConfigError, match=r"organizations\.Empty-Org"):
        _load(tmp_path, aws)


@pytest.mark.parametrize("name", ["-Acme", "Acme_Org", "Acme/Org", "acme org"])
def test_an_organization_is_named_as_github_spells_it(tmp_path: Path, name: str) -> None:
    aws = _grouped()
    aws["organizations"][name] = aws["organizations"].pop("Other-Org")
    with pytest.raises(ConfigError, match=re.escape(f"organization name {name!r}")):
        _load(tmp_path, aws)


def test_an_organization_s_keys_are_account_types(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"]["Other-Org"]["sandbox"] = {"account_id": "000000000000"}
    with pytest.raises(ConfigError, match=r"organizations\.Other-Org\.sandbox"):
        _load(tmp_path, aws)


def test_a_grouped_account_does_not_repeat_its_type(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"]["Other-Org"]["production"]["type"] = "production"
    with pytest.raises(ConfigError, match=r"organizations\.Other-Org\.production\.type"):
        _load(tmp_path, aws)


def test_grouped_accounts_are_distinct(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"]["Other-Org"]["production"]["account_id"] = "222222222222"
    with pytest.raises(
        ConfigError, match="accounts Acme/production and Other-Org/production are both 222222222222"
    ):
        _load(tmp_path, aws)


def test_a_grouped_registry_has_one_management_account(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"]["Other-Org"]["management"] = {"account_id": "000000000000"}
    with pytest.raises(
        ConfigError,
        match="accounts Acme/management, Other-Org/management are all of type management",
    ):
        _load(tmp_path, aws)


def test_the_primary_is_named_by_organization_and_type(tmp_path: Path) -> None:
    aws = _grouped()
    aws["primary"] = "production"
    with pytest.raises(ConfigError, match="primary 'production' is not in the registry"):
        _load(tmp_path, aws)


def test_a_grant_names_a_grouped_account(tmp_path: Path) -> None:
    aws = _grouped()
    aws["access"]["users"]["owner-one"]["grants"]["Other-Org/staging"] = ["read_only"]
    with pytest.raises(
        ConfigError, match="owner-one grants an account not in the registry: Other-Org/staging"
    ):
        _load(tmp_path, aws)


def test_a_grouped_admin_role_must_be_in_its_account(tmp_path: Path) -> None:
    aws = _grouped()
    aws["organizations"]["Acme"]["production"]["admin_role_arn"] = ADMIN.format("111111111111")
    with pytest.raises(ConfigError, match="is not a role in account 222222222222"):
        _load(tmp_path, aws)


def test_identity_grants_a_grouped_account_by_its_id(tmp_path: Path) -> None:
    """Assignments are keyed by account ID, so grouping a registry moves none."""
    settings = _load(tmp_path, _grouped())
    assert grants(settings) == [
        Grant("owner-one", "administrator", "111111111111"),
        Grant("owner-one", "read_only", "111111111111"),
        Grant("owner-one", "administrator", "222222222222"),
        Grant("owner-one", "read_only", "111122223333"),
    ]


def test_a_grouped_account_s_profiles_are_lowercase_kebab_case(tmp_path: Path) -> None:
    settings = _load(tmp_path, _grouped())
    found = re.findall(r"^\[profile (\S+)\]$", profiles(settings, "owner-one", PORTAL), re.M)
    assert found == [
        "acme-management-admin",
        "acme-management-readonly",
        "acme-production-admin",
        "other-org-production-readonly",
    ]


def test_the_foundation_s_grouped_fixture_is_a_valid_configuration() -> None:
    """foundation/tests/fixtures/grouped-registry.yaml, which the Terraform tests plan."""
    settings = load_settings(
        REPO_ROOT / "foundation" / "tests" / "fixtures" / "grouped-registry.yaml", environ={}
    )
    assert settings.aws.primary == "Example-Org/production"
    assert settings.aws.account_id == "222222222222"
