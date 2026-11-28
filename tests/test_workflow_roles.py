"""Every workflow builds its roles from the tool's reading of its configuration (config/), or,
in a hub's run, from the platform's identity through `platform-role`.

No workflow reads the account or the organization itself: each role step runs
`jaws config env`, or `platform-role` builds the ARN from the identity the hub's caller
spells, and `jaws platform check` holds that identity to the configuration, so a role ARN can
never name an account the tool does not. The one exception is the public image job's
`vars.JAWS_PUBLISH_ROLE_ARN` (spec 6.8): the publishing role is in an account no
configuration names.

And no workflow cancels a run in progress (ruling 20): a plan holds its stack's state lock, and
a run cancelled mid-plan leaves the lock behind.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import yaml

from tests.conftest import REPO_ROOT

WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
ROLE_WORKFLOWS = (
    "bot-apply.yml",
    "ci.yml",
    "container-release.yml",
    "data-access.yml",
    "databricks-apply.yml",
    "remote-task.yml",
)


def _workflow(name: str) -> dict[Any, Any]:
    data: dict[Any, Any] = yaml.safe_load((WORKFLOWS_DIR / name).read_text())
    return data


def _run_steps(name: str) -> Iterator[tuple[str, dict[str, Any]]]:
    for job_name, job in _workflow(name)["jobs"].items():
        for step in job.get("steps", []):
            if "run" in step:
                yield job_name, step


def _role_steps(name: str) -> list[tuple[str, dict[str, Any]]]:
    """The steps that write a role ARN for configure-aws-credentials."""
    return [(job, step) for job, step in _run_steps(name) if ":role/" in step["run"]]


@pytest.mark.parametrize("name", sorted(p.name for p in WORKFLOWS_DIR.glob("*.yml")))
def test_no_workflow_reads_the_account_or_the_name_root_itself(name: str) -> None:
    for job, step in _run_steps(name):
        for key in (".aws.account_id", ".context.name_root", ".context.organization"):
            assert key not in step["run"], f"{name} job {job}: reads {key} with yq"


def test_the_credential_script_does_not_read_the_name_root_itself() -> None:
    script = (WORKFLOWS_DIR.parent.parent / "scripts" / "databricks-credentials.sh").read_text()
    assert ".context.name_root" not in script


@pytest.mark.parametrize("name", ROLE_WORKFLOWS)
def test_every_role_is_built_from_the_account_the_tool_resolves(name: str) -> None:
    steps = _role_steps(name)
    assert steps, f"{name} builds no role ARN: is it still a role workflow?"
    for job, step in steps:
        assert "config env" in step["run"], f"{name} job {job}: role not from `jaws config env`"
        assert step["run"].index("config env") < step["run"].index(":role/"), f"{name} job {job}"


@pytest.mark.parametrize("name", ROLE_WORKFLOWS)
def test_a_role_step_fails_when_the_tool_names_no_account(name: str) -> None:
    for job, step in _role_steps(name):
        assert "^[0-9]{12}$" in step["run"], f"{name} job {job}: account not checked"


@pytest.mark.parametrize("name", sorted(p.name for p in WORKFLOWS_DIR.glob("*.yml")))
def test_no_workflow_addresses_an_account_of_its_own(name: str) -> None:
    """One account: no workflow takes an account input or passes `--account`.

    A hub's `account-id` input of the site workflows is the platform's identity, which `jaws
    platform check` holds to the configuration; it is not a choice of account."""
    workflow = _workflow(name)
    inputs = (workflow[True] or {}).get("workflow_dispatch", {}) or {}
    assert "account" not in (inputs.get("inputs") or {}), name
    for job, step in _run_steps(name):
        assert "--account" not in step["run"], f"{name} job {job}"


def _cancelling(workflow: dict[Any, Any]) -> list[str]:
    """Where the workflow's `concurrency` can cancel a run in progress, at its top or in a job:
    any `cancel-in-progress` but an absent one or `false`. An expression may evaluate to true."""
    holders = {"the workflow": workflow, **(workflow.get("jobs") or {})}
    return [
        str(holder)
        for holder, node in holders.items()
        if isinstance(node, dict)
        and isinstance(node.get("concurrency"), dict)
        and node["concurrency"].get("cancel-in-progress", False) is not False
    ]


@pytest.mark.parametrize(
    "name", sorted(p.name for p in [*WORKFLOWS_DIR.glob("*.yml"), *WORKFLOWS_DIR.glob("*.yaml")])
)
def test_no_workflow_cancels_a_run_in_progress(name: str) -> None:
    """A plan takes its stack's state lock and frees it when it ends. A run cancelled mid-plan
    never gets there, so the lock stays, and every later plan or apply of that stack fails until
    the owner deletes it. So a newer event's run waits for the running one: GitHub keeps one
    pending run per group, and drops the older, which never started and holds no lock."""
    assert _cancelling(_workflow(name)) == [], f"{name} cancels a run in progress"


def test_the_check_for_cancelling_reads_the_top_and_every_job() -> None:
    planted: dict[str, dict[Any, Any]] = {
        "top": {"concurrency": {"group": "g", "cancel-in-progress": True}},
        "job": {
            "jobs": {"plan": {"concurrency": {"group": "g", "cancel-in-progress": "${{ x }}"}}}
        },
        "group-only": {"concurrency": "g", "jobs": {"plan": {"concurrency": "g"}}},
        "never": {"concurrency": {"group": "g", "cancel-in-progress": False}},
        "unset": {"concurrency": {"group": "g"}, "jobs": {"plan": {}}},
    }
    found = {name: _cancelling(workflow) for name, workflow in planted.items()}
    assert found == {
        "top": ["the workflow"],
        "job": ["plan"],
        "group-only": [],
        "never": [],
        "unset": [],
    }


#: The groups that hold a pull request's runs, and the sweeps, to one at a time.
KEPT_GROUPS = {
    "ci.yml": "ci-${{ github.event.pull_request.number }}",
    "data-access.yml": (
        "${{ github.event_name == 'pull_request' && format('data-access-pr-{0}', "
        "github.event.pull_request.number) || 'data-access-sweep' }}"
    ),
}


@pytest.mark.parametrize("name", sorted(KEPT_GROUPS))
def test_a_pull_request_s_next_run_waits_for_the_one_that_plans(name: str) -> None:
    """Each keeps its group, so a pull request's runs still go one at a time, and a sweep never
    shares a group with a pull request's plan; only the cancelling goes."""
    assert _workflow(name)["concurrency"] == {
        "group": KEPT_GROUPS[name],
        "cancel-in-progress": False,
    }
