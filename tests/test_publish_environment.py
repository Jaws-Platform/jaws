"""The `publish` environment's deploy gate, as scripts/apply-repo-settings.sh writes it."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_the_publish_environment_waits_for_the_owner() -> None:
    """Every job that names `publish` waits for the owner's click: the owner who runs the script is
    its required reviewer, may approve their own deployments, and publishes from `main` only. It is
    the deploy gate of the label-driven Claude tasks (JWall-Engineering/ai-automation, plan 03)."""
    script = (REPO_ROOT / "scripts" / "apply-repo-settings.sh").read_text()
    matched = re.search(
        r'environments/publish" --input - >/dev/null <<JSON\n(.*?)\nJSON\n', script, re.DOTALL
    )
    if matched is None:
        pytest.fail("apply-repo-settings.sh doesn't PUT the publish environment", pytrace=False)
    body = matched.group(1)
    for needed in (
        '"reviewers": [{ "type": "User", "id": ${owner_id} }]',
        '"prevent_self_review": false',
        '"custom_branch_policies": true',
    ):
        if needed not in body:
            pytest.fail(f"the publish environment's body lacks {needed}", pytrace=False)
    if 'owner_id="$(gh api user --jq .id)"' not in script:
        pytest.fail("apply-repo-settings.sh doesn't look up the owner's id", pytrace=False)
    if "environments/publish/deployment-branch-policies" not in script:
        pytest.fail("apply-repo-settings.sh doesn't keep publish to main", pytrace=False)
