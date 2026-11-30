"""`platform-ci.yml`: a hub's pull requests, and the three actions it builds with.

The candidate job builds the pull request as the hub's image, checks the hub inside it
offline, and passes it to every plan job as this run's artifact. It is never pushed (ruling
5): an ECR push grant can't be limited by tag, so a pull request role that could push a
candidate could also move `current`. Every plan runs with the candidate (spec 6.3, 6.5): the
foundation, monitoring, email, data access, and every site, bot, research and Databricks
project, each as its own plan role.

`platform-base` reads the Dockerfile's pinned Jaws base as `jaws platform check` reads it,
and asks ECR Public whether that pin is still published. `platform-build` builds the
Dockerfile with labels naming the base and the hub commit. `platform-project-file` checks
out a project's file and checks the project it names. Their scripts, and the candidate
job's, run here as Actions runs them, with stand-ins for `curl` and `docker`.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from jaws import cli
from jaws.platform import FROM_PATTERN, check_hub
from jaws.settings import Settings
from tests.conftest import fixture_config
from tests.test_databricks_workflows import needs_yq
from tests.test_foundation_fixtures import HUB, HUB_REPOSITORY
from tests.workflow_steps import (
    ACTIONS,
    WORKFLOWS,
    action_step,
    job,
    run_action_step,
    run_step,
    uses,
)

CI = "platform-ci.yml"
#: The jobs that plan with the candidate, and the project each one's plan role is for.
PLAN_ROLES = {
    "foundation": "infra",
    "monitoring": "monitoring",
    "email": "email",
    "data-access": "data-access",
    "projects": "${{ matrix.project }}",
}
PLAN_JOBS = list(PLAN_ROLES)
TOOL = "./.jaws-tool/.github/actions"
BASE = f"{TOOL}/platform-base"
BUILD = f"{TOOL}/platform-build"
ROLE = f"{TOOL}/platform-role"
IMAGE = f"{TOOL}/platform-image"
PROJECT_FILE = f"{TOOL}/platform-project-file"
JAWS = f"{TOOL}/jaws"
CREDENTIALS = "aws-actions/configure-aws-credentials"
UPLOAD = "actions/upload-artifact"
APP_TOKEN = "actions/create-github-app-token"
COMMENT = "marocchino/sticky-pull-request-comment"
#: What a plan job runs the candidate by: the ID the candidate job's build reports.
CANDIDATE_ID = "${{ needs.candidate.outputs.image-id }}"
#: The candidate's image ID on a runner whose store names it by its config digest, and the
#: build's manifest digest, which the containerd store names it by.
IMAGE_ID = "sha256:" + "c" * 64
MANIFEST_DIGEST = "sha256:" + "b" * 64
#: The Jaws release the hub's Dockerfile builds on.
BASE_NAME = "public.ecr.aws/example-alias/jaws"
BASE_DIGEST = "sha256:" + "a" * 64
PINNED = f"FROM {BASE_NAME}:v0.81.0@{BASE_DIGEST}"
HUB_DOCKERFILE = (
    "# The hub's image: Jaws, and this platform's configuration. FROM pins it.\n"
    f"{PINNED}\n"
    "COPY config/ /etc/jaws/config/\n"
    "COPY datasets/ /etc/jaws/datasets/\n"
)


def _workflow() -> dict[Any, Any]:
    parsed: dict[Any, Any] = yaml.safe_load((WORKFLOWS / CI).read_text())
    return parsed


def _action(name: str) -> dict[str, Any]:
    parsed: dict[str, Any] = yaml.safe_load((ACTIONS / name / "action.yml").read_text())
    return parsed


def _steps(name: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = job(CI, name)["steps"]
    return steps


def _using(name: str, action: str) -> list[dict[str, Any]]:
    """The job's steps that use `action`: a local action's path, or a published action's
    `owner/name`, at any version."""
    return [
        s
        for s in _steps(name)
        if s.get("uses") == action or str(s.get("uses", "")).startswith(f"{action}@")
    ]


def _one(name: str, action: str) -> dict[str, Any]:
    found = _using(name, action)
    assert len(found) == 1, f"{name}: expected one {action} step, found {len(found)}"
    return found[0]


def _by_id(name: str, step_id: str) -> dict[str, Any]:
    (found,) = [s for s in _steps(name) if s.get("id") == step_id]
    return found


def _position(name: str, step: dict[str, Any]) -> int:
    """Where `step` is among the job's steps."""
    return _steps(name).index(step)


# -- the candidate --------------------------------------------------------------------

#: Stands in for docker in the candidate job, and in a plan job's mask step: logs each call,
#: and answers `config show` with FAKE_SHOWN, `config env` and `config projects` with the files
#: FAKE_ENV and FAKE_PROJECTS, and `platform check` with its verdict.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
case "$*" in
  "run "*" config show") echo "$FAKE_SHOWN" ;;
  "run "*" platform check "*) echo "the hub's pins and identity agree: Jaws v0.81.0" ;;
  "run "*" config env" | "run "*" config env "*) cat "$FAKE_ENV" ;;
  "run "*" config projects "*) cat "$FAKE_PROJECTS" ;;
  "save "*) ;;
  *) echo "unexpected: docker $*" >&2; exit 2 ;;
esac
"""
#: A configuration as `config show` prints it: it must not reach the hub's public log.
SHOWN = '{"aws": {"account_id": "222222222222"}, "context": {"name_root": "jaws"}}'


def _printed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str) -> str:
    """What the CLI prints for the fixture's configuration as a hub's: what the candidate's
    image prints in the job."""
    raw = fixture_config()
    raw["platform"]["repositories"].append(dict(HUB_REPOSITORY))
    raw["platform"]["hub"] = dict(HUB)
    config = tmp_path / "hub-config.yaml"
    config.write_text(yaml.safe_dump(raw, sort_keys=False))
    monkeypatch.chdir(tmp_path)  # the CLI writes its .jaws/ into the working directory
    result = CliRunner().invoke(cli.app, ["--config", str(config), *args])
    assert result.exit_code == 0, result.output
    return result.stdout


def _candidate_step(
    tmp_path: Path, step_id: str, **env: str
) -> tuple[subprocess.CompletedProcess[str], str, list[str]]:
    """Run the candidate job's step `step_id` in a hub's workspace with a stand-in docker;
    the result, GITHUB_OUTPUT and the docker calls."""
    return _job_step(tmp_path, "candidate", step_id, **env)


def _job_step(
    tmp_path: Path, name: str, step_id: str, **env: str
) -> tuple[subprocess.CompletedProcess[str], str, list[str]]:
    """Run job `name`'s step `step_id` in a hub's workspace with a stand-in docker, given the
    candidate's image ID; the result, GITHUB_OUTPUT and the docker calls."""
    workspace = tmp_path / "workspace"
    workspace.mkdir(exist_ok=True)
    log = tmp_path / "docker.log"
    log.write_text("")
    result, output = run_step(
        CI,
        name,
        step_id,
        cwd=workspace,
        env={
            "IMAGE_ID": IMAGE_ID,
            "GITHUB_WORKSPACE": str(workspace),
            "GITHUB_REPOSITORY": "Example-Hub/platform",
            "RUNNER_TEMP": str(tmp_path / "temp"),
            "FAKE_LOG": str(log),
            "FAKE_SHOWN": SHOWN,
            **env,
        },
        fakes={"docker": FAKE_DOCKER},
    )
    return result, output, log.read_text().splitlines()


def test_the_candidate_is_built_once_and_passed_to_every_plan(tmp_path: Path) -> None:
    base, build = _one("candidate", BASE), _one("candidate", BUILD)
    assert base["id"] == "base" and build["id"] == "build"
    assert _position("candidate", base) < _position("candidate", build)
    assert build["with"] == {
        "load": "true",
        "push": "false",
        "revision": "${{ github.event.pull_request.head.sha }}",
        "base-name": "${{ steps.base.outputs.base-name }}",
        "base-tag": "${{ steps.base.outputs.base-tag }}",
        "base-digest": "${{ steps.base.outputs.base-digest }}",
    }
    assert job(CI, "candidate")["outputs"]["image-id"] == "${{ steps.build.outputs.image-id }}"
    builders = [name for name in _workflow()["jobs"] if _using(name, BUILD)]
    assert builders == ["candidate"], "one build per run"

    # The build the plans load: `docker save` of the image the build reports, uploaded as
    # this run's artifact, kept a day.
    save = _by_id("candidate", "save")
    assert save["env"] == {"IMAGE_ID": "${{ steps.build.outputs.image-id }}"}
    result, _, calls = _candidate_step(tmp_path, "save")
    assert result.returncode == 0, result.stdout + result.stderr
    tarball = tmp_path / "temp" / "platform-image" / "platform-image.tar"
    assert calls == [f"docker save --output {tarball} {IMAGE_ID}"]
    assert tarball.parent.is_dir(), "the save has a directory to write to"
    upload = _one("candidate", UPLOAD)
    assert _position("candidate", save) < _position("candidate", upload)
    assert upload["with"]["name"] == "platform-image"
    assert upload["with"]["path"] == "${{ runner.temp }}/platform-image/platform-image.tar"
    assert upload["with"]["retention-days"] == 1
    assert upload["with"]["overwrite"] is True, "a re-run's candidate replaces the first's"

    for name in PLAN_JOBS:
        needs = job(CI, name)["needs"]
        assert "candidate" in ([needs] if isinstance(needs, str) else needs), name
        image = _one(name, IMAGE)
        assert image["id"] == "image", name
        assert image["with"] == {"artifact": "platform-image", "image-id": CANDIDATE_ID}, name
        runs = _using(name, JAWS)
        assert len(runs) == 1, name
        assert _position(name, image) < _position(name, runs[0]), name
        given = runs[0]["with"]
        assert given["image"] == "${{ steps.image.outputs.image-id }}", name
        assert given["platform-commit"] == "${{ steps.image.outputs.platform-commit }}", name
        assert given["platform-source"] == "${{ steps.image.outputs.platform-source }}", name
        assert "role-arn" not in given, f"{name}: the job assumed its role already"


def test_no_pull_request_job_can_push_or_move_current() -> None:
    text = (WORKFLOWS / CI).read_text()
    for spelled in (
        "amazon-ecr-login",
        "put-image",
        "docker push",
        "push: true",
        'push: "true"',
        "ci-apply",
    ):
        assert spelled not in text, spelled
    jobs = _workflow()["jobs"]
    assert jobs["candidate"]["permissions"] == {"contents": "read"}, "no AWS for the build"
    for name, spec in jobs.items():
        assert "environment" not in spec, f"{name}: a pull request never enters an environment"


def test_the_hub_is_checked_inside_its_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = [s.get("id") for s in _steps("candidate")]
    for step_id in ("validate", "check", "env", "projects", "save"):
        assert _by_id("candidate", step_id)["env"] == {
            "IMAGE_ID": "${{ steps.build.outputs.image-id }}"
        }, step_id
        assert ids.index("build") < ids.index(step_id), step_id
    env_file = tmp_path / "env.txt"
    env_file.write_text(
        _printed(
            tmp_path,
            monkeypatch,
            "config",
            "env",
            "--monitoring",
            "--email",
            "--databricks",
            "--brand",
            "--platform",
        )
    )
    projects_file = tmp_path / "projects.json"
    projects_file.write_text(
        _printed(
            tmp_path, monkeypatch, "config", "projects", "site", "bot", "research", "databricks"
        )
    )
    workspace = tmp_path / "workspace"
    ran: dict[str, tuple[subprocess.CompletedProcess[str], str, list[str]]] = {}
    for step_id in ("validate", "check", "env", "projects"):
        result, output, calls = _candidate_step(
            tmp_path, step_id, FAKE_ENV=str(env_file), FAKE_PROJECTS=str(projects_file)
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert len(calls) == 1, calls
        assert calls[0].startswith("docker run --rm --network none "), f"{step_id} is offline"
        ran[step_id] = (result, output, calls[0].split())

    # `config show` is a validation only: the hub's logs are public.
    result, output, args = ran["validate"]
    assert args[args.index(IMAGE_ID) + 1 :] == ["config", "show"]
    assert "config show > /dev/null" in _by_id("candidate", "validate")["run"]
    assert SHOWN not in result.stdout + result.stderr
    assert output == ""

    # The checkout is read-only, and not at /work, where the CLI writes its .jaws/.
    _, output, args = ran["check"]
    root = args[args.index("--root") + 1]
    assert root != "/work"
    mounts = [args[i + 1] for i, arg in enumerate(args) if arg == "--volume"]
    assert mounts == [f"{workspace}:{root}:ro"]
    assert args[args.index(IMAGE_ID) + 1 :] == ["platform", "check", "--root", root]
    assert "GITHUB_REPOSITORY" in [args[i + 1] for i, arg in enumerate(args) if arg == "--env"]
    assert output == ""

    # The identity and the gates, from the candidate's own configuration.
    _, output, args = ran["env"]
    assert args[args.index(IMAGE_ID) + 1 :] == [
        "config",
        "env",
        "--monitoring",
        "--email",
        "--databricks",
        "--brand",
        "--platform",
    ]
    written = dict(line.split("=", 1) for line in output.splitlines())
    assert written["account_id"] == "222222222222"
    assert written["name_root"] == "jaws"
    assert written["platform_image"] == "jaws-platform"
    outputs = job(CI, "candidate")["outputs"]
    for key in ("name_root", "monitoring", "email", "databricks", "platform_image"):
        assert key in written, key
        assert outputs[key] == "${{ steps.env.outputs." + key + " }}"
    assert "account_id" not in outputs, "GitHub drops a job output that holds a masked value"

    _, output, args = ran["projects"]
    assert args[args.index(IMAGE_ID) + 1 :] == [
        "config",
        "projects",
        "site",
        "bot",
        "research",
        "databricks",
    ]
    (line,) = output.splitlines()
    assert line.startswith("projects=")
    listed = json.loads(line.removeprefix("projects="))
    assert {entry["type"] for entry in listed} == {"site", "bot", "research", "databricks"}
    assert all(set(entry) == {"project", "repository", "type"} for entry in listed)
    assert outputs["projects"] == "${{ steps.projects.outputs.projects }}"


# -- the plans ------------------------------------------------------------------------

NAMES = {
    "candidate": "Platform check",
    "foundation": "Terraform plan",
    "monitoring": "Monitoring plan",
    "email": "Email plan",
    "data-access": "Data access plan",
    "projects": (
        "${{ matrix.type == 'databricks' && 'Databricks' || matrix.type == 'site' && 'Site' "
        "|| 'Bot' }} plan (${{ matrix.project }})"
    ),
}
COMMANDS = {
    "foundation": "platform plan foundation",
    "monitoring": "platform plan monitoring",
    "email": "email plan",
    "data-access": "platform plan data-access --base-registry .base/datasets",
    "projects": "--file .consumer/jaws.yaml plan",
}
HEADERS = {
    "foundation": "terraform-plan",
    "monitoring": "monitoring-plan",
    "email": "email-plan",
    "data-access": "data-access-plan",
    "projects": (
        "${{ matrix.type == 'databricks' && 'databricks' || matrix.type == 'site' && 'site' "
        "|| 'bot' }}-plan-${{ matrix.project }}"
    ),
}


def test_every_platform_stack_and_project_is_planned() -> None:
    jobs = _workflow()["jobs"]
    assert {name: spec["name"] for name, spec in jobs.items()} == NAMES
    for name, command in COMMANDS.items():
        assert _one(name, JAWS)["with"]["command"] == command, name
        comment = _one(name, COMMENT)
        assert comment["with"]["header"] == HEADERS[name], name
        assert comment["with"]["path"] == ".jaws/plan-comment.md", name

    projects = jobs["projects"]
    assert projects["if"] == "needs.candidate.outputs.projects != '[]'"
    assert projects["strategy"] == {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(needs.candidate.outputs.projects) }}"},
    }
    for gated in ("monitoring", "email"):
        condition = " ".join(str(jobs[gated]["if"]).split())
        assert condition == (
            "github.event.pull_request.head.repo.full_name == github.repository && "
            f"needs.candidate.outputs.{gated} == 'configured'"
        ), gated
    assert jobs["data-access"]["if"] == "github.event.pull_request.user.login != 'dependabot[bot]'"
    assert "if" not in jobs["foundation"]

    # Data access renders with the base branch's registry, so dropping a dataset that a
    # handshake still names fails.
    (registry,) = [s for s in _steps("data-access") if s.get("with", {}).get("path") == ".base"]
    assert str(registry["uses"]).startswith("actions/checkout@")
    assert registry["with"] == {
        "ref": "${{ github.event.pull_request.base.sha }}",
        "path": ".base",
        "sparse-checkout": "datasets",
    }
    assert _position("data-access", registry) < _position("data-access", _one("data-access", JAWS))


def test_each_plan_assumes_its_own_plan_role() -> None:
    """Each plan job loads the candidate first, which needs no credentials, and builds its role
    from the account its mask step reads from the candidate (ruling 14)."""
    for name, project in PLAN_ROLES.items():
        role = _one(name, ROLE)
        assert role["id"] == "role", name
        assert role["with"] == {
            "platform-image": "${{ needs.candidate.outputs.platform_image }}",
            "account-id": "${{ steps.account.outputs.account_id }}",
            "name-root": "${{ needs.candidate.outputs.name_root }}",
            "role": "plan",
            "project": project,
        }, name
        credentials = _one(name, CREDENTIALS)
        assert credentials["with"]["role-to-assume"] == "${{ steps.role.outputs.arn }}", name
        assert credentials["with"]["aws-region"] == "us-east-1", name
        steps = (_one(name, IMAGE), _by_id(name, "account"), role, credentials)
        order = [_position(name, s) for s in steps]
        assert order == sorted(order), (
            f"{name}: the candidate, its account's mask, the role, then its credentials"
        )


#: What a step is given that names the platform's account: the account, as an output or an
#: input, or the role ARN platform-role builds from it.
NAMES_THE_ACCOUNT = re.compile(r"account[-_]id|steps\.role\.outputs\.arn")


def _masks(step: dict[str, Any]) -> bool:
    return "::add-mask::" in str(step.get("run", ""))


def _names_the_account(step: dict[str, Any]) -> bool:
    given = json.dumps([step.get("with", {}), step.get("env", {})])
    return NAMES_THE_ACCOUNT.search(given) is not None


def test_each_platform_ci_job_masks_the_account_before_any_step_names_it() -> None:
    """Ruling 14: each job reads the account from the candidate, offline, and masks it before
    any step names it, so the job's log shows *** for it, in the role's ARN, the annotations
    that name the role and the plans. No job outputs it: GitHub drops a job output that holds
    a masked value, so each plan job reads its own."""
    for name, spec in _workflow()["jobs"].items():
        steps = _steps(name)
        masking = [i for i, s in enumerate(steps) if _masks(s)]
        assert len(masking) == 1, f"{name}: one step masks the account"
        naming = [i for i, s in enumerate(steps) if _names_the_account(s)]
        if name in PLAN_JOBS:
            assert naming, f"{name}: no step names the account or its role, so none was checked"
        early = [steps[i].get("id", steps[i].get("name")) for i in naming if i < masking[0]]
        assert not early, f"{name}: {early} name the account before it is masked"
        given = json.dumps(spec.get("outputs", {}))
        assert not NAMES_THE_ACCOUNT.search(given), f"{name}: a job output names the account"
    # `platform check` quotes both values when the identity disagrees: it runs masked too.
    candidate = [s.get("id") for s in _steps("candidate")]
    assert candidate.index("account") < candidate.index("check")


def test_every_plan_job_s_mask_step_is_the_foundation_job_s() -> None:
    """One step, copied into each plan job, so no copy can drift. Each runs when its job's
    candidate loads: in `projects`, only for a project whose plan the gate and its file let
    through, as the role it feeds. The candidate job runs the same script on its own build."""
    mask = _by_id("foundation", "account")
    assert mask["env"] == {"IMAGE_ID": "${{ steps.image.outputs.image-id }}"}
    for name in PLAN_JOBS:
        copy = _by_id(name, "account")
        assert {k: v for k, v in copy.items() if k != "if"} == {
            k: v for k, v in mask.items() if k != "if"
        }, f"{name}: its mask step is the foundation job's"
        assert copy.get("if") == _one(name, IMAGE).get("if"), f"{name}: as its candidate loads"
    candidate = _by_id("candidate", "account")
    assert (candidate["name"], candidate["run"]) == (mask["name"], mask["run"])
    assert candidate["env"] == {"IMAGE_ID": "${{ steps.build.outputs.image-id }}"}


@pytest.mark.parametrize("name", ["candidate", *PLAN_JOBS])
def test_the_account_is_masked_before_the_step_writes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The step reads the account from the candidate offline, as the candidate job's checks
    do, and masks it before it writes its output: it prints nothing else."""
    printed = _printed(tmp_path, monkeypatch, "config", "env")
    account = dict(line.split("=", 1) for line in printed.splitlines())["account_id"]
    env_file = tmp_path / "env.txt"
    env_file.write_text(printed)
    result, output, calls = _job_step(tmp_path, name, "account", FAKE_ENV=str(env_file))
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == [f"docker run --rm --network none --pull never {IMAGE_ID} config env"]
    assert result.stdout.splitlines() == [f"::add-mask::{account}"]
    assert output.splitlines() == [f"account_id={account}"]


@pytest.mark.parametrize(
    "printed",
    ["name_root=jaws\n", "account_id=\nname_root=jaws\n", "account_id=12345\nname_root=jaws\n"],
    ids=["no-account", "an-empty-account", "not-twelve-digits"],
)
def test_a_candidate_that_names_no_account_stops_the_job(tmp_path: Path, printed: str) -> None:
    """The refusal names the field, never what the candidate holds there."""
    env_file = tmp_path / "env.txt"
    env_file.write_text(printed)
    result, output, _ = _job_step(tmp_path, "foundation", "account", FAKE_ENV=str(env_file))
    assert result.returncode != 0
    assert result.stdout.splitlines() == [
        "::error::the candidate's configuration names no 12-digit account (aws.account_id)"
    ]
    assert output == ""


#: The plans skipped with a notice until their roles exist: the role a skip names, and what
#: its notice and summary say.
ROLE_GATED = {
    "monitoring": (
        "arn:aws:iam::123456789012:role/acme-monitoring-ci-plan",
        "the monitoring plan runs after the release that creates the stack's roles",
        "## Monitoring plan skipped",
    ),
    "email": (
        "arn:aws:iam::123456789012:role/acme-email-ci-plan",
        "the email plan runs after the release that creates the email roles",
        "## Email plan skipped",
    ),
}


@pytest.mark.parametrize("name", list(ROLE_GATED))
def test_a_gated_plan_runs_once_its_role_exists(tmp_path: Path, name: str) -> None:
    """Until the release that creates the plan's role, the plan is skipped with a notice,
    as ci.yml's is."""
    role, notice, heading = ROLE_GATED[name]
    assume = _one(name, CREDENTIALS)
    assert assume["id"] == "assume"
    assert assume["continue-on-error"] is True
    assert assume["with"]["role-session-name"] == (
        f"gha-{name}-plan-pr-${{{{ github.event.pull_request.number }}}}"
    )
    skip = _by_id(name, "skip")
    assert skip["if"] == "steps.assume.outcome != 'success'"
    assert skip["env"] == {"ROLE": "${{ steps.role.outputs.arn }}"}
    summary = tmp_path / "summary.md"
    summary.write_text("")
    result, output = run_step(
        CI,
        name,
        "skip",
        cwd=tmp_path,
        env={"ROLE": role, "GITHUB_STEP_SUMMARY": str(summary)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [f"::notice::could not assume {role}; {notice}"]
    assert heading in summary.read_text()
    assert output == ""
    assert "if" not in _one(name, IMAGE), "loaded before the role, for its account"
    assert _one(name, JAWS)["if"] == "steps.assume.outcome == 'success'"
    assert "continue-on-error" not in _one(name, JAWS), "a refusal fails the check"
    assert _position(name, assume) < _position(name, skip)


@pytest.mark.parametrize(
    ("kind", "databricks", "plan"),
    [
        ("databricks", "disabled", "false"),
        ("databricks", "awaiting-host", "true"),
        ("databricks", "ready", "true"),
        ("site", "disabled", "true"),
        ("bot", "disabled", "true"),
        ("research", "disabled", "true"),
    ],
)
def test_a_project_plan_waits_for_databricks_its_file_and_its_role(
    tmp_path: Path, kind: str, databricks: str, plan: str
) -> None:
    gate = _by_id("projects", "gate")
    assert gate["env"] == {
        "TYPE": "${{ matrix.type }}",
        "DATABRICKS": "${{ needs.candidate.outputs.databricks }}",
        "PROJECT": "${{ matrix.project }}",
    }
    result, output = run_step(
        CI,
        "projects",
        "gate",
        cwd=tmp_path,
        env={"TYPE": kind, "DATABRICKS": databricks, "PROJECT": "databricks-poc"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.splitlines() == [f"plan={plan}"]
    notices = [line for line in result.stdout.splitlines() if line.startswith("::notice::")]
    assert len(notices) == (1 if plan == "false" else 0), result.stdout

    file = _one("projects", PROJECT_FILE)
    assert file["id"] == "file"
    assert file["if"] == "steps.gate.outputs.plan == 'true'"
    assert file["with"] == {
        "project": "${{ matrix.project }}",
        "repository": "${{ matrix.repository }}",
        "on-mismatch": "skip",
    }
    role, assume = _one("projects", ROLE), _one("projects", CREDENTIALS)
    assert role["if"] == "steps.file.outputs.matches == 'true'"
    assert assume["if"] == "steps.file.outputs.matches == 'true'"
    assert assume["id"] == "assume"
    assert assume["continue-on-error"] is True, "the role does not exist until the release"
    (skip,) = [s for s in _steps("projects") if "::warning::" in str(s.get("run", ""))]
    assert skip["if"] == "steps.file.outputs.matches == 'true' && steps.assume.outcome != 'success'"
    image, account = _one("projects", IMAGE), _by_id("projects", "account")
    assert image["if"] == account["if"] == role["if"], "a gated or mismatched project loads nothing"
    run = _one("projects", JAWS)
    assert run["if"] == "steps.assume.outcome == 'success'"
    steps = (gate, file, image, account, role, assume, skip, run)
    order = [_position("projects", s) for s in steps]
    assert order == sorted(order)


def test_the_project_file_reads_carry_a_token() -> None:
    for name in ("data-access", "projects"):
        assert _one(name, JAWS)["with"]["github-token"] == "${{ github.token }}", name


def test_the_comments_come_from_the_platform_s_app_or_github_actions() -> None:
    call = _workflow()[True]["workflow_call"]
    assert call["inputs"] == {
        "app-client-id": {
            "description": call["inputs"]["app-client-id"]["description"],
            "required": False,
            "type": "string",
            "default": "",
        }
    }
    assert call["secrets"]["app-private-key"]["required"] is False
    posting = [name for name in _workflow()["jobs"] if _using(name, COMMENT)]
    assert posting == PLAN_JOBS
    for name in posting:
        token = _one(name, APP_TOKEN)
        assert token["id"] == "app-token", name
        assert token["continue-on-error"] is True, f"{name}: falls back to github-actions"
        assert "inputs.app-client-id != ''" in token["if"], name
        assert token["with"] == {
            "client-id": "${{ inputs.app-client-id }}",
            "private-key": "${{ secrets.app-private-key }}",
        }, name
        comment = _one(name, COMMENT)
        assert comment["with"]["GITHUB_TOKEN"] == (
            "${{ steps.app-token.outputs.token || github.token }}"
        ), name
        assert _position(name, token) < _position(name, comment), name


def test_each_job_holds_only_the_grants_it_needs() -> None:
    workflow = _workflow()
    assert workflow["permissions"] == {}
    assert workflow["jobs"]["candidate"]["permissions"] == {"contents": "read"}
    for name in PLAN_JOBS:
        assert workflow["jobs"][name]["permissions"] == {
            "contents": "read",
            "id-token": "write",
            "pull-requests": "write",
        }, name


def test_every_job_runs_the_tool_from_its_own_commit() -> None:
    """`tests/test_tool_checkout.py` checks each checkout and its verify step; here, that
    every job has them before it uses any of the tool's actions."""
    for name in _workflow()["jobs"]:
        steps = _steps(name)
        tool = [
            i
            for i, s in enumerate(steps)
            if str(s.get("uses", "")).startswith("actions/checkout@")
            and s.get("with", {}).get("repository") == "Jaws-Platform/jaws"
        ]
        assert len(tool) == 1, name
        assert steps[tool[0]]["with"] == {
            "repository": "Jaws-Platform/jaws",
            "ref": "${{ job.workflow_sha }}",
            "path": ".jaws-tool",
        }, name
        assert steps[tool[0] + 1]["name"] == "Check jaws is at this workflow's own commit"
        local = [i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("./")]
        assert local and min(local) > tool[0] + 1, name


def test_every_plan_keeps_its_run_log() -> None:
    names = []
    for name in PLAN_JOBS:
        upload = _one(name, UPLOAD)
        assert upload["if"] == "always()", name
        assert upload["with"]["path"] == ".jaws/", name
        assert upload["with"]["include-hidden-files"] is True, name
        names.append(upload["with"]["name"])
    assert len(set(names)) == len(names)
    assert "${{ matrix.project }}" in names[PLAN_JOBS.index("projects")], "one per project"


# -- platform-base --------------------------------------------------------------------


def _base(tmp_path: Path, dockerfile: str | None) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run platform-base's `base` beside a Dockerfile holding `dockerfile`, or none."""
    if dockerfile is not None:
        (tmp_path / "Dockerfile").write_text(dockerfile)
    return run_action_step("platform-base", "base", cwd=tmp_path, env={})


#: Rule 1's message (`jaws platform check`), before the FROM lines it quotes.
RULE_1 = (
    "::error::FROM must pin the Jaws image by tag and digest "
    "(FROM public.ecr.aws/<alias>/jaws:vX.Y.Z@sha256:…), not "
)


@pytest.mark.parametrize(
    ("dockerfile", "quoted"),
    [
        pytest.param(HUB_DOCKERFILE, None, id="pinned"),
        pytest.param(f"FROM {BASE_NAME}:v0.81.0\n", f"'FROM {BASE_NAME}:v0.81.0'", id="no-digest"),
        pytest.param(
            f"{PINNED}\nCOPY config/ /etc/jaws/config/\n{PINNED}\n",
            f"'{PINNED}\\n{PINNED}'",
            id="two-froms",
        ),
        pytest.param(f"FROM {BASE_NAME}:latest\n", f"'FROM {BASE_NAME}:latest'", id="latest"),
    ],
)
def test_the_base_must_be_pinned_by_tag_and_digest(
    tmp_path: Path, dockerfile: str, quoted: str | None
) -> None:
    action = _action("platform-base")
    assert {name: spec["value"] for name, spec in action["outputs"].items()} == {
        "base-name": "${{ steps.base.outputs.base-name }}",
        "base-tag": "${{ steps.base.outputs.base-tag }}",
        "base-digest": "${{ steps.base.outputs.base-digest }}",
    }
    result, output = _base(tmp_path, dockerfile)
    if quoted is None:
        assert result.returncode == 0, result.stdout + result.stderr
        assert output.splitlines() == [
            f"base-name={BASE_NAME}",
            "base-tag=v0.81.0",
            f"base-digest={BASE_DIGEST}",
        ]
    else:
        assert result.returncode != 0
        assert result.stdout.splitlines() == [RULE_1 + quoted]
        assert output == ""


@pytest.mark.parametrize(
    "dockerfile",
    [
        pytest.param(HUB_DOCKERFILE, id="pinned"),
        pytest.param(HUB_DOCKERFILE.replace("\n", "\r\n"), id="crlf"),
        pytest.param(PINNED, id="no-final-newline"),
        pytest.param(f"FROM {BASE_NAME}:v0.81.0\n", id="no-digest"),
        pytest.param(f"{PINNED}\n{PINNED}\n", id="two-froms"),
        pytest.param(f"FROM {BASE_NAME}:latest\n", id="latest"),
        pytest.param(f"FROM {BASE_NAME}@{BASE_DIGEST}\n", id="no-tag"),
        pytest.param(f"FROM {BASE_NAME}:v0.81@{BASE_DIGEST}\n", id="not-a-release"),
        pytest.param(PINNED.replace("FROM", "from") + "\n", id="lowercase"),
        pytest.param("COPY config/ /etc/jaws/config/\n", id="no-from"),
        pytest.param(None, id="no-dockerfile"),
    ],
)
def test_the_base_is_read_as_the_check_reads_it(
    tmp_path: Path, settings: Settings, dockerfile: str | None
) -> None:
    """The step holds the check's FROM_PATTERN verbatim, and takes what the check takes:
    each Dockerfile the check refuses, the step refuses with the same message."""
    assert FROM_PATTERN in action_step("platform-base", "base")["run"]
    result, output = _base(tmp_path, dockerfile)
    refused = [
        p.message for p in check_hub(tmp_path, settings, "0.81.0", None) if p.path == "Dockerfile"
    ]
    if refused:
        assert result.returncode != 0
        assert result.stdout.splitlines() == [f"::error::{refused[0]}"]
        assert output == ""
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert f"base-digest={BASE_DIGEST}" in output.splitlines()


#: The manifest ECR Public is asked for: the pinned digest in the base's repository.
MANIFEST = f"https://public.ecr.aws/v2/example-alias/jaws/manifests/{BASE_DIGEST}"
PRUNED = (
    f"::error::the Dockerfile's Jaws base {BASE_NAME}:v0.81.0@{BASE_DIGEST} is no longer in "
    "ECR Public, which keeps only the newest versions until v1: merge the open upgrade PR, "
    "or move the FROM line to a recent Jaws release"
)


#: Stands in for curl as ECR Public answers platform-base's `present`, logging each call. The
#: first FAKE_TOKEN_FAILURES token requests fail as `curl -f` fails on an HTTP error; each
#: manifest request answers the next of FAKE_HTTP_CODES, and the last one from then on.
FAKE_ECR_PUBLIC = """#!/usr/bin/env bash
echo "curl $*" >> "$FAKE_LOG"
count() {
  local file="$FAKE_LOG.$1" n=0
  if [[ -f "$file" ]]; then n=$(<"$file"); fi
  echo $((n + 1)) > "$file"
  echo "$n"
}
case "$*" in
  */token/*)
    n=$(count token)
    if (( n < ${FAKE_TOKEN_FAILURES:-0} )); then
      echo "curl: (22) The requested URL returned error: 429" >&2
      exit 22
    fi
    echo '{"token": "anonymous"}'
    ;;
  *)
    n=$(count head)
    read -ra codes <<<"$FAKE_HTTP_CODES"
    if (( n >= ${#codes[@]} )); then n=$(( ${#codes[@]} - 1 )); fi
    printf '%s' "${codes[n]}"
    ;;
esac
"""
#: Stands in for sleep: logs how long it was asked to wait, and doesn't.
FAKE_SLEEP = """#!/usr/bin/env bash
echo "sleep $*" >> "$FAKE_SLEEP_LOG"
"""


def _present(
    tmp_path: Path, code: str, name: str = BASE_NAME, token_failures: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run platform-base's `present` for the pinned base, with a stand-in curl whose
    manifest requests answer `code`, one status per request, and whose first
    `token_failures` token requests fail; the result and the curl and sleep calls."""
    log = tmp_path / "curl.log"
    log.write_text("")
    slept = tmp_path / "sleep.log"
    slept.write_text("")
    result, _ = run_action_step(
        "platform-base",
        "present",
        cwd=tmp_path,
        env={
            "NAME": name,
            "TAG": "v0.81.0",
            "DIGEST": BASE_DIGEST,
            "MANIFEST_TYPES": action_step("platform-base", "present")["env"]["MANIFEST_TYPES"],
            "FAKE_LOG": str(log),
            "FAKE_HTTP_CODES": code,
            "FAKE_TOKEN_FAILURES": str(token_failures),
            "FAKE_SLEEP_LOG": str(slept),
        },
        fakes={"curl": FAKE_ECR_PUBLIC, "sleep": FAKE_SLEEP},
    )
    return result, log.read_text().splitlines() + slept.read_text().splitlines()


@needs_yq
def test_a_pruned_base_fails_naming_the_fix(tmp_path: Path) -> None:
    result, _ = _present(tmp_path, "404")
    assert result.returncode != 0
    assert result.stdout.splitlines() == [PRUNED]
    for named in ("v0.81.0", BASE_DIGEST, "merge the open upgrade PR"):
        assert named in PRUNED


@needs_yq
def test_a_published_base_passes(tmp_path: Path) -> None:
    present = action_step("platform-base", "present")
    decide = next(
        s
        for s in job("release-please.yml", "public-image-check")["steps"]
        if s.get("id") == "decide"
    )
    assert present["env"] == {
        "NAME": "${{ steps.base.outputs.base-name }}",
        "TAG": "${{ steps.base.outputs.base-tag }}",
        "DIGEST": "${{ steps.base.outputs.base-digest }}",
        "MANIFEST_TYPES": decide["env"]["MANIFEST_TYPES"],
    }, "plan 04's Accept types"
    result, calls = _present(tmp_path, "200")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "::error::" not in result.stdout
    token, head = calls
    assert (
        "https://public.ecr.aws/token/?service=public.ecr.aws&scope=repository:example-alias/jaws:pull"
    ) in token
    assert " -I " in f" {head} " and head.endswith(f" {MANIFEST}"), "a HEAD of the pinned digest"
    assert "Authorization: Bearer anonymous" in head
    assert f"Accept: {present['env']['MANIFEST_TYPES']}" in head


@needs_yq
def test_a_registry_error_names_the_status(tmp_path: Path) -> None:
    result, calls = _present(tmp_path, "503")
    assert result.returncode != 0
    assert result.stdout.splitlines() == [
        "::error::could not tell whether the Jaws base is still published "
        "(HTTP 503 from public.ecr.aws)"
    ]
    assert len(calls) == 2, "asked once: only a 429 is asked again"


#: The backoff before each further attempt, in seconds: three attempts in all.
BACKOFF = ["sleep 20", "sleep 60"]


@needs_yq
def test_a_429_from_ecr_public_is_asked_again_after_a_backoff(tmp_path: Path) -> None:
    """ECR Public limits anonymous requests by source address, which GitHub's hosted
    runners share, and answers 429 Too Many Requests over the limit: the check asks again,
    20 s later, then 60 s later, before it fails."""
    result, calls = _present(tmp_path, "429 200")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [c for c in calls if c.startswith("sleep ")] == BACKOFF[:1]
    assert len([c for c in calls if " -I " in f" {c} "]) == 2
    (warning, published) = result.stdout.splitlines()
    assert warning.startswith("::warning::") and "429" in warning and "20 s" in warning
    assert published == f"the Jaws base {BASE_NAME}:v0.81.0@{BASE_DIGEST} is published"


@needs_yq
def test_three_429s_fail_naming_the_status(tmp_path: Path) -> None:
    result, calls = _present(tmp_path, "429")
    assert result.returncode != 0
    assert [c for c in calls if c.startswith("sleep ")] == BACKOFF
    assert len([c for c in calls if " -I " in f" {c} "]) == 3, "three attempts, no more"
    assert result.stdout.splitlines()[-1] == (
        "::error::could not tell whether the Jaws base is still published "
        "(HTTP 429 from public.ecr.aws)"
    )


@needs_yq
def test_a_failed_token_request_is_asked_again(tmp_path: Path) -> None:
    """The anonymous token comes from ECR Public too: `curl -f` fails on its 429."""
    result, calls = _present(tmp_path, "200", token_failures=1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert [c for c in calls if c.startswith("sleep ")] == BACKOFF[:1]
    assert len([c for c in calls if " -I " in f" {c} "]) == 1


@needs_yq
def test_a_token_that_never_comes_fails_saying_so(tmp_path: Path) -> None:
    result, calls = _present(tmp_path, "200", token_failures=3)
    assert result.returncode != 0
    assert [c for c in calls if c.startswith("sleep ")] == BACKOFF
    assert not [c for c in calls if " -I " in f" {c} "], "no token, no manifest request"
    assert result.stdout.splitlines()[-1] == (
        "::error::could not get an anonymous pull token from public.ecr.aws"
    )


def test_the_upgrade_can_skip_asking_whether_the_base_is_published() -> None:
    """The upgrade (Task 14) reads the base too, then replaces the pin, pruned or not."""
    action = _action("platform-base")
    assert [s["id"] for s in action["runs"]["steps"]] == ["base", "present"]
    assert action["inputs"]["require-published"]["default"] == "true"
    assert action_step("platform-base", "base").get("if") is None
    assert action_step("platform-base", "present")["if"] == "inputs.require-published != 'false'"


def test_a_base_outside_ecr_public_is_not_asked_for(tmp_path: Path) -> None:
    result, calls = _present(tmp_path, "404", name="registry.example.com/mirror/jaws")
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == []
    (notice,) = result.stdout.splitlines()
    assert notice.startswith("::notice::") and "registry.example.com/mirror/jaws" in notice


# -- platform-build -------------------------------------------------------------------

LABELS = {
    "org.opencontainers.image.revision=${{ inputs.revision }}",
    "org.opencontainers.image.source=${{ github.server_url }}/${{ github.repository }}",
    "org.opencontainers.image.base.name=${{ inputs.base-name }}:${{ inputs.base-tag }}",
    "org.opencontainers.image.base.digest=${{ inputs.base-digest }}",
}


#: The build's attempts, in order: ECR Public can answer the base's pull with a 429.
ATTEMPTS = ["build", "build-2", "build-3"]


def _attempt_s(output: str) -> str:
    """The expression that reads `output` from the attempt that succeeded: a failed attempt's
    outputs are never read."""
    first, second, last = ATTEMPTS
    return (
        f"steps.{first}.outcome == 'success' && steps.{first}.outputs.{output} || "
        f"steps.{second}.outcome == 'success' && steps.{second}.outputs.{output} || "
        f"steps.{last}.outputs.{output}"
    )


def test_the_build_records_its_jaws_release_and_hub_commit() -> None:
    action = _action("platform-build")
    inputs = action["inputs"]
    assert set(inputs) == {
        "load",
        "push",
        "tags",
        "revision",
        "base-name",
        "base-tag",
        "base-digest",
    }
    assert inputs["tags"]["default"] == ""
    steps = action["runs"]["steps"]
    assert str(steps[0]["uses"]).startswith("docker/setup-buildx-action@")
    assert steps[1]["id"] == "build"
    assert str(steps[1]["uses"]).startswith("docker/build-push-action@")
    given = dict(steps[1]["with"])
    assert set(str(given.pop("labels")).splitlines()) == LABELS
    assert given == {
        "context": ".",
        "platforms": "linux/amd64",
        "provenance": False,
        "load": "${{ inputs.load }}",
        "push": "${{ inputs.push }}",
        "tags": "${{ inputs.tags }}",
    }
    assert {name: spec["value"] for name, spec in action["outputs"].items()} == {
        "image-id": "${{ steps.loaded.outputs.image-id }}",
        "digest": f"${{{{ inputs.push == 'true' && ({_attempt_s('digest')}) || '' }}}}",
    }


#: Stands in for docker: `image inspect` answers the IDs in FAKE_KNOWN, as the runner's image
#: store does, and nothing else.
FAKE_INSPECT = """#!/usr/bin/env bash
echo "docker $*" >> "$FAKE_LOG"
if [[ "$1 $2 $3 $4" != "image inspect --format {{.Id}}" ]]; then
  echo "unexpected: docker $*" >&2
  exit 2
fi
for known in $FAKE_KNOWN; do
  if [[ "$5" == "$known" ]]; then echo "$known"; exit 0; fi
done
echo "Error: No such image: $5" >&2
exit 1
"""


def _loaded(tmp_path: Path, known: str) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run platform-build's `loaded` after a build buildx reports by both digests, on a
    runner whose image store knows `known`."""
    log = tmp_path / "docker.log"
    log.write_text("")
    return run_action_step(
        "platform-build",
        "loaded",
        cwd=tmp_path,
        env={
            "CONFIG_DIGEST": IMAGE_ID,
            "DIGEST": MANIFEST_DIGEST,
            "FAKE_KNOWN": known,
            "FAKE_LOG": str(log),
        },
        fakes={"docker": FAKE_INSPECT},
    )


@pytest.mark.parametrize(
    "store_id", [IMAGE_ID, MANIFEST_DIGEST], ids=["classic-store", "containerd-store"]
)
def test_the_build_s_image_id_is_the_one_the_runner_reports(tmp_path: Path, store_id: str) -> None:
    """Docker's classic image store names a build by its config digest, buildx's imageid,
    and the containerd store by its manifest digest: platform-image checks a candidate
    against what the runner reports."""
    loaded = action_step("platform-build", "loaded")
    assert loaded["if"] == "inputs.load == 'true'"
    assert loaded["env"] == {
        "CONFIG_DIGEST": f"${{{{ {_attempt_s('imageid')} }}}}",
        "DIGEST": f"${{{{ {_attempt_s('digest')} }}}}",
    }
    result, output = _loaded(tmp_path, store_id)
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.splitlines() == [f"image-id={store_id}"]


def test_a_build_the_runner_does_not_hold_stops_the_job(tmp_path: Path) -> None:
    result, output = _loaded(tmp_path, "")
    assert result.returncode != 0
    assert result.stdout.startswith("::error::"), result.stdout
    assert output == ""


def test_the_build_is_tried_three_times_backing_off_between() -> None:
    """The build pulls the Jaws base from ECR Public, anonymously for a candidate (ruling 15),
    and ECR Public answers 429 Too Many Requests over its limit on the runners' shared
    address. buildx's builder runs in its own container and pulls the base itself, so a
    pull into the runner's Docker first wouldn't spare it: the build itself is tried again,
    20 s after the first attempt fails and 60 s after the second, three attempts in all.
    Each attempt is the same build, and the last one's failure fails the action."""
    action = _action("platform-build")
    steps = action["runs"]["steps"]
    assert [s.get("id") for s in steps] == [
        "setup-buildx",
        "build",
        "backoff-1",
        "build-2",
        "backoff-2",
        "build-3",
        "loaded",
    ]
    first, second, last = (action_step("platform-build", a) for a in ATTEMPTS)
    for attempt in (second, last):
        assert attempt["uses"] == first["uses"]
        assert attempt["with"] == first["with"]
    assert first.get("if") is None
    assert first["continue-on-error"] is True
    assert second["continue-on-error"] is True
    assert "continue-on-error" not in last, "the last attempt's failure fails the action"
    one, two = (action_step("platform-build", b) for b in ("backoff-1", "backoff-2"))
    assert one["if"] == second["if"] == "steps.build.outcome == 'failure'"
    assert two["if"] == last["if"] == "steps.build-2.outcome == 'failure'"
    assert one["env"] == {"DELAY": "20"}
    assert two["env"] == {"DELAY": "60"}
    assert one["run"] == two["run"]


@pytest.mark.parametrize(("backoff", "delay"), [("backoff-1", "20"), ("backoff-2", "60")])
def test_a_backoff_waits_and_says_why(tmp_path: Path, backoff: str, delay: str) -> None:
    slept = tmp_path / "sleep.log"
    slept.write_text("")
    result, output = run_action_step(
        "platform-build",
        backoff,
        cwd=tmp_path,
        env={"DELAY": delay, "FAKE_SLEEP_LOG": str(slept)},
        fakes={"sleep": FAKE_SLEEP},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert slept.read_text().splitlines() == [f"sleep {delay}"]
    (warning,) = result.stdout.splitlines()
    assert warning.startswith("::warning::")
    assert "429" in warning and f"{delay} s" in warning
    assert output == ""


def test_the_candidate_still_pulls_its_base_anonymously() -> None:
    """The retry doesn't log in (ruling 15): a pull request's candidate holds no credentials."""
    assert job(CI, "candidate")["permissions"] == {"contents": "read"}
    for step in _steps("candidate"):
        assert "amazon-ecr-login" not in str(step.get("uses", ""))
        assert CREDENTIALS not in str(step.get("uses", ""))


# -- platform-project-file ------------------------------------------------------------


def test_the_project_file_and_lichess_are_checked_out_at_the_given_ref() -> None:
    action = _action("platform-project-file")
    inputs = action["inputs"]
    assert {name for name, spec in inputs.items() if spec.get("required")} == {
        "project",
        "repository",
        "on-mismatch",
    }
    assert inputs["ref"]["default"] == ""
    assert action["outputs"]["matches"]["value"] == "${{ steps.names.outputs.matches }}"
    checkout, names = action["runs"]["steps"]
    assert names["id"] == "names"
    # The checkout jaws's own jobs use, so a bump of it moves both.
    assert checkout["uses"] == uses(job("ci.yml", "python"), "actions/checkout")["uses"]
    assert checkout["with"] == {
        "repository": "${{ inputs.repository }}",
        "ref": "${{ inputs.ref }}",
        "path": ".consumer",
        "sparse-checkout": "jaws.yaml\nlichess\n",
        "sparse-checkout-cone-mode": False,
    }
    assert names["env"] == {
        "PROJECT": "${{ inputs.project }}",
        "ON_MISMATCH": "${{ inputs.on-mismatch }}",
    }


def _names(
    tmp_path: Path, named: str, on_mismatch: str
) -> tuple[subprocess.CompletedProcess[str], str, str]:
    """Run platform-project-file's `names` for braveheart, with a .consumer/jaws.yaml that
    names `named`; the result, GITHUB_OUTPUT and the step summary."""
    consumer = tmp_path / ".consumer"
    consumer.mkdir()
    (consumer / "jaws.yaml").write_text(f"version: 1\nproject: {named}\n")
    summary = tmp_path / "summary.md"
    summary.write_text("")
    result, output = run_action_step(
        "platform-project-file",
        "names",
        cwd=tmp_path,
        env={
            "PROJECT": "braveheart",
            "ON_MISMATCH": on_mismatch,
            "GITHUB_STEP_SUMMARY": str(summary),
        },
    )
    return result, output, summary.read_text()


@needs_yq
@pytest.mark.parametrize("on_mismatch", ["skip", "refuse"])
def test_a_project_file_that_names_another_project_is_skipped_or_refused(
    tmp_path: Path, on_mismatch: str
) -> None:
    result, output, summary = _names(tmp_path, "other", on_mismatch)
    if on_mismatch == "skip":
        assert result.returncode == 0, result.stdout + result.stderr
        assert output.splitlines() == ["matches=false"]
        assert result.stdout.splitlines() == [
            "::warning::the project file names 'other', not 'braveheart'; "
            "the plan for braveheart is skipped"
        ]
        assert "`other`" in summary and "`braveheart`" in summary
    else:
        assert result.returncode == 1
        assert result.stdout.splitlines() == [
            "::error::the project file names 'other', not 'braveheart'; "
            "pass consumer-ref for a ref whose file names braveheart"
        ]
        assert output == ""


@needs_yq
@pytest.mark.parametrize("on_mismatch", ["skip", "refuse"])
def test_a_project_file_that_names_the_project_matches(tmp_path: Path, on_mismatch: str) -> None:
    result, output, summary = _names(tmp_path, "braveheart", on_mismatch)
    assert result.returncode == 0, result.stdout + result.stderr
    assert output.splitlines() == ["matches=true"]
    assert result.stdout == "" and summary == ""


def test_a_rule_other_than_skip_or_refuse_is_refused(tmp_path: Path) -> None:
    result, output, _ = _names(tmp_path, "braveheart", "warn")
    assert result.returncode != 0
    assert result.stdout.startswith("::error::on-mismatch "), result.stdout
    assert output == ""
