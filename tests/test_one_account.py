"""jaws builds in one account: the primary account of the registry (config/aws.yaml).

The registry's other accounts (management, development) are recorded, never
addressed, and the old `production:`, `management:` and `development:` sections
are refused, pointing at the registry, rather than ignored.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from jaws import cli
from jaws.errors import ConfigError
from jaws.settings import load_settings
from tests.conftest import CONFIG_DIR, fixture_config, repo_config
from tests.test_foundation_fixtures import HUB, HUB_REPOSITORY

runner = CliRunner()


def _write(tmp_path: Path, raw: dict[str, Any]) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    return path


def test_the_primary_account_is_production() -> None:
    settings = load_settings(CONFIG_DIR, environ={})
    assert settings.aws.primary == "production"
    assert settings.aws.account_id == "222222222222"
    assert settings.context.name_root == "jaws"
    assert (
        settings.context.organization == "Example-Platform"
        and settings.context.managed_by == "JAWS"
    )
    assert settings.state.bucket == "jaws-terraform-state-222222222222"
    assert settings.ecr.repository == "jaws-cli"
    by_type = {a.type: a.account_id for a in settings.aws.accounts.values()}
    assert by_type == {
        "management": "111111111111",
        "production": "222222222222",
        "development": "333333333333",
    }


@pytest.mark.parametrize("section", ["production", "management", "development"])
def test_an_old_account_section_is_refused(tmp_path: Path, section: str) -> None:
    raw = {**repo_config(), section: {"account_id": "111111111111"}}
    with pytest.raises(ConfigError, match=rf"{section}: the accounts are the registry"):
        load_settings(_write(tmp_path, raw), environ={})


@pytest.mark.parametrize("other", ["management", "development"])
def test_the_other_accounts_are_distinct_from_the_primary(tmp_path: Path, other: str) -> None:
    raw = repo_config()
    accounts = raw["aws"]["accounts"]
    accounts[other]["account_id"] = accounts["production"]["account_id"]
    with pytest.raises(ConfigError, match="distinct"):
        load_settings(_write(tmp_path, raw), environ={})


def test_config_env_prints_the_account_the_workflows_build_roles_from(tmp_path: Path) -> None:
    path = _write(tmp_path, repo_config())
    result = runner.invoke(cli.app, ["--config", str(path), "config", "env"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "account_id=222222222222",
        "name_root=jaws",
        "state_bucket=jaws-terraform-state-222222222222",
    ]


def test_config_env_names_no_image_repository(tmp_path: Path) -> None:
    path = _write(tmp_path, repo_config())
    result = runner.invoke(cli.app, ["--config", str(path), "config", "env"])
    assert result.exit_code == 0, result.output
    assert not [x for x in result.stdout.splitlines() if x.startswith("ecr_repository=")]


def test_config_env_reads_the_config_directory() -> None:
    result = runner.invoke(cli.app, ["--config", str(CONFIG_DIR), "config", "env"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[0] == "account_id=222222222222"


def test_config_env_follows_the_primary_account(tmp_path: Path) -> None:
    """Pointing `primary` at another account moves every role ARN with it."""
    raw = repo_config()
    raw["aws"]["primary"] = "development"
    result = runner.invoke(cli.app, ["--config", str(_write(tmp_path, raw)), "config", "env"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[0] == "account_id=333333333333"


@pytest.mark.parametrize(
    ("enabled", "host", "state"),
    [
        (True, "https://dbc-1.cloud.databricks.com", "ready"),
        (True, None, "awaiting-host"),
        (False, None, "disabled"),
    ],
)
def test_config_env_says_whether_databricks_is_ready(
    tmp_path: Path, enabled: bool, host: str | None, state: str
) -> None:
    raw = repo_config()
    raw["databricks"]["enabled"] = enabled
    raw["databricks"]["shared_host_url"] = host
    path = _write(tmp_path, raw)
    result = runner.invoke(cli.app, ["--config", str(path), "config", "env", "--databricks"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-1] == f"databricks={state}"


@pytest.mark.parametrize("configured", [True, False])
def test_config_env_says_whether_monitoring_is_configured(tmp_path: Path, configured: bool) -> None:
    """The monitoring stack's plan and apply are gated on its section: without it
    the foundation creates no monitoring roles to assume."""
    raw = repo_config()
    if not configured:
        raw.pop("monitoring")
    path = _write(tmp_path, raw)
    result = runner.invoke(cli.app, ["--config", str(path), "config", "env", "--monitoring"])
    assert result.exit_code == 0, result.output
    state = "configured" if configured else "absent"
    assert result.stdout.splitlines()[-1] == f"monitoring={state}"


def test_there_is_no_account_option() -> None:
    result = runner.invoke(cli.app, ["--account", "production", "config", "env"])
    assert result.exit_code != 0


@pytest.mark.parametrize(
    ("brand", "prefix"),
    [(None, "jaws"), ({"name": "Acme Platform", "check_prefix": "acme"}, "acme")],
)
def test_config_env_prints_the_check_prefix_of_the_job_names(
    tmp_path: Path, brand: dict[str, str] | None, prefix: str
) -> None:
    raw = fixture_config()
    raw.pop("brand", None)
    if brand:
        raw["brand"] = brand
    result = runner.invoke(
        cli.app, ["--config", str(_write(tmp_path, raw)), "config", "env", "--brand"]
    )
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-1] == f"check_prefix={prefix}"


def test_config_env_prints_the_hub_s_image_and_repository(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["platform"]["repositories"].append(dict(HUB_REPOSITORY))
    raw["platform"]["hub"] = dict(HUB)
    result = runner.invoke(
        cli.app, ["--config", str(_write(tmp_path, raw)), "config", "env", "--platform"]
    )
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[-2:] == [
        "platform_image=jaws-platform",
        "platform_repository=Example-Hub/platform",
    ]


def test_config_env_platform_needs_a_hub(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["platform"].pop("hub", None)
    result = runner.invoke(
        cli.app, ["--config", str(_write(tmp_path, raw)), "config", "env", "--platform"]
    )
    assert result.exit_code == 2
    assert "platform.hub" in result.output
