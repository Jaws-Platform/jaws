"""The reusable container-release workflow: the platform's identity, role and configuration."""

from __future__ import annotations

from typing import Any

import yaml

from tests.conftest import REPO_ROOT

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "container-release.yml"


def _workflow() -> dict[Any, Any]:
    data: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text())
    return data


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow()["jobs"]["release"]["steps"]
    return steps


def _index(predicate: Any) -> int:
    return next(i for i, s in enumerate(_steps()) if predicate(s))


def _step(step_id: str) -> dict[str, Any]:
    return _steps()[_index(lambda s: s.get("id") == step_id)]


def _credentials() -> int:
    return _index(lambda s: "configure-aws-credentials" in s.get("uses", ""))


def test_it_takes_the_platform_s_identity() -> None:
    inputs = _workflow()[True]["workflow_call"]["inputs"]
    for name in ("platform-image", "account-id", "name-root"):
        assert inputs[name]["required"] is True and inputs[name]["type"] == "string"
        assert "default" not in inputs[name]


def test_in_a_hub_the_release_role_comes_from_the_platform_s_identity() -> None:
    platform = _step("platform")
    assert "if" not in platform
    assert platform["uses"] == "./.jaws-tool/.github/actions/platform-role"
    assert platform["with"] == {
        "platform-image": "${{ inputs.platform-image }}",
        "account-id": "${{ inputs.account-id }}",
        "name-root": "${{ inputs.name-root }}",
        "role": "release",
        "project": "${{ inputs.project }}",
        "role-arn": "${{ inputs.release-role-arn }}",
    }
    assert not [s for s in _steps() if s.get("id") == "role"]
    creds = _steps()[_credentials()]
    assert creds["with"]["role-to-assume"] == "${{ steps.platform.outputs.arn }}"


def test_in_a_hub_the_cli_reads_the_platform_image_s_configuration() -> None:
    image = _index(lambda s: s.get("id") == "image")
    reconcile = _index(lambda s: s.get("name") == "jaws bot reconcile")
    assert _credentials() < image < reconcile
    assert "if" not in _steps()[image]
    assert _steps()[image]["uses"] == "./.jaws-tool/.github/actions/platform-image"
    assert _steps()[image]["with"]["extract"] == ".jaws-platform"
    step = _steps()[reconcile]
    assert '--config "$JAWS_TOOL_CONFIG"' in step["run"]
    assert step["env"]["JAWS_INFRA_ROOT"] == "${{ steps.image.outputs.infra-root }}"
    assert step["env"]["JAWS_PLATFORM_COMMIT"] == "${{ steps.image.outputs.platform-commit }}"
    assert step["env"]["JAWS_PLATFORM_SOURCE"] == "${{ steps.image.outputs.platform-source }}"
    assert _workflow()["jobs"]["release"]["env"]["JAWS_TOOL_CONFIG"] == ".jaws-platform/config"


def test_the_release_role_override_is_optional_and_reaches_platform_role() -> None:
    """Given, `release-role-arn` is what `platform-role` assumes in place of the role the
    identity names (tests/test_platform_actions.py runs that step both ways); empty, the
    identity builds the role."""
    override = _workflow()[True]["workflow_call"]["inputs"]["release-role-arn"]
    assert override["required"] is False and override["default"] == ""
    assert _step("platform")["with"]["role-arn"] == "${{ inputs.release-role-arn }}"
    assert _steps()[_credentials()]["with"]["role-to-assume"] == (
        "${{ steps.platform.outputs.arn }}"
    )
