"""The accounts stack's variables, backend and plan summary (src/jaws/accounts.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import yaml

from jaws import accounts
from jaws.errors import ConfigError
from jaws.platform import PLATFORM_STACKS, platform_stack

from .conftest import REPO_ROOT, fixture_config, fixture_settings

if TYPE_CHECKING:
    from pathlib import Path

    from jaws.settings import Settings

GITHUB = REPO_ROOT / ".github"
MANAGEMENT, PRODUCTION, DEVELOPMENT = "111111111111", "222222222222", "333333333333"


def test_tfvars_name_every_resolved_contact_by_account_id_and_type(settings: Settings) -> None:
    tfvars = accounts.render_tfvars(settings)
    assert tfvars["region"] == "us-east-1"
    assert tfvars["management_account_id"] == MANAGEMENT
    contacts = tfvars["contacts"]
    assert sorted(contacts) == sorted(
        [
            f"{MANAGEMENT}/billing",
            f"{MANAGEMENT}/security",
            f"{PRODUCTION}/billing",
            f"{PRODUCTION}/security",
            f"{PRODUCTION}/operations",
            f"{DEVELOPMENT}/billing",
            f"{DEVELOPMENT}/security",
        ]
    )
    expected = settings.aws.alternate_contacts()["production"]["operations"]
    assert contacts[f"{PRODUCTION}/operations"] == {
        "account_id": PRODUCTION,
        "type": "operations",
        "name": expected.name,
        "title": expected.title,
        "email": expected.email,
        "phone": expected.phone,
    }
    for key, contact in contacts.items():
        assert key == f"{contact['account_id']}/{contact['type']}"


def test_without_contacts_the_stack_manages_nothing(tmp_path: Path) -> None:
    config = fixture_config()
    config["aws"].pop("contacts")
    for account in config["aws"]["accounts"].values():
        account.pop("contacts", None)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False))
    assert accounts.render_tfvars(fixture_settings(path, environ={}))["contacts"] == {}


def test_the_state_is_its_own_key_in_the_identity_stack_s_bucket(settings: Settings) -> None:
    text = accounts.backend(settings)
    assert f'bucket       = "jaws-owner-access-state-{MANAGEMENT}"' in text
    assert 'key          = "project=accounts/env=prod/accounts-prod.tfstate"' in text
    assert "use_lockfile = true" in text


def test_names_label_each_key_with_its_account(settings: Settings) -> None:
    labels = accounts.names(settings)
    assert labels[f"{PRODUCTION}/security"] == "production security"


def _change(key: str, actions: list[str]) -> dict[str, Any]:
    return {
        "address": accounts.address(key),
        "type": "aws_account_alternate_contact",
        "index": key,
        "change": {"actions": actions},
    }


def test_a_delete_is_a_contact_to_forget_never_to_clear() -> None:
    summary = accounts.summarize(
        {
            "resource_changes": [
                _change(f"{PRODUCTION}/billing", ["create"]),
                _change(f"{PRODUCTION}/security", ["update"]),
                _change(f"{DEVELOPMENT}/operations", ["delete"]),
                _change(f"{MANAGEMENT}/billing", ["delete", "create"]),
                _change(f"{MANAGEMENT}/security", ["no-op"]),
            ]
        }
    )
    assert summary.creates == [f"{PRODUCTION}/billing"]
    assert summary.updates == [f"{PRODUCTION}/security"]
    assert summary.forgets == [f"{DEVELOPMENT}/operations"]
    assert summary.replaces == [f"{MANAGEMENT}/billing"]
    assert summary.has_changes
    assert not accounts.summarize({"resource_changes": [_change("x", ["no-op"])]}).has_changes


def test_the_summary_names_accounts_and_says_what_stays_in_aws(settings: Settings) -> None:
    summary = accounts.Summary(
        creates=[f"{PRODUCTION}/billing"], forgets=[f"{DEVELOPMENT}/operations"]
    )
    text = accounts.render_summary(summary, accounts.names(settings))
    assert f"Sets (1):\n  production billing ({PRODUCTION}/billing)" in text
    assert (
        "Stops managing (the value stays in AWS) (1):\n"
        f"  development operations ({DEVELOPMENT}/operations)"
    ) in text
    assert accounts.render_summary(accounts.Summary(), {}) == "No changes."


def test_the_summary_carries_no_email(settings: Settings) -> None:
    keys = list(accounts.render_tfvars(settings)["contacts"])
    text = accounts.render_summary(accounts.Summary(creates=keys), accounts.names(settings))
    assert "@" not in text


# -- guards ---------------------------------------------------------------------------


def test_accounts_is_not_a_platform_stack() -> None:
    assert "accounts" not in PLATFORM_STACKS
    with pytest.raises(ConfigError):
        platform_stack("accounts")


def test_no_workflow_or_action_names_jaws_accounts() -> None:
    forbidden = ("accounts plan", "accounts apply", "stacks/accounts", "project=accounts")
    for path in sorted(GITHUB.rglob("*")):
        if path.is_file():
            text = path.read_text(errors="ignore")
            assert not any(word in text for word in forbidden), str(path.relative_to(GITHUB))


def test_the_stack_uses_a_plain_resource_only_where_agents_md_allows_it() -> None:
    agents = (REPO_ROOT / "AGENTS.md").read_text()
    assert "aws_account_alternate_contact" in agents
    resources = [
        line
        for path in sorted((REPO_ROOT / "accounts").glob("*.tf"))
        for line in path.read_text().splitlines()
        if line.startswith("resource ")
    ]
    assert resources == ['resource "aws_account_alternate_contact" "this" {']
