"""The CLI on a mirror project's file: validate, the two mirror commands, and the
stack commands, which refuse it."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from jaws import cli

runner = CliRunner()


def test_validate_reads_a_mirror_file_offline(mirror_workspace: Path, fake_terraform: Path) -> None:
    result = runner.invoke(cli.app, ["validate"])
    assert result.exit_code == 0, result.output
    assert "project file ok: project handbook, kind mirror" in result.output
    assert "bucket jaws-handbook-mirror" in result.output
    assert "documents/" in result.output
    # A mirror has no stack: nothing is rendered and Terraform never runs.
    assert not fake_terraform.exists() or fake_terraform.read_text() == ""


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
def test_a_stack_command_refuses_a_mirror_project(
    mirror_workspace: Path, fake_terraform: Path, command: list[str]
) -> None:
    result = runner.invoke(cli.app, command)
    assert result.exit_code == 2, result.output
    assert "handbook is a mirror project: it has no stack" in result.output
    assert "`jaws mirror plan`" in result.output
    assert not fake_terraform.exists() or fake_terraform.read_text() == ""
