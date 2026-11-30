"""The monitoring stack is checked here, and a hub plans and applies it.

CI validates, tests and lints monitoring/ against mock providers, without
credentials, and its check for it is required. A hub's pull requests plan
monitoring/ and its release applies it (docs/platform-workflows.md).
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from tests.conftest import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"


def _jobs(name: str) -> dict[str, Any]:
    jobs: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]
    return jobs


def _uses(step: dict[str, Any], action: str) -> bool:
    return str(step.get("uses", "")).startswith(action)


def test_ci_validates_tests_and_lints_the_root_without_credentials() -> None:
    jobs = _jobs("ci.yml")
    for root in ("monitoring",):
        job = jobs[f"{root}-stack"]
        assert job["defaults"]["run"]["working-directory"] == root
        assert job["permissions"] == {"contents": "read"}
        init = next(s for s in job["steps"] if _uses(s, "./.github/actions/terraform-init"))
        assert init["with"] == {"args": "-backend=false", "working-directory": root}
        runs = [str(s.get("run", "")) for s in job["steps"]]
        assert any("terraform validate" in r for r in runs), root
        assert any("terraform test" in r for r in runs), root
        assert any("tflint --config" in r for r in runs), root
        for step in job["steps"]:
            assert not _uses(step, "aws-actions/configure-aws-credentials"), root
            assert not re.search(r"terraform (plan|apply|destroy)", str(step.get("run", ""))), root


def test_the_monitoring_check_is_required() -> None:
    """A pull request that breaks monitoring/ can't merge: its CI job is a required
    check, under its exact job name."""
    script = (REPO_ROOT / "scripts" / "apply-repo-settings.sh").read_text()
    required = set(re.findall(r'\{ "context": "([^"]+)" \}', script))
    ci = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text())
    names = {job.get("name") for job in ci["jobs"].values()}
    for check in ("Monitoring stack validate, tflint, test",):
        assert check in names, f"no ci.yml job is named {check!r}"
        assert check in required, f"{check!r} is not a required check"
