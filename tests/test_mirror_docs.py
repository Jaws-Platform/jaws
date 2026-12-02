"""docs/mirrors.md shows the samples the tests load, not drifted copies."""

from __future__ import annotations

import re
from typing import Any

import yaml

from jaws.settings import OnboardedProject
from jaws.site import site_config_from_text
from tests.conftest import FIXTURES, REPO_ROOT


def _yaml_blocks() -> list[Any]:
    text = (REPO_ROOT / "docs" / "mirrors.md").read_text()
    return [yaml.safe_load(b) for b in re.findall(r"^```yaml\n(.*?)^```$", text, re.M | re.S)]


def test_the_docs_project_file_is_the_fixture() -> None:
    fixture = yaml.safe_load((FIXTURES / "mirrors" / "handbook.yaml").read_text())
    assert [b for b in _yaml_blocks() if b.get("project") == "handbook"] == [fixture]
    assert site_config_from_text(yaml.safe_dump(fixture), "docs/mirrors.md").kind == "mirror"


def test_the_docs_hub_entry_is_a_mirror_s() -> None:
    entries = [
        group["projects"]["handbook"]
        for b in _yaml_blocks()
        for group in (b.get("projects") or {}).values()
    ]
    assert len(entries) == 1
    entry = OnboardedProject.model_validate({**entries[0], "repository_id": "1"})
    assert entry.type == "mirror"
    assert entry.mirror is None, "the sample keeps every version: its mirror block is a comment"


def test_the_docs_workflows_call_the_hub_at_live_with_the_grants_the_jobs_need() -> None:
    callers = {
        job["uses"].rsplit("/", 1)[-1]: job
        for b in _yaml_blocks()
        for job in (b.get("jobs") or {}).values()
    }
    assert set(callers) == {"mirror-plan.yml@live", "mirror-sync.yml@live"}
    assert callers["mirror-plan.yml@live"]["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "pull-requests": "write",
    }
    assert callers["mirror-sync.yml@live"]["permissions"] == {
        "contents": "read",
        "id-token": "write",
    }


def test_the_docs_readers_load_as_a_mirror_s_readers() -> None:
    sections = [b["mirror"] for b in _yaml_blocks() if "mirror" in b and "project" not in b]
    assert sections, "docs/mirrors.md shows a readers sample"
    entry = OnboardedProject.model_validate(
        {
            "description": "d",
            "type": "mirror",
            "repository": "handbook",
            "repository_id": "1",
            "mirror": sections[0],
        }
    )
    assert entry.mirror is not None and "internal" in entry.mirror.readers
