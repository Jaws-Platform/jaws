"""docs/private-sites.md shows the samples the tests load, not drifted copies."""

from __future__ import annotations

import re
from typing import Any

import yaml

from jaws.settings import OnboardedProject
from jaws.site import site_config_from_text
from tests.conftest import FIXTURES, REPO_ROOT


def _yaml_blocks() -> list[Any]:
    text = (REPO_ROOT / "docs" / "private-sites.md").read_text()
    return [yaml.safe_load(b) for b in re.findall(r"^```yaml\n(.*?)^```$", text, re.M | re.S)]


def _entries(key: str) -> list[dict[str, Any]]:
    return [
        group["projects"][key]
        for b in _yaml_blocks()
        for group in (b.get("projects") or {}).values()
        if key in group["projects"]
    ]


def test_the_docs_project_file_is_the_fixture() -> None:
    fixture = yaml.safe_load((FIXTURES / "private-sites" / "internal.yaml").read_text())
    assert [b for b in _yaml_blocks() if b.get("project") == "internal"] == [fixture]
    assert site_config_from_text(yaml.safe_dump(fixture), "docs/private-sites.md").kind == (
        "private-site"
    )


def test_the_docs_hub_entry_is_a_private_site_s() -> None:
    (raw,) = _entries("internal")
    entry = OnboardedProject.model_validate({**raw, "repository_id": "1"})
    assert entry.type == "private-site"
    assert entry.sign_in is not None and entry.sign_in.users == ("owner-one",)


def test_the_docs_mirror_entry_has_readers() -> None:
    (raw,) = [b["handbook"] for b in _yaml_blocks() if "handbook" in b]
    entry = OnboardedProject.model_validate({**raw, "repository_id": "1"})
    assert entry.type == "mirror"
    assert entry.mirror is not None and set(entry.mirror.readers) == {"internal"}


def test_the_docs_workflow_calls_the_hub_at_live_with_the_grants_the_job_needs() -> None:
    callers = [
        job for b in _yaml_blocks() for job in (b.get("jobs") or {}).values() if "uses" in job
    ]
    assert len(callers) == 1
    assert callers[0]["uses"].endswith("/private-site-deploy.yml@live")
    assert callers[0]["permissions"] == {"contents": "read", "id-token": "write"}


def test_the_docs_say_the_first_site_follows_the_upgrade() -> None:
    text = (REPO_ROOT / "docs" / "private-sites.md").read_text()
    assert "later hub release than the upgrade, never in the" in text
