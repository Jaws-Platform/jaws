"""`site-release-please.yml`: the release bot's keys reach only a run on the site's main."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW = (
    Path(__file__).resolve().parent.parent / ".github" / "workflows" / "site-release-please.yml"
)


def test_release_please_runs_in_the_release_environment() -> None:
    """The keys are secrets of the site's `release` environment, which deploys from main only, so
    no branch or pull request workflow of the site can read them."""
    parsed: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text())
    environment = parsed["jobs"]["release-please"].get("environment")
    name = environment.get("name") if isinstance(environment, dict) else environment
    if name != "release":
        pytest.fail(
            "site-release-please's job doesn't run in the release environment", pytrace=False
        )
