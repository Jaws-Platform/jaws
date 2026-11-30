"""The mirror workflows: a pull request plans, and only the default branch's head syncs.

Both run in the calling repository with its own token, which is what lets a private
repository be a mirror project: no hub run ever reads it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jaws import access
from jaws.platform import CHECK_PREFIX_WORKFLOWS, IDENTITY_WORKFLOWS, check_hub
from jaws.settings import Settings
from tests.test_platform_check import DIGEST, _settings
from tests.workflow_steps import WORKFLOWS, job, run_action_step, run_step, workflow_document

PLAN, SYNC = "mirror-plan.yml", "mirror-sync.yml"
JOBS = [(PLAN, "plan"), (SYNC, "sync")]
IDENTITY = ("platform-image", "account-id", "name-root")
ROLE_ACTION = "./.jaws-tool/.github/actions/platform-role"
IMAGE_ACTION = "./.jaws-tool/.github/actions/platform-image"
JAWS_ACTION = "./.jaws-tool/.github/actions/jaws"
CREDENTIALS = "aws-actions/configure-aws-credentials@v6"
SHA = "0123456789abcdef0123456789abcdef01234567"
NEWER = "fedcba9876543210fedcba9876543210fedcba98"


def _steps(workflow: str, name: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = job(workflow, name)["steps"]
    return steps


def _position(workflow: str, name: str, **match: str) -> int:
    """The index of the job's one step whose `match` key has (or starts with) its value."""
    ((key, value),) = match.items()
    found = [
        i for i, s in enumerate(_steps(workflow, name)) if str(s.get(key, "")).startswith(value)
    ]
    assert len(found) == 1, f"{workflow}: expected one step with {key} {value}, found {found}"
    return found[0]


def _inputs(workflow: str) -> dict[str, Any]:
    found: dict[str, Any] = workflow_document(workflow)[True]["workflow_call"]["inputs"]
    return found


# -- the shape ---------------------------------------------------------------------


@pytest.mark.parametrize("workflow", [PLAN, SYNC])
def test_each_is_called_and_holds_no_permission_of_its_own(workflow: str) -> None:
    document = workflow_document(workflow)
    assert list(document[True]) == ["workflow_call"]
    assert document["permissions"] == {}
    assert "concurrency" not in document, "a group belongs on the job, never on a caller's path"


def test_each_job_is_granted_what_it_needs_and_no_more() -> None:
    assert job(PLAN, "plan")["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "pull-requests": "write",
    }
    assert job(SYNC, "sync")["permissions"] == {"contents": "read", "id-token": "write"}


@pytest.mark.parametrize("workflow", [PLAN, SYNC])
def test_each_takes_the_platform_s_identity_and_a_check_prefix(workflow: str) -> None:
    inputs = _inputs(workflow)
    for name in IDENTITY:
        assert inputs[name]["required"] is True
        assert "default" not in inputs[name]
    assert inputs["check-prefix"]["default"] == "jaws"
    assert inputs["debug"]["default"] is False


def test_only_the_plan_takes_the_comments_app() -> None:
    assert "app-client-id" in _inputs(PLAN)
    assert "app-private-key" in workflow_document(PLAN)[True]["workflow_call"]["secrets"]
    assert "app-client-id" not in _inputs(SYNC)
    assert "secrets" not in workflow_document(SYNC)[True]["workflow_call"]


def test_the_check_names_take_the_prefix() -> None:
    assert job(PLAN, "plan")["name"] == "${{ inputs.check-prefix }} mirror plan"
    assert job(SYNC, "sync")["name"] == "${{ inputs.check-prefix }} mirror sync"


# -- the steps, in order -------------------------------------------------------------


@pytest.mark.parametrize(("workflow", "name"), JOBS)
def test_the_calling_repository_is_checked_out_with_the_job_s_own_token(
    workflow: str, name: str
) -> None:
    first = _steps(workflow, name)[0]
    assert first["uses"] == "actions/checkout@v7"
    given = first.get("with", {})
    assert "repository" not in given and "token" not in given and "ref" not in given, (
        "the default checkout: the caller's repository, at the event's commit, with the "
        "caller's token, which is what reads a private repository"
    )


@pytest.mark.parametrize(("workflow", "name", "role", "command"), [
    (PLAN, "plan", "plan", "mirror plan"),
    (SYNC, "sync", "sync", "mirror sync"),
])  # fmt: skip
def test_the_steps_come_in_order(workflow: str, name: str, role: str, command: str) -> None:
    steps = _steps(workflow, name)
    event = _position(workflow, name, id="event")
    role_step = _position(workflow, name, uses=ROLE_ACTION)
    assume = _position(workflow, name, uses=CREDENTIALS)
    image = _position(workflow, name, uses=IMAGE_ACTION)
    run = _position(workflow, name, uses=JAWS_ACTION)
    assert 0 < event < role_step < assume < image < run
    assert steps[role_step]["with"]["role"] == role
    for key in IDENTITY:
        assert steps[role_step]["with"][key] == "${{ inputs." + key + " }}"
    assert steps[assume]["with"]["role-to-assume"] == "${{ steps.role.outputs.arn }}"
    assert steps[run]["with"]["command"] == command
    assert steps[run]["with"]["image"] == "${{ steps.image.outputs.image-id }}"


@pytest.mark.parametrize(("workflow", "name"), JOBS)
def test_a_role_that_cannot_be_assumed_fails_the_run(workflow: str, name: str) -> None:
    assume = _steps(workflow, name)[_position(workflow, name, uses=CREDENTIALS)]
    assert "continue-on-error" not in assume, (
        "a sync that skipped would leave every push green while the bucket stopped following git"
    )


# -- the events ----------------------------------------------------------------------


def _event(workflow: str, name: str, tmp_path: Path, **env: str) -> tuple[int, str]:
    result, _ = run_step(workflow, name, "event", cwd=tmp_path, env=env)
    return result.returncode, result.stdout + result.stderr


def test_the_plan_runs_for_a_pull_request_only(tmp_path: Path) -> None:
    assert _event(PLAN, "plan", tmp_path, EVENT_NAME="pull_request")[0] == 0
    for event in ("push", "pull_request_target", "workflow_dispatch", "schedule"):
        code, output = _event(PLAN, "plan", tmp_path, EVENT_NAME=event)
        assert code == 1, event
        assert "pull_request" in output


def test_the_sync_runs_for_a_push_to_the_default_branch_only(tmp_path: Path) -> None:
    main = {"EVENT_NAME": "push", "REF": "refs/heads/main", "DEFAULT_BRANCH": "main"}
    assert _event(SYNC, "sync", tmp_path, **main)[0] == 0
    refused = [
        {**main, "EVENT_NAME": "pull_request"},
        {**main, "EVENT_NAME": "workflow_dispatch"},
        {**main, "EVENT_NAME": "pull_request_target"},
        {**main, "REF": "refs/heads/feature"},
        {**main, "REF": "refs/tags/v1.0.0"},
        {**main, "DEFAULT_BRANCH": "trunk"},
        {**main, "DEFAULT_BRANCH": ""},
    ]
    for env in refused:
        code, output = _event(SYNC, "sync", tmp_path, **env)
        assert code == 1, env
        assert "default branch" in output


def test_the_events_are_read_from_the_context_never_spelled_into_the_script() -> None:
    for workflow, name in JOBS:
        step = _steps(workflow, name)[_position(workflow, name, id="event")]
        assert "${{" not in step["run"], "an expression in a script is an injection"
        assert step["env"]["EVENT_NAME"] == "${{ github.event_name }}"
    sync = _steps(SYNC, "sync")[_position(SYNC, "sync", id="event")]
    assert sync["env"]["REF"] == "${{ github.ref }}"
    assert sync["env"]["DEFAULT_BRANCH"] == "${{ github.event.repository.default_branch }}"


# -- only the head of the default branch syncs ---------------------------------------

FAKE_GH = """#!/usr/bin/env bash
echo "$@" >> "$FAKE_LOG"
if [[ -n "${FAKE_GH_FAILS:-}" ]]; then echo "HTTP 500" >&2; exit 1; fi
echo "$FAKE_HEAD"
"""


def _head(tmp_path: Path, head: str, **extra: str) -> tuple[int, str, str]:
    log = tmp_path / "gh.log"
    log.write_text("")
    env = {
        "GH_TOKEN": "t",
        "REPOSITORY": "example-owner/handbook",
        "DEFAULT_BRANCH": "main",
        "SHA": SHA,
        "FAKE_HEAD": head,
        "FAKE_LOG": str(log),
        **extra,
    }
    result, output = run_step(SYNC, "sync", "head", cwd=tmp_path, env=env, fakes={"gh": FAKE_GH})
    return result.returncode, output, result.stdout + result.stderr


def test_the_head_of_the_default_branch_syncs(tmp_path: Path) -> None:
    code, output, _ = _head(tmp_path, SHA)
    assert code == 0
    assert output == "stale=false\n"
    assert "repos/example-owner/handbook/commits/heads/main" in (tmp_path / "gh.log").read_text(), (
        "by its full ref: a tag named main must never answer for the branch"
    )


def test_a_run_behind_the_head_stops_as_a_success_with_a_notice(tmp_path: Path) -> None:
    code, output, text = _head(tmp_path, NEWER)
    assert code == 0, "the newer commit's own run syncs: this one has nothing to fail for"
    assert output == "stale=true\n"
    assert "::notice" in text and NEWER in text


def test_a_head_that_cannot_be_read_fails_the_run(tmp_path: Path) -> None:
    code, output, text = _head(tmp_path, "", FAKE_GH_FAILS="1")
    assert code == 1
    assert "stale" not in output
    assert "::error" in text


def test_nothing_reaches_aws_once_a_run_is_stale() -> None:
    steps = _steps(SYNC, "sync")
    head = _position(SYNC, "sync", id="head")
    assert head < _position(SYNC, "sync", uses=ROLE_ACTION)
    for step in steps[head + 1 :]:
        if step.get("uses", "").startswith("actions/upload-artifact"):
            continue
        assert "steps.head.outputs.stale != 'true'" in str(step.get("if", "")), step.get("name")


def test_one_sync_runs_at_a_time_and_none_is_cancelled() -> None:
    assert job(SYNC, "sync")["concurrency"] == {
        "group": "mirror-sync",
        "cancel-in-progress": False,
    }
    assert "concurrency" not in job(PLAN, "plan")


# -- the comment ----------------------------------------------------------------------


def test_the_plan_posts_one_sticky_comment_even_when_it_fails() -> None:
    steps = _steps(PLAN, "plan")
    comment = steps[_position(PLAN, "plan", uses="marocchino/sticky-pull-request-comment")]
    assert comment["with"]["header"] == "mirror-plan"
    assert comment["with"]["path"] == ".jaws/mirror-plan-comment.md"
    assert comment["if"].startswith("always()")
    assert comment["with"]["GITHUB_TOKEN"] == "${{ steps.app-token.outputs.token || github.token }}"
    token = steps[_position(PLAN, "plan", id="app-token")]
    assert token["continue-on-error"] is True, "a misconfigured App falls back to github-actions"
    assert "inputs.app-client-id != ''" in token["if"]


def test_the_sync_posts_no_comment() -> None:
    assert not [
        s for s in _steps(SYNC, "sync") if "sticky-pull-request-comment" in s.get("uses", "")
    ]


# -- the role action, and a hub's callers ------------------------------------------------


def test_platform_role_builds_the_sync_role(tmp_path: Path) -> None:
    env = {
        "PLATFORM_IMAGE": "jaws-platform",
        "ACCOUNT_ID": "123456789012",
        "NAME_ROOT": "jaws",
        "ROLE": "sync",
        "PROJECT": "handbook",
        "PROJECT_FILE": "jaws.yaml",
        "ROLE_ARN": "",
    }
    result, output = run_action_step("platform-role", "arn", cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.splitlines() == ["arn=arn:aws:iam::123456789012:role/jaws-handbook-ci-sync"]


def test_a_hub_s_mirror_callers_are_held_to_the_identity_and_the_prefix() -> None:
    assert {PLAN, SYNC} <= IDENTITY_WORKFLOWS
    assert {PLAN, SYNC} <= CHECK_PREFIX_WORKFLOWS


@pytest.mark.parametrize("workflow", [PLAN, SYNC])
def test_a_mirror_caller_without_its_identity_fails_the_hub_s_check(
    tmp_path: Path, workflow: str
) -> None:
    (tmp_path / "Dockerfile").write_text(
        f"FROM public.ecr.aws/example-alias/jaws:v0.81.0@{DIGEST}\nRUN true\n"
    )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    caller = (
        "on: {workflow_call: {}}\njobs:\n  mirror:\n"
        f"    uses: Jaws-Platform/jaws/.github/workflows/{workflow}@v0.81.0\n"
        '    with:\n      platform-image: jaws-platform\n      account-id: "222222222222"\n'
        "      name-root: jaws\n"
    )
    (workflows / workflow).write_text(caller)
    found = check_hub(tmp_path, _settings(), "0.81.0", "Example-Hub/platform")
    assert [(p.path, p.message) for p in found] == [
        (
            f".github/workflows/{workflow}",
            f"job mirror calls {workflow} without check-prefix: "
            "it would run as one of Jaws's own projects, not this platform's",
        )
    ]
    (workflows / workflow).write_text(caller + "      check-prefix: jaws\n")
    assert check_hub(tmp_path, _settings(), "0.81.0", "Example-Hub/platform") == []


# -- what the hub never does ---------------------------------------------------------------


def test_the_hub_s_project_plans_leave_mirrors_out() -> None:
    text = (WORKFLOWS / "platform-ci.yml").read_text()
    assert "config projects site bot research databricks)" in text
    assert "config projects" in text and "mirror" not in text


def test_the_hub_s_applies_never_look_a_mirror_up() -> None:
    bot = (WORKFLOWS / "platform-bot-apply.yml").read_text()
    databricks = (WORKFLOWS / "platform-databricks-apply.yml").read_text()
    assert "config projects bot research)" in bot and "mirror" not in bot
    assert "config projects databricks)" in databricks and "mirror" not in databricks


def test_the_data_access_render_reads_no_mirror_project_s_file(settings: Settings) -> None:
    mirrors = {key for key, project in settings.projects.items() if project.type == "mirror"}
    assert mirrors == {"handbook", "field-notes"}
    assert "mirror" not in access.REGISTERED_TYPES
    assert not mirrors & set(access.project_repositories(settings))
