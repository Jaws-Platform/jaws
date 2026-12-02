"""The private-site deploy workflow: only the head of the default branch deploys.

It runs in the calling repository with its own token, so a private repository can be a
private site's project: no hub run ever reads it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jaws import access
from jaws.platform import CHECK_PREFIX_WORKFLOWS, IDENTITY_WORKFLOWS, check_hub
from jaws.settings import Settings
from tests.test_platform_check import DIGEST, _settings
from tests.workflow_steps import WORKFLOWS, job, run_action_step, run_step, workflow_document

DEPLOY, SYNC = "private-site-deploy.yml", "mirror-sync.yml"
IDENTITY = ("platform-image", "account-id", "name-root")
ROLE_ACTION = "./.jaws-tool/.github/actions/platform-role"
IMAGE_ACTION = "./.jaws-tool/.github/actions/platform-image"
JAWS_ACTION = "./.jaws-tool/.github/actions/jaws"
CREDENTIALS = "aws-actions/configure-aws-credentials@v6"
DOWNLOAD = "actions/download-artifact@v8"
NOT_STALE = "steps.head.outputs.stale != 'true'"


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = job(DEPLOY, "deploy")["steps"]
    return steps


def _position(**match: str) -> int:
    ((key, value),) = match.items()
    found = [i for i, s in enumerate(_steps()) if str(s.get(key, "")).startswith(value)]
    assert len(found) == 1, f"expected one step with {key} {value}, found {found}"
    return found[0]


def _step(**match: str) -> dict[str, Any]:
    return _steps()[_position(**match)]


def _inputs() -> dict[str, Any]:
    found: dict[str, Any] = workflow_document(DEPLOY)[True]["workflow_call"]["inputs"]
    return found


# -- the shape -----------------------------------------------------------------------


def test_it_is_called_and_holds_no_permission_or_group_of_its_own() -> None:
    document = workflow_document(DEPLOY)
    assert list(document[True]) == ["workflow_call"]
    assert document["permissions"] == {}
    assert "concurrency" not in document, "a group belongs on the job, never on a caller's path"
    assert list(document["jobs"]) == ["deploy"]


def test_the_job_is_granted_what_it_needs_and_no_more() -> None:
    assert job(DEPLOY, "deploy")["permissions"] == {"contents": "read", "id-token": "write"}


def test_it_takes_the_platform_s_identity_the_artifact_a_check_prefix_and_debug() -> None:
    inputs = _inputs()
    assert set(inputs) == {*IDENTITY, "artifact", "check-prefix", "debug"}
    for name in (*IDENTITY, "artifact"):
        assert inputs[name]["required"] is True
        assert "default" not in inputs[name]
    assert inputs["check-prefix"]["default"] == "jaws"
    assert inputs["debug"]["default"] is False
    assert "secrets" not in workflow_document(DEPLOY)[True]["workflow_call"]


def test_the_check_name_takes_the_prefix() -> None:
    assert job(DEPLOY, "deploy")["name"] == "${{ inputs.check-prefix }} private-site deploy"


def test_one_deploy_runs_at_a_time_and_none_is_cancelled() -> None:
    assert job(DEPLOY, "deploy")["concurrency"] == {
        "group": "private-site-deploy",
        "cancel-in-progress": False,
    }


# -- the steps, in order ---------------------------------------------------------------


def test_the_calling_repository_is_checked_out_with_the_job_s_own_token() -> None:
    first = _steps()[0]
    assert first["uses"] == "actions/checkout@v7"
    given = first.get("with", {})
    assert "repository" not in given and "token" not in given and "ref" not in given


def test_jaws_is_checked_out_at_the_workflow_s_own_commit_and_checked() -> None:
    checkout = _steps()[1]
    assert checkout["uses"] == "actions/checkout@v7"
    assert checkout["with"] == {
        "repository": "Jaws-Platform/jaws",
        "ref": "${{ job.workflow_sha }}",
        "path": ".jaws-tool",
    }
    check = _steps()[2]
    assert check["env"] == {"WORKFLOW_SHA": "${{ job.workflow_sha }}"}


def test_the_steps_come_in_order() -> None:
    steps = _steps()
    event = _position(id="event")
    head = _position(id="head")
    role = _position(uses=ROLE_ACTION)
    assume = _position(uses=CREDENTIALS)
    image = _position(uses=IMAGE_ACTION)
    download = _position(uses=DOWNLOAD)
    run = _position(uses=JAWS_ACTION)
    upload = _position(uses="actions/upload-artifact")
    assert 2 < event < head < role < assume < image < download < run < upload == len(steps) - 1
    assert steps[role]["with"]["role"] == "sync"
    for key in IDENTITY:
        assert steps[role]["with"][key] == "${{ inputs." + key + " }}"
    assert steps[assume]["with"]["role-to-assume"] == "${{ steps.role.outputs.arn }}"
    assert steps[image]["with"]["repository"] == "${{ inputs.platform-image }}"
    assert steps[run]["with"]["image"] == "${{ steps.image.outputs.image-id }}"


def test_the_event_is_refused_before_a_role_is_assumed() -> None:
    assert _position(id="event") < _position(uses=ROLE_ACTION) < _position(uses=CREDENTIALS)


def test_a_role_that_cannot_be_assumed_fails_the_run() -> None:
    assert "continue-on-error" not in _step(uses=CREDENTIALS)


def test_the_artifact_is_downloaded_into_a_fresh_directory() -> None:
    download = _step(uses=DOWNLOAD)
    assert download["with"] == {"name": "${{ inputs.artifact }}", "path": ".jaws-dist"}
    assert download["if"] == NOT_STALE


def test_the_command_deploys_the_downloaded_artifact_at_this_commit() -> None:
    run = _step(uses=JAWS_ACTION)["with"]
    assert run["command"] == "private-site deploy .jaws-dist"
    assert run["head-sha"] == "${{ github.sha }}"


def test_the_run_log_is_uploaded_even_when_a_step_fails() -> None:
    upload = _step(uses="actions/upload-artifact")
    assert upload["if"] == "always()"
    assert upload["with"]["path"] == ".jaws/"
    assert upload["with"]["include-hidden-files"] is True


def test_no_expression_is_spelled_into_a_script() -> None:
    for step in _steps():
        assert "${{" not in step.get("run", ""), f"{step.get('name')}: an injection"


# -- the events --------------------------------------------------------------------------


def _event(tmp_path: Path, **env: str) -> tuple[int, str]:
    result, _ = run_step(DEPLOY, "deploy", "event", cwd=tmp_path, env=env)
    return result.returncode, result.stdout + result.stderr


def test_it_runs_for_a_push_to_the_default_branch_only(tmp_path: Path) -> None:
    main = {"EVENT_NAME": "push", "REF": "refs/heads/main", "DEFAULT_BRANCH": "main"}
    assert _event(tmp_path, **main)[0] == 0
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
        code, output = _event(tmp_path, **env)
        assert code == 1, env
        assert "default branch" in output


def test_the_events_are_read_from_the_context() -> None:
    step = _step(id="event")
    assert step["env"] == {
        "EVENT_NAME": "${{ github.event_name }}",
        "REF": "${{ github.ref }}",
        "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
    }


# -- only the head of the default branch deploys ------------------------------------------


def test_the_head_check_is_mirror_sync_s_verbatim() -> None:
    ours, theirs = _step(id="head"), job(SYNC, "sync")["steps"][_position_in_sync()]
    assert ours == theirs, "the stale-run check is one script, so one test holds it for both"


def _position_in_sync() -> int:
    found = [i for i, s in enumerate(job(SYNC, "sync")["steps"]) if s.get("id") == "head"]
    assert len(found) == 1
    return found[0]


def test_nothing_reaches_aws_once_a_run_is_stale() -> None:
    head = _position(id="head")
    for step in _steps()[head + 1 :]:
        if step.get("uses", "").startswith("actions/upload-artifact"):
            continue
        assert NOT_STALE in str(step.get("if", "")), step.get("name")


# -- the role, and a hub's callers ----------------------------------------------------------


def test_platform_role_builds_the_site_s_sync_role(tmp_path: Path) -> None:
    env = {
        "PLATFORM_IMAGE": "jaws-platform",
        "ACCOUNT_ID": "123456789012",
        "NAME_ROOT": "jaws",
        "ROLE": "sync",
        "PROJECT": "internal",
        "PROJECT_FILE": "jaws.yaml",
        "ROLE_ARN": "",
    }
    result, output = run_action_step("platform-role", "arn", cwd=tmp_path, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.splitlines() == ["arn=arn:aws:iam::123456789012:role/jaws-internal-ci-sync"]


def test_a_hub_s_caller_is_held_to_the_identity_and_the_prefix() -> None:
    assert DEPLOY in IDENTITY_WORKFLOWS
    assert DEPLOY in CHECK_PREFIX_WORKFLOWS


def test_a_caller_without_its_identity_fails_the_hub_s_check(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text(
        f"FROM public.ecr.aws/example-alias/jaws:v0.81.0@{DIGEST}\nRUN true\n"
    )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    caller = (
        "on: {workflow_call: {}}\njobs:\n  deploy:\n"
        f"    uses: Jaws-Platform/jaws/.github/workflows/{DEPLOY}@v0.81.0\n"
        '    with:\n      platform-image: jaws-platform\n      account-id: "222222222222"\n'
        "      name-root: jaws\n      artifact: site\n"
    )
    (workflows / DEPLOY).write_text(caller)
    found = check_hub(tmp_path, _settings(), "0.81.0", "Example-Hub/platform")
    assert [(p.path, p.message) for p in found] == [
        (
            f".github/workflows/{DEPLOY}",
            f"job deploy calls {DEPLOY} without check-prefix: "
            "it would run as one of Jaws's own projects, not this platform's",
        )
    ]
    (workflows / DEPLOY).write_text(caller + "      check-prefix: jaws\n")
    assert check_hub(tmp_path, _settings(), "0.81.0", "Example-Hub/platform") == []


# -- what the hub never does ---------------------------------------------------------------------


def test_the_hub_s_project_plans_leave_private_sites_out() -> None:
    text = (WORKFLOWS / "platform-ci.yml").read_text()
    assert "config projects site bot research databricks)" in text
    assert "private-site" not in text and "private_site" not in text


def test_the_hub_s_applies_never_look_a_private_site_up() -> None:
    bot = (WORKFLOWS / "platform-bot-apply.yml").read_text()
    databricks = (WORKFLOWS / "platform-databricks-apply.yml").read_text()
    assert "config projects bot research)" in bot
    assert "config projects databricks)" in databricks
    assert "private-site" not in bot and "private-site" not in databricks


def test_the_data_access_render_reads_no_private_site_s_file(settings: Settings) -> None:
    sites = {key for key, project in settings.projects.items() if project.type == "private-site"}
    assert sites == {"internal"}
    assert "private-site" not in access.REGISTERED_TYPES
    assert not sites & set(access.project_repositories(settings))
