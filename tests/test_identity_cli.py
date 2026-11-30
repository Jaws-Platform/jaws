from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, ClassVar

import boto3
import pytest
from botocore.stub import Stubber
from typer.testing import CliRunner

from jaws import cli, identity
from jaws.errors import PreflightError
from jaws.identity import Discovery, Instance, check_owner_shell, render_summary, summarize

from .conftest import baseline_config_path

if TYPE_CHECKING:
    from pathlib import Path

    from jaws.settings import Settings

runner = CliRunner()
MANAGEMENT = "111111111111"
PREFIX = f"arn:aws:sts::{MANAGEMENT}:assumed-role"
ADMIN = f"{PREFIX}/AWSReservedSSO_AdministratorAccess_abc/owner-one"


def _sts(arn: str, account: str = MANAGEMENT) -> Any:
    sts = boto3.client("sts", region_name="us-east-1")
    stub = Stubber(sts)
    stub.add_response("get_caller_identity", {"UserId": "AIDA", "Account": account, "Arn": arn})
    stub.activate()
    return sts


def test_refuses_ci_environment(settings: Settings) -> None:
    with pytest.raises(PreflightError, match="never in CI"):
        check_owner_shell(_sts(ADMIN), settings, {"GITHUB_ACTIONS": "true"})
    with pytest.raises(PreflightError, match="never in CI"):
        check_owner_shell(_sts(ADMIN), settings, {"CI": "1"}, require_owner=False)


#: The profile the refusals name: it may not exist before `jaws identity profiles`.
PROFILE = re.escape(
    "use the management account's administrator profile (management-admin once "
    "`jaws identity profiles` has set it up)"
)


def test_refuses_another_account(settings: Settings) -> None:
    with pytest.raises(PreflightError, match=f"management account 111111111111: {PROFILE}"):
        check_owner_shell(_sts(ADMIN, account="123456789012"), settings, {})


def test_refuses_the_read_only_role(settings: Settings) -> None:
    arn = f"{PREFIX}/AWSReservedSSO_ReadOnlyAccess_abc/owner-one"
    with pytest.raises(PreflightError, match=f"{PROFILE}, as an owner signed in with "):
        check_owner_shell(_sts(arn), settings, {})


def test_refuses_a_non_owner_admin(settings: Settings) -> None:
    arn = f"{PREFIX}/AWSReservedSSO_AdministratorAccess_abc/bob"
    with pytest.raises(PreflightError, match="management-admin"):
        check_owner_shell(_sts(arn), settings, {})


def test_refuses_a_ci_role(settings: Settings) -> None:
    arn = f"{PREFIX}/jaws-infra-ci-apply/x"
    with pytest.raises(PreflightError, match=f"CI role; .*: {PROFILE}"):
        check_owner_shell(_sts(arn), settings, {}, require_owner=False)


def test_refuses_another_permission_set_that_starts_with_the_admin_name(
    settings: Settings,
) -> None:
    arn = f"{PREFIX}/AWSReservedSSO_AdministratorAccess_Billing_0123abcd/owner-one"
    with pytest.raises(PreflightError, match="management-admin"):
        check_owner_shell(_sts(arn), settings, {})


def test_accepts_an_owner_admin_session(settings: Settings) -> None:
    assert check_owner_shell(_sts(ADMIN), settings, {}) == ADMIN


def test_accepts_root(settings: Settings) -> None:
    root = f"arn:aws:iam::{MANAGEMENT}:root"
    assert check_owner_shell(_sts(root), settings, {}) == root


def test_without_require_owner_any_session_of_the_account_is_accepted(settings: Settings) -> None:
    arn = f"{PREFIX}/AWSReservedSSO_ReadOnlyAccess_abc/bob"
    assert check_owner_shell(_sts(arn), settings, {}, require_owner=False) == arn


# -- summarize ------------------------------------------------------------------------

BOB = 'module.access.aws_identitystore_user.this["bob"]'


def _change(address: str, actions: list[str], importing: bool = False) -> dict[str, Any]:
    change: dict[str, Any] = {"actions": actions}
    if importing:
        change["importing"] = {"id": "x"}
    resource: dict[str, Any] = {"address": address, "change": change}
    match = re.search(r"\.(aws_[a-z_]+)\.this(?:\[\"(.+)\"\])?$", address)
    if match:
        resource["type"] = match[1]
        if match[2]:
            resource["index"] = match[2]
    return resource


PLAN = {
    "resource_changes": [
        _change('module.access.aws_identitystore_user.this["owner-one"]', ["no-op"], True),
        _change('module.access.aws_ssoadmin_permission_set.this["a"]', ["create"]),
        _change('module.access.aws_ssoadmin_permission_set.this["b"]', ["update"]),
        _change(BOB, ["delete"]),
        _change('module.access.aws_ssoadmin_account_assignment.this["c"]', ["delete", "create"]),
        _change("module.state_bucket.aws_s3_bucket.this", ["no-op"]),
    ]
}


def test_summarize_sorts_the_changes() -> None:
    summary = summarize(PLAN)
    assert summary.imports == ['module.access.aws_identitystore_user.this["owner-one"]']
    assert summary.creates == ['module.access.aws_ssoadmin_permission_set.this["a"]']
    assert summary.updates == ['module.access.aws_ssoadmin_permission_set.this["b"]']
    assert summary.deletes == [BOB]
    assert summary.replaces == ['module.access.aws_ssoadmin_account_assignment.this["c"]']
    assert summary.deleted_users == ["bob"]
    assert summary.has_changes


def test_a_pure_import_is_a_change_but_deletes_no_user() -> None:
    summary = summarize({"resource_changes": [_change(BOB, ["no-op"], True)]})
    assert summary.has_changes
    assert summary.deleted_users == []
    assert not summarize({"resource_changes": [_change(BOB, ["no-op"])]}).has_changes


def test_a_deleted_user_is_found_by_type_whatever_the_module_address() -> None:
    plan = {
        "resource_changes": [
            {
                "address": 'module.renamed.aws_identitystore_user.this["bob"]',
                "type": "aws_identitystore_user",
                "index": "bob",
                "change": {"actions": ["delete"]},
            }
        ]
    }
    assert summarize(plan).deleted_users == ["bob"]


def test_render_summary_names_deleted_users_and_warnings() -> None:
    text = render_summary(summarize(PLAN), ["a permission set outside the configuration"])
    assert "Deletes the Identity Center user:\n  bob" in text
    assert "Not managed by Jaws" in text
    assert "a permission set outside the configuration" in text


# -- the commands ---------------------------------------------------------------------


class FakeTerraform:
    instances: ClassVar[list[FakeTerraform]] = []
    plan_json: ClassVar[dict[str, Any]] = PLAN

    def __init__(self, settings: Settings, logger: Any, tfvars: Any) -> None:
        self.calls: list[str] = []
        self.shown: Path | None = None
        self.applied: Path | None = None
        self.workdir: Path | None = None
        FakeTerraform.instances.append(self)

    def prepare(self) -> Path:
        import tempfile
        from pathlib import Path

        self.workdir = Path(tempfile.mkdtemp())
        return self.workdir

    def cleanup(self, failed: bool) -> None:
        pass

    def init(self) -> None:
        self.calls.append("init")

    def plan(self, out: Path, detailed_exitcode: bool = False) -> None:
        self.calls.append("plan")

    def show_json(self, planfile: Path) -> dict[str, Any]:
        self.calls.append("show_json")
        self.shown = planfile
        return FakeTerraform.plan_json

    def apply(self, planfile: Path) -> None:
        self.calls.append("apply")
        self.applied = planfile


class FakeSession:
    def __init__(self, **kwargs: Any) -> None:
        pass

    def client(self, name: str) -> Any:
        return object()


def _note(seen: list[str], name: str, value: Any) -> Any:
    seen.append(name)
    return value


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    FakeTerraform.instances = []
    FakeTerraform.plan_json = PLAN
    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setattr(identity, "IdentityTerraform", FakeTerraform)
    monkeypatch.setattr(identity, "check_owner_shell", lambda *a, **k: _note(seen, "check", ADMIN))
    monkeypatch.setattr(
        identity,
        "instance",
        lambda *a: _note(seen, "instance", Instance("arn", "d-0123456789")),
    )
    monkeypatch.setattr(identity, "discover", lambda *a: Discovery(warnings=["stray access"]))
    monkeypatch.setattr(identity, "render_tfvars", lambda *a: {})
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    return seen


def _invoke(command: str, text: str | None = None) -> Any:
    return runner.invoke(
        cli.app, ["--config", str(baseline_config_path()), "identity", command], input=text
    )


def test_apply_refuses_without_a_terminal(
    fakes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: False)
    result = _invoke("apply", "yes\n")
    assert result.exit_code != 0
    assert "apply needs an interactive terminal to confirm" in result.output
    assert fakes == []
    assert FakeTerraform.instances == []


def test_plan_exits_2_with_changes(fakes: list[str]) -> None:
    result = _invoke("plan")
    assert result.exit_code == 2
    assert "bob" in result.output
    assert FakeTerraform.instances[0].calls == ["init", "plan", "show_json"]


def test_plan_exits_0_without_changes(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    result = _invoke("plan")
    assert result.exit_code == 0
    assert "No changes." in result.output


def test_apply_with_no_changes_does_not_prompt(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {"resource_changes": []}
    result = _invoke("apply")
    assert result.exit_code == 0
    assert "No changes." in result.output
    assert "Type yes" not in result.output
    assert "apply" not in FakeTerraform.instances[0].calls


def test_apply_applies_only_after_yes(fakes: list[str]) -> None:
    result = _invoke("apply", "yes\n")
    assert result.exit_code == 0
    terraform = FakeTerraform.instances[0]
    assert terraform.calls == ["init", "plan", "show_json", "apply"]
    assert terraform.applied is not None
    assert terraform.applied == terraform.shown


def test_apply_stops_on_anything_else(fakes: list[str]) -> None:
    result = _invoke("apply", "y\n")
    assert result.exit_code == 1
    assert "apply" not in FakeTerraform.instances[0].calls


def test_apply_names_deleted_users_in_the_prompt(fakes: list[str]) -> None:
    result = _invoke("apply", "no\n")
    assert "This deletes: bob; replaces: " in result.output


def test_apply_names_replacements_in_the_prompt(fakes: list[str]) -> None:
    result = _invoke("apply", "no\n")
    assert 'replaces: module.access.aws_ssoadmin_account_assignment.this["c"]. Type yes' in (
        result.output
    )


def test_apply_names_a_replaced_user_in_the_prompt(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {
        "resource_changes": [
            _change('module.access.aws_identitystore_user.this["amy"]', ["create", "delete"])
        ]
    }
    result = _invoke("apply", "no\n")
    assert "This deletes: amy; replaces: module.access.aws_identitystore_user.this" in result.output


def test_apply_with_nothing_replaced_says_nothing(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {"resource_changes": [_change("x.aws_y.this", ["create"])]}
    assert "replaces: nothing. Type yes" in _invoke("apply", "no\n").output


def test_a_declined_apply_and_a_plan_with_changes_clean_up_normally(
    fakes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    flags: list[bool] = []
    monkeypatch.setattr(FakeTerraform, "cleanup", lambda self, failed: flags.append(failed))
    assert _invoke("plan").exit_code == 2
    assert _invoke("apply", "no\n").exit_code == 1
    assert flags == [False, False]


def test_the_command_passes_the_real_environment_to_the_ci_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    result = _invoke("plan")
    assert result.exit_code != 0
    assert "never in CI" in result.output


def test_apply_names_nobody_when_no_user_is_deleted(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {"resource_changes": [_change("x.y.z", ["create"])]}
    result = _invoke("apply", "no\n")
    assert "This deletes: nobody; replaces: " in result.output


def test_apply_counts_the_other_deletions_in_the_prompt(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {
        "resource_changes": [
            _change('module.access.aws_ssoadmin_account_assignment.this["a"]', ["delete"]),
            _change('module.access.aws_ssoadmin_account_assignment.this["b"]', ["delete"]),
        ]
    }
    result = _invoke("apply", "no\n")
    assert "This deletes: nobody (and 2 other resources); replaces: nothing. Type yes" in (
        result.output
    )


def test_apply_names_the_deleted_user_and_counts_the_rest(fakes: list[str]) -> None:
    FakeTerraform.plan_json = {
        "resource_changes": [
            _change(BOB, ["delete"]),
            _change('module.access.aws_ssoadmin_account_assignment.this["a"]', ["delete"]),
            _change(
                'module.access.aws_ssoadmin_account_assignment.this["c"]', ["create", "delete"]
            ),
        ]
    }
    result = _invoke("apply", "no\n")
    assert "This deletes: bob (and 1 other resource); replaces: " in result.output


def test_summarize_counts_deletions_other_than_users() -> None:
    summary = summarize(PLAN)
    assert summary.deleted_others == []
    assert summary.deletes_text == "bob"
