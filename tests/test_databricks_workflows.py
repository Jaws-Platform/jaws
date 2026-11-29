"""No workflow exports a Databricks secret. `needs_yq` marks the tests that run yq and jq,
as the runners have them."""

from __future__ import annotations

import shutil

import pytest

from tests.conftest import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"

needs_yq = pytest.mark.skipif(
    shutil.which("yq") is None or shutil.which("jq") is None, reason="yq and jq are on runners"
)


def test_no_workflow_exports_a_databricks_secret() -> None:
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for line in path.read_text().splitlines():
            if "GITHUB_ENV" in line:
                assert "DATABRICKS" not in line and "SECRET" not in line.upper(), path.name
    assert not (REPO_ROOT / ".github" / "actions" / "databricks-credentials").exists()
