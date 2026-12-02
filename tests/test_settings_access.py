from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from jaws.errors import ConfigError
from jaws.settings import Settings, load_settings
from tests.conftest import CONFIG_DIR, repo_config
from tests.test_foundation_fixtures import _without_private_sites


def _user(**over: Any) -> dict[str, Any]:
    user: dict[str, Any] = {
        "given_name": "Owner",
        "family_name": "One",
        "email": "owner@example.com",
        "owner": True,
        "grants": {"management": ["administrator", "read_only"], "production": ["read_only"]},
    }
    user.update(over)
    return user


def _access(**over: Any) -> dict[str, Any]:
    access: dict[str, Any] = {"users": {"owner-one": _user()}}
    access.update(over)
    return access


def _load(tmp_path: Path, access: dict[str, Any] | None) -> Settings:
    raw = repo_config()
    if access is None:
        raw["aws"].pop("access", None)
        _without_private_sites(raw)  # a private site's users are people of aws.access
    else:
        raw["aws"]["access"] = copy.deepcopy(access)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return load_settings(path, environ={})


def test_roles_default_when_absent(tmp_path: Path) -> None:
    roles = _load(tmp_path, _access()).aws.access.roles  # type: ignore[union-attr]
    assert (roles.administrator.name, roles.administrator.hours) == ("AdministratorAccess", 1)
    assert roles.administrator.iso_duration == "PT1H"
    assert (roles.read_only.name, roles.read_only.hours) == ("ReadOnlyAccess", 8)
    assert roles.read_only.iso_duration == "PT8H"
    assert roles.by_kind("read_only") is roles.read_only


def test_a_partial_role_keeps_the_other_defaults(tmp_path: Path) -> None:
    access = _access(roles={"read_only": {"session_duration": "4h"}})
    roles = _load(tmp_path, access).aws.access.roles  # type: ignore[union-attr]
    assert roles.read_only.name == "ReadOnlyAccess"
    assert roles.read_only.iso_duration == "PT4H"
    assert roles.administrator.name == "AdministratorAccess"
    assert roles.administrator.session_duration == "1h"


@pytest.mark.parametrize("duration", ["0h", "13h", "30m", "1h30m", "PT1H"])
def test_duration_out_of_range(tmp_path: Path, duration: str) -> None:
    access = _access(roles={"read_only": {"session_duration": duration}})
    with pytest.raises(ConfigError, match="whole hours from 1h to 12h"):
        _load(tmp_path, access)


@pytest.mark.parametrize("name", ["Read Only", "A" * 33])
def test_role_name_characters(tmp_path: Path, name: str) -> None:
    with pytest.raises(ConfigError, match=r"A-Z a-z 0-9 _ -"):
        _load(tmp_path, _access(roles={"read_only": {"name": name}}))


def test_two_roles_with_one_name(tmp_path: Path) -> None:
    access = _access(roles={"administrator": {"name": "ReadOnlyAccess"}})
    with pytest.raises(ConfigError, match="both named ReadOnlyAccess"):
        _load(tmp_path, access)


def test_administrator_outlasting_read_only(tmp_path: Path) -> None:
    access = _access(
        roles={"administrator": {"session_duration": "2h"}, "read_only": {"session_duration": "1h"}}
    )
    with pytest.raises(
        ConfigError,
        match=r"administrator\.session_duration 2h is longer than read_only\.session_duration 1h",
    ):
        _load(tmp_path, access)


def test_grant_to_unknown_account(tmp_path: Path) -> None:
    access = _access(users={"owner-one": _user(grants={"staging-x": ["read_only"]})})
    with pytest.raises(ConfigError, match=r"grants an account not in the registry: staging-x"):
        _load(tmp_path, access)


def test_grant_of_unknown_role_kind(tmp_path: Path) -> None:
    access = _access(users={"owner-one": _user(grants={"production": ["root"]})})
    with pytest.raises(ConfigError, match=r"grants.*(administrator.*read_only)"):
        _load(tmp_path, access)


def test_role_granted_twice(tmp_path: Path) -> None:
    grants = {"production": ["read_only", "read_only"]}
    access = _access(users={"owner-one": _user(grants=grants)})
    with pytest.raises(ConfigError, match="lists read_only twice for production"):
        _load(tmp_path, access)


def test_management_admin_needs_owner(tmp_path: Path) -> None:
    bob = _user(
        given_name="Bob",
        email="bob@example.com",
        owner=False,
        grants={"management": ["administrator"]},
    )
    access = _access(users={"owner-one": _user(), "bob": bob})
    with pytest.raises(
        ConfigError,
        match=r"bob holds administrator in the management account \(management\) "
        r"but is not owner: true",
    ):
        _load(tmp_path, access)


def test_no_owner_holding_management_admin(tmp_path: Path) -> None:
    access = _access(users={"owner-one": _user(grants={"production": ["administrator"]})})
    with pytest.raises(
        ConfigError,
        match="no user with owner: true holds administrator in the management account",
    ):
        _load(tmp_path, access)


def test_user_name_characters(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="jane doe"):
        _load(
            tmp_path,
            _access(
                users={
                    "owner-one": _user(),
                    "jane doe": _user(email="j@example.com", owner=False, grants={}),
                }
            ),
        )


def test_user_names_differing_only_in_case(tmp_path: Path) -> None:
    jane = _user(given_name="Jane", email="jane@example.com", owner=False, grants={})
    upper = _user(given_name="Jane", email="jane2@example.com", owner=False, grants={})
    access = _access(users={"owner-one": _user(), "Jane": upper, "jane": jane})
    with pytest.raises(ConfigError, match="differ only in case"):
        _load(tmp_path, access)


def test_duplicate_email(tmp_path: Path) -> None:
    bob = _user(given_name="Bob", email="Owner@Example.com", owner=False, grants={})
    access = _access(users={"alice": _user(), "bob": bob})
    with pytest.raises(ConfigError, match="alice and bob share an email") as raised:
        _load(tmp_path, access)
    # Jaws never prints an email: the refusal names the users only.
    assert "@" not in str(raised.value)


@pytest.mark.parametrize("value", ["yes", "true", 1, "True"])
def test_owner_is_a_real_boolean(tmp_path: Path, value: object) -> None:
    """The stack reads `owner` with try(user.owner, false), which takes only a boolean."""
    access = _access(users={"owner-one": _user(owner=value)})
    with pytest.raises(ConfigError, match="owner: Input should be a valid boolean"):
        _load(tmp_path, access)


def test_bad_email(tmp_path: Path) -> None:
    access = _access(users={"owner-one": _user(email="not-an-email")})
    with pytest.raises(ConfigError, match="not an email address"):
        _load(tmp_path, access)


@pytest.mark.parametrize("field", ["given_name", "family_name"])
def test_empty_names(tmp_path: Path, field: str) -> None:
    access = _access(users={"owner-one": _user(**{field: ""})})
    with pytest.raises(ConfigError, match=field):
        _load(tmp_path, access)


def test_admin_role_arn_must_name_the_administrator_role(tmp_path: Path) -> None:
    access = _access(roles={"administrator": {"name": "Admin"}})
    with pytest.raises(
        ConfigError,
        match="admin_role_arn of production is not a role of the administrator "
        "permission set Admin",
    ):
        _load(tmp_path, access)


def test_access_is_optional(tmp_path: Path) -> None:
    assert _load(tmp_path, None).aws.access is None


def test_owners_in_file_order() -> None:
    settings = load_settings(CONFIG_DIR, environ={})
    assert settings.aws.access is not None
    assert settings.aws.access.owners == ("owner-one",)
    assert settings.aws.management is not None
    assert settings.aws.management[0] == "management"


def test_an_email_style_user_name_is_accepted(tmp_path: Path) -> None:
    users = {
        "owner-one": _user(),
        "jane@example.com": _user(email="j@example.com", owner=False, grants={}),
    }
    assert "jane@example.com" in _load(tmp_path, _access(users=users)).aws.access.users  # type: ignore[union-attr]


@pytest.mark.parametrize("name", ["a" * 129, "jane\n"])
def test_user_name_length_and_newline(tmp_path: Path, name: str) -> None:
    users = {"owner-one": _user(), name: _user(email="j@example.com", owner=False, grants={})}
    with pytest.raises(ConfigError, match="1 to 128 characters"):
        _load(tmp_path, _access(users=users))


def test_role_name_and_duration_refuse_a_trailing_newline(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"A-Z a-z 0-9 _ -"):
        _load(tmp_path, _access(roles={"read_only": {"name": "Admin\n"}}))
    with pytest.raises(ConfigError, match="whole hours from 1h to 12h"):
        _load(tmp_path, _access(roles={"read_only": {"session_duration": "8h\n"}}))


def test_access_needs_a_management_account(tmp_path: Path) -> None:
    raw = repo_config()
    del raw["aws"]["accounts"]["management"]
    raw["aws"]["access"] = _access(users={"bob": _user(owner=False, grants={})})
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ConfigError, match=r"aws\.access needs an account of type management"):
        load_settings(path, environ={})
