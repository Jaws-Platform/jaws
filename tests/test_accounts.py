"""`jaws accounts`: the accounts' alternate contacts and primary contact, from the
owner's shell.

The stack's variables come from the resolved contacts of the registry. With no
contacts of either kind configured the command refuses before any AWS call. A contact removed from
the configuration is not planned for deletion: the plan targets the configured ones,
and the apply drops the removed one from the state, leaving its value in AWS.
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, ClassVar

import boto3
import pytest
import yaml
from typer.testing import CliRunner

from jaws import accounts, cli, identity
from jaws.accounts import Summary, released, render_summary, summarize, targets
from jaws.errors import ConfigError
from jaws.platform import PLATFORM_STACKS, platform_stack
from jaws.settings import Settings, load_settings

from .conftest import REPO_ROOT, baseline_config_path, fixture_config

runner = CliRunner()
MANAGEMENT = "111111111111"
ADMIN = f"arn:aws:sts::{MANAGEMENT}:assumed-role/AWSReservedSSO_AdministratorAccess_abc/owner-one"


def _without_contacts(tmp_path: Path, keep: str | None = None) -> Path:
    """The fixture without its contacts, keeping `keep` (`contacts` or
    `primary_contact`) if given."""
    config: dict[str, Any] = copy.deepcopy(fixture_config())
    for kind in ("contacts", "primary_contact"):
        if kind == keep:
            continue
        config["aws"].pop(kind, None)
        for account in config["aws"]["accounts"].values():
            account.pop(kind, None)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False))
    return path


# -- the variables --------------------------------------------------------------------


def test_render_tfvars_is_one_contact_per_account_and_type(settings: Settings) -> None:
    tfvars = accounts.render_tfvars(settings)
    assert tfvars["region"] == "us-east-1"
    assert tfvars["management_account_id"] == MANAGEMENT
    assert sorted(tfvars["contacts"]) == sorted(
        [
            "management/billing",
            "management/security",
            "production/billing",
            "production/security",
            "production/operations",
            "development/billing",
            "development/security",
        ]
    )
    assert tfvars["contacts"]["production/operations"] == {
        "account_id": "222222222222",
        "type": "OPERATIONS",
        "name": "On-call",
        "title": "Operations",
        "email": "ops@example.com",
        "phone": "+1-555-0102",
    }
    assert tfvars["contacts"]["development/security"]["account_id"] == "333333333333"


def test_render_tfvars_is_one_primary_contact_per_account(settings: Settings) -> None:
    primary = accounts.render_tfvars(settings)["primary_contacts"]
    assert sorted(primary) == ["development", "management", "production"]
    assert primary["management"] == {
        "account_id": MANAGEMENT,
        "full_name": "Example Owner",
        "company_name": "Example Co",
        "website_url": "https://example.com",
        "address_line_1": "1 Example Street",
        "address_line_2": None,
        "address_line_3": None,
        "city": "Example City",
        "district_or_county": None,
        "state_or_region": "CA",
        "postal_code": "00000",
        "country_code": "US",
        "phone": "+1-555-0100",
    }
    # Production's own replaces the default whole: nothing of it fills in.
    assert primary["production"]["account_id"] == "222222222222"
    assert primary["production"]["full_name"] == "Example Operator"
    assert primary["production"]["company_name"] is None
    assert primary["production"]["address_line_2"] == "Suite 100"


def test_without_a_primary_contact_none_is_rendered(tmp_path: Path) -> None:
    tfvars = accounts.render_tfvars(load_settings(_without_contacts(tmp_path, keep="contacts")))
    assert tfvars["primary_contacts"] == {}
    assert tfvars["contacts"]


def test_a_primary_contact_alone_is_enough(tmp_path: Path) -> None:
    path = _without_contacts(tmp_path, keep="primary_contact")
    tfvars = accounts.render_tfvars(load_settings(path))
    assert tfvars["contacts"] == {}
    assert sorted(tfvars["primary_contacts"]) == ["development", "management", "production"]


def test_no_contacts_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no account contacts in the configuration"):
        accounts.render_tfvars(load_settings(_without_contacts(tmp_path)))


def test_the_state_is_its_own_key_in_the_owner_only_bucket(settings: Settings) -> None:
    text = accounts.backend(settings)
    assert f'bucket       = "{identity.state_bucket(settings)}"' in text
    assert 'key          = "project=accounts/env=prod/accounts-prod.tfstate"' in text
    assert accounts.STATE_KEY != identity.STATE_KEY


def test_its_terraform_keeps_contacts_out_of_the_debug_log(
    settings: Settings, logger: logging.Logger
) -> None:
    terraform = accounts.AccountsTerraform(settings, logger, {})
    assert terraform.log_contents is False
    assert terraform.backend() == accounts.backend(settings)


# -- a contact removed from the configuration -----------------------------------------

TFVARS: dict[str, Any] = {
    "contacts": {"production/security": {}, "production/billing": {}},
    "primary_contacts": {"production": {}},
}
STATE = [
    "data.aws_caller_identity.this",
    'aws_account_alternate_contact.this["production/security"]',
    'aws_account_alternate_contact.this["production/operations"]',
    'aws_account_alternate_contact.this["Example-Org/development/billing"]',
    'aws_account_primary_contact.this["production"]',
    'aws_account_primary_contact.this["Example-Org/development"]',
]


def test_a_removed_contact_is_released() -> None:
    assert released(STATE, TFVARS) == [
        "production/operations",
        "Example-Org/development/billing",
        "Example-Org/development/primary",
    ]


def test_a_primary_contact_s_key_is_its_account_s_resource() -> None:
    assert accounts.address("Example-Org/development/primary") == (
        'aws_account_primary_contact.this["Example-Org/development"]'
    )
    assert accounts.address("production/security") == (
        'aws_account_alternate_contact.this["production/security"]'
    )


def test_without_a_removed_contact_the_plan_is_whole() -> None:
    assert targets(TFVARS, []) == []


def test_with_a_removed_contact_the_plan_targets_only_the_configured() -> None:
    assert targets(TFVARS, ["production/operations"]) == [
        'aws_account_alternate_contact.this["production/security"]',
        'aws_account_alternate_contact.this["production/billing"]',
        'aws_account_primary_contact.this["production"]',
    ]


# -- the summary ----------------------------------------------------------------------


def _change(key: str, actions: list[str]) -> dict[str, Any]:
    return {"address": accounts.address(key), "change": {"actions": actions}}


PLAN = {
    "resource_changes": [
        {"address": "data.aws_organizations_organization.this", "change": {"actions": ["read"]}},
        _change("production/security", ["create"]),
        _change("production/billing", ["update"]),
        _change("development/billing", ["delete", "create"]),
        _change("management/billing", ["no-op"]),
        _change("production/primary", ["update"]),
        _change("development/primary", ["create"]),
        _change("management/primary", ["no-op"]),
    ]
}


def test_summarize_sorts_the_changes_by_account_and_type() -> None:
    summary = summarize(PLAN, ["production/operations"])
    assert summary == Summary(
        sets=["production/security", "development/primary"],
        updates=["production/billing", "production/primary"],
        replaces=["development/billing"],
        deletes=[],
        released=["production/operations"],
    )
    assert summary.has_changes


def test_a_release_alone_is_a_change() -> None:
    assert summarize({"resource_changes": []}, ["production/operations"]).has_changes
    assert not summarize({"resource_changes": []}, []).has_changes


def test_render_summary_names_accounts_and_types_not_values() -> None:
    text = render_summary(summarize(PLAN, ["production/operations"]))
    assert "Sets, overwriting what AWS has (2):\n  production: security" in text
    assert "Stops managing, leaving the value in AWS (1):\n  production: operations" in text
    assert "@" not in text
    assert render_summary(Summary()) == "No changes."


def test_the_written_primary_contacts_are_the_set_updated_and_replaced() -> None:
    summary = summarize(PLAN, [])
    assert accounts.written_primary(summary) == ["development/primary", "production/primary"]


# -- the primary contact's fields -----------------------------------------------------

WANTED = {
    "account_id": "222222222222",
    "full_name": "Example Operator",
    "company_name": None,
    "website_url": None,
    "address_line_1": "2 Example Street",
    "address_line_2": "Suite 100",
    "address_line_3": None,
    "city": "Example City",
    "district_or_county": None,
    "state_or_region": "CA",
    "postal_code": "00000",
    "country_code": "US",
    "phone": "+1-555-0102",
}
CURRENT_INFO = {
    "FullName": "Example Owner",
    "CompanyName": "Example Co",
    "AddressLine1": "2 Example Street",
    "City": "Example City",
    "StateOrRegion": "CA",
    "PostalCode": "00000",
    "CountryCode": "US",
    "PhoneNumber": "+1-555-0102",
}


class FakeAccount:
    def __init__(self, info: dict[str, str] | None = None) -> None:
        self.info = CURRENT_INFO if info is None else info
        self.calls: list[dict[str, Any]] = []

    def get_contact_information(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"ContactInformation": self.info}


def test_read_primary_names_a_member_account_and_not_the_management_account() -> None:
    client = FakeAccount()
    current = accounts.read_primary(client, "222222222222", MANAGEMENT)
    accounts.read_primary(client, MANAGEMENT, MANAGEMENT)
    assert client.calls == [{"AccountId": "222222222222"}, {}]
    assert current["full_name"] == "Example Owner"
    assert current["address_line_2"] is None


def test_primary_changes_are_every_changed_field_old_and_new() -> None:
    current = accounts.read_primary(FakeAccount(), "222222222222", MANAGEMENT)
    assert accounts.primary_changes(WANTED, current) == [
        ("full_name", "Example Owner", "Example Operator"),
        # AWS writes the whole record: a field the configuration leaves out is cleared.
        ("company_name", "Example Co", None),
        ("address.line2", None, "Suite 100"),
    ]


def test_render_summary_shows_the_primary_contact_s_fields() -> None:
    summary = Summary(updates=["production/primary"], sets=["development/primary"])
    summary.fields["production/primary"] = [("company_name", "Example Co", None)]
    summary.fields["development/primary"] = []
    text = render_summary(summary)
    assert (
        "Updates (1):\n  production: primary contact\n    company_name: 'Example Co' -> (none)"
        in text
    )
    assert (
        "  development: primary contact\n    no field changes: AWS already has these values" in text
    )


# -- the commands ---------------------------------------------------------------------


class FakeTerraform:
    instances: ClassVar[list[FakeTerraform]] = []
    plan_json: ClassVar[dict[str, Any]] = PLAN
    state: ClassVar[list[str]] = []

    def __init__(self, settings: Settings, logger: Any, tfvars: Any) -> None:
        self.tfvars = tfvars
        self.calls: list[str] = []
        self.targets: list[str] = []
        self.removed: list[str] = []
        FakeTerraform.instances.append(self)

    def prepare(self) -> Path:
        import tempfile

        return Path(tempfile.mkdtemp())

    def cleanup(self, failed: bool) -> None:
        pass

    def init(self) -> None:
        self.calls.append("init")

    def state_list(self) -> list[str]:
        self.calls.append("state_list")
        return list(FakeTerraform.state)

    def plan(self, out: Path, detailed_exitcode: bool = False, targets: Any = ()) -> None:
        self.calls.append("plan")
        self.targets = list(targets)

    def show_json(self, planfile: Path) -> dict[str, Any]:
        self.calls.append("show_json")
        return FakeTerraform.plan_json

    def apply(self, planfile: Path) -> None:
        self.calls.append("apply")

    def state_rm(self, address: str) -> None:
        self.calls.append("state_rm")
        self.removed.append(address)


class FakeSession:
    created: ClassVar[int] = 0
    account: ClassVar[FakeAccount] = FakeAccount()

    def __init__(self, **kwargs: Any) -> None:
        FakeSession.created += 1

    def client(self, name: str) -> Any:
        return FakeSession.account if name == "account" else object()


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    FakeTerraform.instances = []
    FakeTerraform.plan_json = PLAN
    FakeTerraform.state = []
    FakeSession.created = 0
    FakeSession.account = FakeAccount()
    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setattr(accounts, "AccountsTerraform", FakeTerraform)

    def check(*args: Any, **kwargs: Any) -> str:
        checks.append(kwargs)
        return ADMIN

    monkeypatch.setattr(identity, "check_owner_shell", check)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    return checks


def _invoke(command: str, text: str | None = None, config: Path | None = None) -> Any:
    path = config or baseline_config_path()
    return runner.invoke(cli.app, ["--config", str(path), "accounts", command], input=text)


def test_no_contacts_makes_no_aws_call(fakes: list[dict[str, Any]], tmp_path: Path) -> None:
    result = _invoke("plan", config=_without_contacts(tmp_path))
    assert result.exit_code != 0
    assert "no account contacts in the configuration" in result.output
    assert FakeSession.created == 0
    assert fakes == []
    assert FakeTerraform.instances == []


def test_plan_checks_the_owner_s_shell_and_exits_2_with_changes(
    fakes: list[dict[str, Any]],
) -> None:
    result = _invoke("plan")
    assert result.exit_code == 2
    assert fakes == [{"require_owner": True, "command": "jaws accounts"}]
    assert "production: security" in result.output
    terraform = FakeTerraform.instances[0]
    assert terraform.calls == ["init", "state_list", "plan", "show_json"]
    assert terraform.targets == []


def test_plan_shows_the_primary_contact_s_changed_fields(fakes: list[dict[str, Any]]) -> None:
    result = _invoke("plan")
    assert result.exit_code == 2
    assert (
        "  production: primary contact\n    full_name: 'Example Owner' -> 'Example Operator'"
        in (result.output)
    )
    assert "    company_name: 'Example Co' -> (none)" in result.output
    # Read from AWS only for the primary contacts the plan writes, and only to show them.
    assert FakeSession.account.calls == [
        {"AccountId": "333333333333"},
        {"AccountId": "222222222222"},
    ]


def test_plan_reads_no_primary_contact_it_does_not_write(fakes: list[dict[str, Any]]) -> None:
    FakeTerraform.plan_json = {"resource_changes": [_change("production/security", ["create"])]}
    result = _invoke("plan")
    assert result.exit_code == 2
    assert FakeSession.account.calls == []


def test_plan_without_a_primary_contact_plans_none(
    fakes: list[dict[str, Any]], tmp_path: Path
) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    result = _invoke("plan", config=_without_contacts(tmp_path, keep="contacts"))
    assert result.exit_code == 0
    assert FakeTerraform.instances[0].tfvars["primary_contacts"] == {}
    assert FakeSession.account.calls == []


def test_plan_exits_0_without_changes(fakes: list[dict[str, Any]]) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    result = _invoke("plan")
    assert result.exit_code == 0
    assert "No changes." in result.output


def test_plan_leaves_a_removed_contact_out_and_changes_no_state(
    fakes: list[dict[str, Any]],
) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    FakeTerraform.state = ['aws_account_alternate_contact.this["staging/security"]']
    result = _invoke("plan")
    assert result.exit_code == 2
    assert "Stops managing, leaving the value in AWS (1):\n  staging: security" in result.output
    terraform = FakeTerraform.instances[0]
    assert len(terraform.targets) == len(terraform.tfvars["contacts"]) + len(
        terraform.tfvars["primary_contacts"]
    )
    assert 'aws_account_alternate_contact.this["staging/security"]' not in terraform.targets
    assert "state_rm" not in terraform.calls


def test_apply_applies_only_after_yes(fakes: list[dict[str, Any]]) -> None:
    result = _invoke("apply", "y\n")
    assert result.exit_code == 1
    assert "apply" not in FakeTerraform.instances[0].calls
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0
    assert FakeTerraform.instances[1].calls[-1] == "apply"


def test_apply_names_replacements_in_the_prompt(fakes: list[dict[str, Any]]) -> None:
    result = _invoke("apply", "no\n")
    assert "This deletes or replaces: development/billing. Type yes" in result.output


def test_apply_releases_a_removed_primary_contact_without_changing_it(
    fakes: list[dict[str, Any]],
) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    FakeTerraform.state = ['aws_account_primary_contact.this["staging"]']
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0
    assert "Stops managing, leaving the value in AWS (1):\n  staging: primary contact" in (
        result.output
    )
    terraform = FakeTerraform.instances[0]
    assert 'aws_account_primary_contact.this["staging"]' not in terraform.targets
    assert terraform.calls[-2:] == ["apply", "state_rm"]
    assert terraform.removed == ['aws_account_primary_contact.this["staging"]']
    assert FakeSession.account.calls == []


def test_apply_releases_a_removed_contact_without_deleting_it(
    fakes: list[dict[str, Any]],
) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    FakeTerraform.state = ['aws_account_alternate_contact.this["staging/security"]']
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0
    terraform = FakeTerraform.instances[0]
    assert terraform.calls[-2:] == ["apply", "state_rm"]
    assert terraform.removed == ['aws_account_alternate_contact.this["staging/security"]']


def test_apply_refuses_without_a_terminal(
    fakes: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    result = _invoke("apply", "yes\n")
    assert result.exit_code != 0
    assert "apply needs an interactive terminal to confirm" in result.output
    assert FakeTerraform.instances == []


def test_the_command_refuses_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    result = _invoke("plan")
    assert result.exit_code != 0
    assert "jaws accounts runs only from the owner's shell, never in CI" in result.output


# -- nothing in CI reaches it ---------------------------------------------------------

GITHUB = REPO_ROOT / ".github"
FORBIDDEN = (
    "accounts plan",
    "accounts apply",
    "stacks/accounts",
    "project=accounts",
    "aws_account_primary_contact",
    "PutContactInformation",
    "primary_contact",
)


def test_no_workflow_or_action_names_jaws_accounts() -> None:
    for path in sorted(GITHUB.rglob("*")):
        if path.is_file():
            text = path.read_text(errors="ignore")
            assert not any(word in text for word in FORBIDDEN), str(path.relative_to(GITHUB))


def test_accounts_is_not_a_platform_stack() -> None:
    assert "accounts" not in PLATFORM_STACKS
    with pytest.raises(ConfigError):
        platform_stack("accounts")


def test_the_stack_has_no_backend_or_owner_values_in_the_product() -> None:
    assert not (REPO_ROOT / "accounts" / "backend").exists()
    variables = json.dumps(sorted(p.name for p in (REPO_ROOT / "accounts").glob("*.tfvars*")))
    assert variables == "[]"


def test_no_ci_role_can_write_a_contact() -> None:
    # Only the owner's management-account session writes contacts: no foundation or
    # stack policy of a CI role names Account Management's contact actions.
    actions = ("account:PutContactInformation", "account:PutAlternateContact", "account:*")
    for root in ("foundation", "stacks", "data-access", "monitoring", "release-infra"):
        for path in sorted((REPO_ROOT / root).rglob("*.tf")):
            text = path.read_text()
            assert not any(a in text for a in actions), str(path.relative_to(REPO_ROOT))
