"""The repository is `Jaws-Platform/jaws`, and its workflows say so.

A reusable workflow runs in the consumer's repository and checks this one out
beside it, at the workflow's own commit. That checkout names the repository
and a directory; both are checked here, because a wrong name only fails in a
consumer's run, never in this repository's own CI.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import yaml

from tests.conftest import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"
REPOSITORY = "Jaws-Platform/jaws"
#: Where a reusable workflow checks the tool out, in the consumer's workspace.
#: Not `.jaws`: that is the artifacts directory the tool writes there.
TOOL_DIR = ".jaws-tool"


def _steps() -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted(WORKFLOWS.glob("*.yml")):
        data: dict[Any, Any] = yaml.safe_load(path.read_text())
        for job in data["jobs"].values():
            for step in job.get("steps", []):
                yield path.name, step


def _self_checkouts() -> list[tuple[str, dict[str, Any]]]:
    """Checkouts of a repository named literally (an expression names a consumer's)."""
    return [
        (name, step)
        for name, step in _steps()
        if str(step.get("uses", "")).startswith("actions/checkout")
        and "repository" in step.get("with", {})
        and "${{" not in step["with"]["repository"]
    ]


def test_every_literal_checkout_is_of_this_repository_under_its_name() -> None:
    checkouts = _self_checkouts()
    assert len(checkouts) >= 5, "the reusable workflows check the tool out"
    for name, step in checkouts:
        assert step["with"]["repository"] == REPOSITORY, name
        assert step["with"]["path"] == TOOL_DIR, name
        assert step["with"]["ref"] == "${{ job.workflow_sha }}", name


#: How a step reaches the tool's checkout: the step's field, the directory's pattern, and
#: how many references of that kind the workflows hold today. A count below it means the
#: pattern stopped matching, not that every step is right. `./.github/actions/` (ci.yml's
#: own) is this repository's checkout, not the tool's, so it is not matched.
TOOL_REFERENCES: dict[str, tuple[str, re.Pattern[str], int]] = {
    "uses": ("uses", re.compile(r"^\./([^/]+)/\.github/actions/"), 60),
    "git -C": ("run", re.compile(r"git -C (\S+)"), 21),
    "--project": ("run", re.compile(r"--project (\S+)"), 3),
}


def _tool_directories(step: dict[str, Any]) -> dict[str, list[str]]:
    """The directories a step names for the tool's checkout, by kind of reference."""
    return {
        kind: pattern.findall(str(step.get(field, "")))
        for kind, (field, pattern, _) in TOOL_REFERENCES.items()
    }


def test_every_step_reaches_the_tool_at_the_tool_directory() -> None:
    """The tool's actions, its git checks and its `uv` runs all name `TOOL_DIR`, never another."""
    reached = dict.fromkeys(TOOL_REFERENCES, 0)
    for name, step in _steps():
        for kind, directories in _tool_directories(step).items():
            for directory in directories:
                assert directory == TOOL_DIR, f"{name}: {step.get('name')}: {kind}"
                reached[kind] += 1
    for kind, (_, _, today) in TOOL_REFERENCES.items():
        assert reached[kind] >= today, f"{kind}: {reached[kind]} references, {today} expected"


def test_the_tool_directory_is_not_the_artifacts_directory() -> None:
    from jaws.log import ARTIFACTS_DIR

    assert str(ARTIFACTS_DIR) != TOOL_DIR
    for name, step in _steps():
        uses = str(step.get("uses", ""))
        if uses.startswith("./") and "/.github/actions/jaws" in uses:
            assert uses == f"./{TOOL_DIR}/.github/actions/jaws", name
