"""A hub plans and applies the foundation (docs/platform-workflows.md), and `jaws`'s own
workflows take no plan or apply role from a repository variable.
"""

from __future__ import annotations

import pytest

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
