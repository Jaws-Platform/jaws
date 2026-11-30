"""A hub plans and applies the foundation (docs/platform-workflows.md), and `jaws`'s own
workflows take no plan or apply role from a repository variable.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from tests.conftest import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"


@pytest.mark.parametrize("name", ["ci.yml", "release-please.yml"])
def test_the_tools_own_workflows_take_no_plan_or_apply_role_from_a_repository_variable(
    name: str,
) -> None:
    """(The site workflows document a site repository's own variables of these names. The
    one role the tool's workflows take from a variable is the public image job's
    `vars.JAWS_PUBLISH_ROLE_ARN`, spec 6.8.)"""
    text = (WORKFLOWS / name).read_text()
    assert "vars.AWS_PLAN_ROLE_ARN" not in text and "vars.AWS_APPLY_ROLE_ARN" not in text


def test_every_tflint_run_over_a_root_that_declares_a_configuration_path_sets_the_fixture() -> None:
    """A root that refuses to run without a configuration can't be linted without one.

    tflint evaluates the root's variable validation, so each CI step that lints a root
    declaring `config_path` (or a directory holding one, with --recursive) points it at
    the neutral platform fixture.
    """
    roots = {
        p.parent.relative_to(REPO_ROOT)
        for p in REPO_ROOT.glob("*/*.tf")
        if 'variable "config_path"' in p.read_text()
    }
    assert roots, "no root declares config_path"
    jobs = yaml.safe_load((WORKFLOWS / "ci.yml").read_text())["jobs"]
    checked = 0
    for job_id, job in jobs.items():
        base = Path(job.get("defaults", {}).get("run", {}).get("working-directory", "."))
        for step in job["steps"]:
            if "tflint " not in str(step.get("run", "")):
                continue
            where = Path(step.get("working-directory", base))
            recursive = "--recursive" in step["run"]
            covers = [r for r in roots if r == where or (recursive and where in (r, *r.parents))]
            if not covers:
                continue
            checked += 1
            env = step.get("env", {})
            assert str(env.get("TF_VAR_config_path", "")) == (
                "${{ github.workspace }}/tests/fixtures/platform"
            ), f"{job_id}: tflint over {sorted(map(str, covers))} sets no config_path fixture"
            if any(
                'variable "datasets_path"' in (REPO_ROOT / r / f).read_text()
                for r in covers
                for f in os.listdir(REPO_ROOT / r)
                if f.endswith(".tf")
            ):
                assert str(env.get("TF_VAR_datasets_path", "")) == (
                    "${{ github.workspace }}/tests/fixtures/datasets"
                ), f"{job_id}: tflint sets no TF_VAR_datasets_path fixture"
    assert checked, "no tflint step covers a root that declares config_path"
