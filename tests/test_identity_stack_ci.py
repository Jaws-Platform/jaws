"""The identity stack (identity/) is checked here, and only the owner's shell applies it.

CI validates, tests and lints identity/ against a mocked provider, without
credentials, and its check is required, so a pull request that breaks it can't
merge. No job plans or applies it: `jaws identity plan|apply` does, from the
owner's shell, with the management account's credentials.
"""

from __future__ import annotations

import re

from tests.workflow_steps import job, required_checks, uses

ROOT = "identity"
CHECK = "Identity stack validate, tflint, test"


def test_its_ci_check_is_required() -> None:
    assert job("ci.yml", f"{ROOT}-stack")["name"] == CHECK
    assert CHECK in required_checks()


def test_ci_validates_tests_and_lints_it_without_credentials() -> None:
    found = job("ci.yml", f"{ROOT}-stack")
    assert found["defaults"]["run"]["working-directory"] == ROOT
    assert found["permissions"] == {"contents": "read"}
    init = uses(found, "./.github/actions/terraform-init")
    assert init["with"] == {"args": "-backend=false", "working-directory": ROOT}
    runs = [str(step.get("run", "")) for step in found["steps"]]
    assert any("terraform validate" in run for run in runs)
    assert any("terraform test" in run for run in runs)
    assert any("tflint --config" in run for run in runs)
    for step in found["steps"]:
        assert "configure-aws-credentials" not in str(step.get("uses", ""))
        assert not re.search(r"terraform (plan|apply|destroy)", str(step.get("run", "")))
        assert not any(name.startswith("TF_VAR_") for name in step.get("env", {}))
