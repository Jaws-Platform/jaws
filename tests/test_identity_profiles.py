from __future__ import annotations

from typing import Any

import boto3
import pytest
from typer.testing import CliRunner

from jaws import cli, identity
from jaws.errors import ConfigError
from jaws.identity import Instance, profiles

from .conftest import baseline_config_path

runner = CliRunner()
PORTAL = "https://d-0123456789.awsapps.com/start"
PREFIX = "arn:aws:sts::111111111111:assumed-role"
SSO_CALLER = f"{PREFIX}/AWSReservedSSO_AdministratorAccess_abc/owner-one"


def _block(profile: str, account: str, role: str) -> str:
    return (
        f"[profile {profile}]\nsso_session = {{root}}\nsso_account_id = {account}\n"
        f"sso_role_name = {role}\nregion = us-east-1\n"
    )


def _expected(root: str, *blocks: tuple[str, str, str]) -> str:
    head = (
        f"[sso-session {root}]\nsso_start_url = {PORTAL}\nsso_region = us-east-1\n"
        "sso_registration_scopes = sso:account:access\n"
    )
    return "\n".join([head, *(_block(*b).format(root=root) for b in blocks)])


def _with_users(settings: Any, users: dict[str, dict[str, Any]]) -> Any:
    access = settings.aws.access
    built = {
        name: access.users["owner-one"].model_copy(update={"grants": grants})
        for name, grants in users.items()
    }
    return settings.model_copy(
        update={
            "aws": settings.aws.model_copy(
                update={"access": access.model_copy(update={"users": built})}
            )
        }
    )


def test_profiles_for_the_owner(settings: Any) -> None:
    root = settings.context.name_root
    assert profiles(settings, "owner-one", PORTAL) == _expected(
        root,
        ("management-admin", "111111111111", "AdministratorAccess"),
        ("management-readonly", "111111111111", "ReadOnlyAccess"),
        ("production-admin", "222222222222", "AdministratorAccess"),
        ("production-readonly", "222222222222", "ReadOnlyAccess"),
        ("development-admin", "333333333333", "AdministratorAccess"),
        ("development-readonly", "333333333333", "ReadOnlyAccess"),
    )


def test_profiles_only_for_grants(settings: Any) -> None:
    only = _with_users(settings, {"carol": {"production": ("read_only",)}})
    assert profiles(only, "carol", PORTAL) == _expected(
        settings.context.name_root,
        ("production-readonly", "222222222222", "ReadOnlyAccess"),
    )


def test_unknown_user(settings: Any) -> None:
    with pytest.raises(ConfigError, match="owner-one"):
        profiles(settings, "nobody", PORTAL)


def test_user_without_grants(settings: Any) -> None:
    empty = _with_users(settings, {"bob": {}, "dan": {"production": ()}, "carol": {}})
    for name in ("bob", "dan"):
        with pytest.raises(ConfigError, match=f"{name} has no grants"):
            profiles(empty, name, PORTAL)


class FakeSession:
    def __init__(self, **kwargs: Any) -> None:
        pass

    def client(self, name: str) -> Any:
        return object()


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    seen: list[Any] = []
    monkeypatch.setattr(boto3.session, "Session", FakeSession)

    def check(sts: Any, settings: Any, environ: Any, require_owner: bool = True) -> str:
        seen.append(require_owner)
        return seen_arn[0]

    seen_arn = [SSO_CALLER]
    seen.append(seen_arn)
    monkeypatch.setattr(identity, "check_owner_shell", check)
    monkeypatch.setattr(identity, "instance", lambda *a: Instance("arn", "d-0123456789"))
    return seen


def _invoke(*args: str) -> Any:
    return runner.invoke(
        cli.app, ["--config", str(baseline_config_path()), "identity", "profiles", *args]
    )


def test_profiles_defaults_to_the_caller(fakes: list[Any], settings: Any) -> None:
    result = _invoke()
    assert result.exit_code == 0, result.output
    assert result.output.startswith(f"[sso-session {settings.context.name_root}]")
    assert "[profile production-readonly]" in result.output
    assert fakes[1] is False


def test_profiles_with_an_argument_names_the_user(fakes: list[Any]) -> None:
    fakes[0][0] = f"{PREFIX}/AWSReservedSSO_ReadOnlyAccess_abc/someone-else"
    assert _invoke("owner-one").exit_code == 0
    result = _invoke("nobody")
    assert result.exit_code != 0
    assert "owner-one" in result.output


def test_a_non_sso_caller_must_name_the_user(fakes: list[Any]) -> None:
    fakes[0][0] = f"{PREFIX}/some-role/session"
    result = _invoke()
    assert result.exit_code != 0
    assert "name the user" in result.output
