"""jaws's own workflows after the takeover: its CI and its release. A hub plans, applies
and sweeps its platform; jaws reaches AWS only to publish its image (spec 6.8)."""

from __future__ import annotations

from typing import Any

from tests.workflow_steps import WORKFLOWS, required_checks, workflow_document

OWN = {"ci.yml", "pr-title.yml", "release-please.yml"}
PLATFORM_CHECKS = {
    "Terraform plan",
    "Monitoring plan",
    "Email plan",
    "Data access plan",
    "Databricks projects",
}


def _triggers(name: str) -> set[str]:
    parsed = workflow_document(name)
    on: Any = parsed.get("on", parsed.get(True))
    return {on} if isinstance(on, str) else set(on)


def test_jaws_s_own_workflows_are_its_ci_and_its_release() -> None:
    own = {p.name for p in WORKFLOWS.glob("*.yml") if _triggers(p.name) - {"workflow_call"}}
    assert own == OWN
    assert not any("schedule" in _triggers(name) for name in OWN)


def test_they_reach_aws_only_to_publish() -> None:
    for name in OWN:
        for job_name, job in workflow_document(name)["jobs"].items():
            roles = [
                step["with"]["role-to-assume"]
                for step in job.get("steps", [])
                if str(step.get("uses", "")).startswith("aws-actions/configure-aws-credentials")
            ]
            expected = ["${{ vars.JAWS_PUBLISH_ROLE_ARN }}"] if job_name == "public-image" else []
            assert roles == expected, f"{name}: {job_name}"


def test_only_the_public_image_job_can_ask_for_an_oidc_token() -> None:
    """A composite action or a called workflow can assume a role as well as
    `configure-aws-credentials` can, and each needs the job's OIDC token. So the public image
    job is the only job of jaws's own that holds `id-token: write`, and each workflow and job
    spells its permissions as a mapping: no `write-all`, and nothing a job inherits but the
    workflow's empty grant."""
    for name in OWN:
        parsed = workflow_document(name)
        assert parsed.get("permissions") == {}, f"{name}: the workflow grants nothing"
        for job_name, job in parsed["jobs"].items():
            permissions = job.get("permissions")
            assert isinstance(permissions, dict), f"{name}: {job_name} spells its permissions"
            expected = "write" if job_name == "public-image" else None
            assert permissions.get("id-token") == expected, f"{name}: {job_name}"


def test_every_required_check_is_a_ci_job() -> None:
    names = {
        job["name"]
        for name in ("ci.yml", "pr-title.yml")
        for job in workflow_document(name)["jobs"].values()
    }
    assert required_checks() <= names
    assert not required_checks() & PLATFORM_CHECKS


def _pull_request_types(name: str) -> list[str]:
    parsed = workflow_document(name)
    on: Any = parsed.get("on", parsed.get(True))
    return list(on.get("pull_request", {}).get("types", [])) if isinstance(on, dict) else []


def test_only_the_pr_title_check_runs_again_when_a_pull_request_is_edited() -> None:
    """An edit to the title or the description would otherwise run every job of ci.yml again.
    Skipping ci.yml's jobs on `edited` would not do: a skipped job passes its required check
    and replaces a failed result for the same commit."""
    assert {name for name in OWN if "edited" in _pull_request_types(name)} == {"pr-title.yml"}
    assert [j["name"] for j in workflow_document("pr-title.yml")["jobs"].values()] == ["PR title"]


def test_the_foundation_s_tests_are_a_required_job_of_their_own() -> None:
    """So fmt, validate and tflint report without waiting for the test plans."""
    jobs = workflow_document("ci.yml")["jobs"]
    assert jobs["foundation-tests"]["name"] == "Foundation tests"
    assert "Foundation tests" in required_checks()
    runs = [str(step.get("run", "")) for step in jobs["terraform-static"]["steps"]]
    assert not any("terraform test" in run for run in runs)
    tests = [s for s in jobs["foundation-tests"]["steps"] if "terraform test" in str(s.get("run"))]
    assert [s.get("working-directory", "foundation") for s in tests] == [
        "foundation",
        "foundation/registry",
    ]


def test_tflint_runs_before_terraform_test() -> None:
    """A lint error fails in seconds, not after the test plans."""
    for job_name, found in workflow_document("ci.yml")["jobs"].items():
        runs = [str(step.get("run", "")) for step in found["steps"]]
        tests = [i for i, run in enumerate(runs) if "terraform test" in run]
        lints = [i for i, run in enumerate(runs) if "tflint --config" in run]
        if tests and lints:
            assert max(lints) < min(tests), job_name


def test_every_terraform_job_caches_its_providers() -> None:
    for job_name, found in workflow_document("ci.yml")["jobs"].items():
        steps = found["steps"]
        inits = [
            i
            for i, step in enumerate(steps)
            if str(step.get("uses", "")) == "./.github/actions/terraform-init"
            or "test-stack-plans.sh" in str(step.get("run", ""))
        ]
        if not inits:
            continue
        caches = [
            i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/cache@")
        ]
        assert len(caches) == 1 and caches[0] < min(inits), job_name
        assert steps[caches[0]]["with"]["path"] == "${{ env.TF_PLUGIN_CACHE_DIR }}", job_name
        assert "TF_PLUGIN_CACHE_DIR=" in str(steps[caches[0] - 1].get("run", "")), job_name


def test_the_release_publishes_only_the_public_image() -> None:
    assert set(workflow_document("release-please.yml")["jobs"]) == {
        "release-please",
        "public-image-check",
        "public-image",
    }
