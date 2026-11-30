"""The composite action runs one jaws command in a given image.

A job passes `image`, the build of a platform's image it resolved and pulled with
`platform-image`, and that build's labels. The action runs that build by its ID with the job's
own credentials: it assumes no role, logs in nowhere, reads no `config/` and pulls nothing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.conftest import REPO_ROOT
from tests.test_github import HUB_COMMIT, HUB_SOURCE
from tests.workflow_steps import run_action_step

ACTION_DIR = REPO_ROOT / ".github" / "actions" / "jaws"
#: A build of a platform's image, by the ID the runner reports.
IMAGE_ID = "sha256:" + "c" * 64
#: Stands in for docker: logs each call.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
"""


def _action() -> dict[str, Any]:
    action: dict[str, Any] = yaml.safe_load((ACTION_DIR / "action.yml").read_text())
    return action


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _action()["runs"]["steps"]
    return steps


def _step(step_id: str) -> dict[str, Any]:
    matches = [s for s in _steps() if s.get("id") == step_id]
    assert len(matches) == 1, f"the action has no single step with id {step_id}"
    return matches[0]


def test_the_jaws_action_runs_only_a_given_image() -> None:
    assert set(_action()["inputs"]) == {
        "command",
        "image",
        "platform-commit",
        "platform-source",
        "github-token",
        "debug",
        "head-sha",
    }
    assert _action()["inputs"]["image"]["required"] is True
    assert "default" not in _action()["inputs"]["image"]
    assert [s.get("id") for s in _steps()] == ["check", "run"]
    for step in _steps():
        uses = str(step.get("uses", ""))
        assert "configure-aws-credentials" not in uses and "amazon-ecr-login" not in uses
    text = (ACTION_DIR / "action.yml").read_text()
    assert "IMAGE_TAG" not in text and "/config" not in text


def run_command(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the action's `run` step for `plan` with a stand-in docker; the result and the docker
    calls."""
    log = tmp_path / "docker.log"
    log.write_text("")
    summary = tmp_path / "summary.md"
    summary.write_text("")
    result, _ = run_action_step(
        "jaws",
        "run",
        cwd=tmp_path,
        env={
            "IMAGE": IMAGE_ID,
            "COMMAND": "plan",
            "DEBUG": "false",
            "ACTIONS_STEP_DEBUG": "",
            "JAWS_PLATFORM_COMMIT": "",
            "JAWS_PLATFORM_SOURCE": "",
            "GH_TOKEN": "",
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_STEP_SUMMARY": str(summary),
            "FAKE_LOG": str(log),
            **env,
        },
        fakes={"docker": FAKE_DOCKER},
    )
    return result, log.read_text().splitlines()


@pytest.mark.parametrize(
    ("image", "error"),
    [
        ("", "::error::the jaws action needs an image"),
        (IMAGE_ID, None),
        ("some-name:latest", "::error::image "),
    ],
    ids=["none", "an-image", "an-image-by-name"],
)
def test_the_action_needs_an_image_by_its_id(tmp_path: Path, image: str, error: str | None) -> None:
    """An image is run by its ID, never by a name: Docker would fetch whatever a name
    names."""
    assert _step("check")["env"] == {"IMAGE": "${{ inputs.image }}"}
    result, output = run_action_step("jaws", "check", cwd=tmp_path, env={"IMAGE": image})
    if error is None:
        assert result.returncode == 0, result.stdout + result.stderr
        assert "::error::" not in result.stdout
    else:
        assert result.returncode != 0
        assert [line for line in result.stdout.splitlines() if line.startswith(error)], (
            result.stdout
        )
    assert output == ""


def test_a_given_image_runs_with_the_platform_s_commit(tmp_path: Path) -> None:
    """A job passes the build it pulled, with the platform commit from that build's labels:
    the action runs the build by its ID, pulls nothing, and gives the CLI the commit its
    comments' footer names, and the token it reads project files with."""
    inputs = _action()["inputs"]
    for name in ("platform-commit", "platform-source", "github-token"):
        assert inputs[name]["required"] is False and inputs[name]["default"] == "", name
    env = _step("run")["env"]
    assert env["IMAGE"] == "${{ inputs.image }}"
    assert env["JAWS_PLATFORM_COMMIT"] == "${{ inputs.platform-commit }}"
    assert env["JAWS_PLATFORM_SOURCE"] == "${{ inputs.platform-source }}"
    assert env["GH_TOKEN"] == "${{ inputs.github-token }}"

    result, calls = run_command(
        tmp_path,
        JAWS_PLATFORM_COMMIT=HUB_COMMIT,
        JAWS_PLATFORM_SOURCE=HUB_SOURCE,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(calls) == 1, f"one docker run and no pull: {calls}"
    run = calls[0]
    assert run.startswith("docker run ") and run.endswith(f" {IMAGE_ID} plan")
    assert " --pull never " in run, "nor an implicit one"
    for name in ("JAWS_PLATFORM_COMMIT", "JAWS_PLATFORM_SOURCE", "GH_TOKEN"):
        assert f" --env {name} " in run, name
