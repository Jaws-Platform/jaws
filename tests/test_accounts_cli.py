"""`jaws accounts plan|apply`: the owner's shell only, and a contact that leaves the
configuration is forgotten from the state, never cleared in AWS."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

import boto3
import pytest
from typer.testing import CliRunner

from jaws import accounts, cli, identity

from .conftest import baseline_config_path

if TYPE_CHECKING:
    from pathlib import Path

    from jaws.settings import Settings

runner = CliRunner()
PRODUCTION, DEVELOPMENT = "222222222222", "333333333333"
ADMIN = "arn:aws:sts::111111111111:assumed-role/AWSReservedSSO_AdministratorAccess_abc/owner-one"


def _change(key: str, actions: list[str]) -> dict[str, Any]:
    return {"address": accounts.address(key), "index": key, "change": {"actions": actions}}


SET = _change(f"{PRODUCTION}/billing", ["create"])
GONE = _change(f"{DEVELOPMENT}/operations", ["delete"])


class FakeTerraform:
    instances: ClassVar[list[FakeTerraform]] = []
    #: The plans `show_json` returns, in turn; the last one repeats.
    plans: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, settings: Settings, logger: Any, tfvars: Any) -> None:
        self.calls: list[str] = []
        self.tfvars = tfvars
        self.shown = 0
        FakeTerraform.instances.append(self)

    def prepare(self) -> Path:
        import tempfile
        from pathlib import Path

        return Path(tempfile.mkdtemp())

    def cleanup(self, failed: bool) -> None:
        pass

    def init(self) -> None:
        self.calls.append("init")

    def plan(self, out: Path, detailed_exitcode: bool = False) -> None:
        self.calls.append("plan")

    def show_json(self, planfile: Path) -> dict[str, Any]:
        plan = FakeTerraform.plans[min(self.shown, len(FakeTerraform.plans) - 1)]
        self.shown += 1
        return plan

    def state_rm(self, address: str) -> None:
        self.calls.append(f"state rm {address}")

    def apply(self, planfile: Path) -> None:
        self.calls.append("apply")


class FakeSession:
    def __init__(self, **kwargs: Any) -> None:
        pass

    def client(self, name: str) -> Any:
        return object()


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    FakeTerraform.instances = []
    FakeTerraform.plans = [{"resource_changes": [SET, GONE]}, {"resource_changes": [SET]}]
    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setattr(accounts, "AccountsTerraform", FakeTerraform)

    def check(*args: Any, **kwargs: Any) -> str:
        seen.append(kwargs)
        return ADMIN

    monkeypatch.setattr(identity, "check_owner_shell", check)
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    return seen


def _invoke(command: str, text: str | None = None) -> Any:
    return runner.invoke(
        cli.app, ["--config", str(baseline_config_path()), "accounts", command], input=text
    )


def test_plan_checks_the_owner_s_shell_and_exits_2_with_changes(
    checks: list[dict[str, Any]],
) -> None:
    result = _invoke("plan")
    assert result.exit_code == 2, result.output
    assert checks == [{"command": "jaws accounts"}]
    assert "production billing" in result.output
    assert "Stops managing (the value stays in AWS) (1):\n  development operations" in (
        result.output
    )
    assert FakeTerraform.instances[0].calls == ["init", "plan"]
    assert "@" not in result.output


def test_plan_exits_0_without_changes(checks: list[dict[str, Any]]) -> None:
    FakeTerraform.plans = [{"resource_changes": []}]
    result = _invoke("plan")
    assert result.exit_code == 0
    assert "No changes." in result.output


def test_the_stack_gets_the_resolved_contacts(checks: list[dict[str, Any]]) -> None:
    _invoke("plan")
    assert f"{PRODUCTION}/operations" in FakeTerraform.instances[0].tfvars["contacts"]


def test_apply_refuses_without_a_terminal(
    checks: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    result = _invoke("apply", "yes\n")
    assert result.exit_code != 0
    assert "apply needs an interactive terminal to confirm" in result.output
    assert checks == []


def test_apply_names_what_it_stops_managing_and_stops_on_anything_but_yes(
    checks: list[dict[str, Any]],
) -> None:
    result = _invoke("apply", "y\n")
    assert result.exit_code == 1
    assert "This stops managing (and leaves in AWS): development operations. Type yes" in (
        result.output
    )
    assert FakeTerraform.instances[0].calls == ["init", "plan"]


def test_apply_forgets_what_left_the_configuration_then_applies_the_plan_shown(
    checks: list[dict[str, Any]],
) -> None:
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0, result.output
    assert FakeTerraform.instances[0].calls == [
        "init",
        "plan",
        f'state rm aws_account_alternate_contact.this["{DEVELOPMENT}/operations"]',
        "plan",
        "apply",
    ]


def test_apply_with_nothing_to_forget_applies_the_first_plan(
    checks: list[dict[str, Any]],
) -> None:
    FakeTerraform.plans = [{"resource_changes": [SET]}]
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0, result.output
    assert "This stops managing (and leaves in AWS): nothing. Type yes" in result.output
    assert FakeTerraform.instances[0].calls == ["init", "plan", "apply"]


def test_apply_that_only_forgets_applies_nothing(checks: list[dict[str, Any]]) -> None:
    FakeTerraform.plans = [{"resource_changes": [GONE]}, {"resource_changes": []}]
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0, result.output
    assert "apply" not in FakeTerraform.instances[0].calls


def test_apply_stops_when_the_second_plan_differs_from_the_one_shown(
    checks: list[dict[str, Any]],
) -> None:
    other = _change(f"{PRODUCTION}/security", ["update"])
    FakeTerraform.plans = [{"resource_changes": [SET, GONE]}, {"resource_changes": [SET, other]}]
    result = _invoke("apply", "yes\n")
    assert result.exit_code != 0
    assert "differs from the one shown" in result.output
    assert "apply" not in FakeTerraform.instances[0].calls


def test_a_replacement_is_never_applied(checks: list[dict[str, Any]]) -> None:
    FakeTerraform.plans = [
        {"resource_changes": [_change(f"{PRODUCTION}/billing", ["delete", "create"])]}
    ]
    result = _invoke("apply", "yes\n")
    assert result.exit_code != 0
    assert "would clear it first" in result.output
    assert "Type yes" not in result.output
    assert "apply" not in FakeTerraform.instances[0].calls


def test_the_command_passes_the_real_environment_to_the_ci_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    result = _invoke("plan")
    assert result.exit_code != 0
    assert "jaws accounts runs only from the owner's shell, never in CI" in result.output
