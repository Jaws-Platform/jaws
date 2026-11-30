"""jaws's own workflows after the takeover: its CI and its release. A hub plans, applies
and sweeps its platform; jaws reaches AWS only to publish its image (spec 6.8)."""

from __future__ import annotations

from typing import Any

from tests.workflow_steps import WORKFLOWS, required_checks, workflow_document

OWN = {"ci.yml", "release-please.yml"}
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
    names = {job["name"] for job in workflow_document("ci.yml")["jobs"].values()}
    assert required_checks() <= names
    assert not required_checks() & PLATFORM_CHECKS


def test_the_release_publishes_only_the_public_image() -> None:
    assert set(workflow_document("release-please.yml")["jobs"]) == {
        "release-please",
        "public-image-check",
        "public-image",
    }
