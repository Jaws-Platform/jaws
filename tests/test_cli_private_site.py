"""The CLI on a private site's project file: validate, and the commands that refuse it."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from jaws import cli
from tests.conftest import FIXTURES, fixture_config, write_config

runner = CliRunner()


@pytest.fixture
def private_site_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A working directory holding the internal private site's file and the tool config."""
    root = tmp_path / "private-site-workspace"
    root.mkdir()
    shutil.copy(FIXTURES / "private-sites" / "internal.yaml", root / "jaws.yaml")
    write_config(root, fixture_config(), sort_keys=False)
    monkeypatch.chdir(root)
    yield root


def _ran_no_terraform(log: Path) -> bool:
    return not log.exists() or log.read_text() == ""


def test_validate_reads_a_private_site_file_offline(
    private_site_workspace: Path, fake_terraform: Path
) -> None:
    result = runner.invoke(cli.app, ["validate"])
    assert result.exit_code == 0, result.output
    assert "project file ok: project internal, kind private-site" in result.output
    assert "bucket jaws-internal" in result.output
    assert "domain internal.example.com" in result.output
    # A private site has no stack: nothing is rendered and Terraform never runs.
    assert _ran_no_terraform(fake_terraform)


def test_validate_checks_the_file_against_the_hub_s_entry(
    private_site_workspace: Path, fake_terraform: Path
) -> None:
    jaws_yaml = private_site_workspace / "jaws.yaml"
    jaws_yaml.write_text(
        jaws_yaml.read_text().replace("example-owner/internal", "intruder/internal")
    )
    result = runner.invoke(cli.app, ["validate"])
    assert result.exit_code == 2, result.output
    assert "repository must be 'example-owner/internal'" in result.output
    assert _ran_no_terraform(fake_terraform)


@pytest.mark.parametrize(
    "command",
    [
        ["plan"],
        ["apply"],
        ["destroy", "--yes"],
        ["outputs"],
        ["release"],
        ["publish"],
        ["preview", "deploy", "--pr", "7"],
        ["task", "list"],
        ["bot", "status"],
    ],
    ids=lambda command: " ".join(command),
)
def test_a_stack_command_refuses_a_private_site(
    private_site_workspace: Path, fake_terraform: Path, command: list[str]
) -> None:
    result = runner.invoke(cli.app, command)
    assert result.exit_code == 2, result.output
    assert "internal is a private site: the foundation builds it" in result.output
    assert "`jaws private-site deploy`" in result.output
    assert _ran_no_terraform(fake_terraform)


def test_mirror_sync_refuses_a_private_site(private_site_workspace: Path) -> None:
    result = runner.invoke(cli.app, ["mirror", "sync"])
    assert result.exit_code == 2, result.output
    assert "internal is a private-site project, not a mirror" in result.output
