"""One Dockerfile builds one image.

`generic` is Jaws's image, with no configuration inside (spec 6.3). A platform's image adds
its own. CI builds it; the release publishes it as the public image
(tests/test_public_image.py).
"""

from __future__ import annotations

import re

from jaws.stack import IMAGE_PLUGIN_DIR, IMAGE_STACKS_ROOT
from tests.conftest import REPO_ROOT

DOCKERFILE = REPO_ROOT / "Dockerfile"
#: A tag cut before the generic image: one stage, config/ baked in (v0.80.1 and earlier).
OLD_DOCKERFILE = 'FROM python:3.13-alpine\nCOPY config /etc/jaws/config\nENTRYPOINT ["jaws"]\n'


def _stages() -> list[tuple[str, list[str]]]:
    """Each stage's FROM line and its instructions, continuation lines joined,
    comments and blank lines dropped."""
    stages: list[tuple[str, list[str]]] = []
    pending = ""
    for raw in DOCKERFILE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending = f"{pending} {line[:-1].strip()}".strip()
            continue
        instruction = f"{pending} {line}".strip()
        pending = ""
        if instruction.startswith("FROM "):
            stages.append((instruction, []))
        elif stages:
            stages[-1][1].append(instruction)
    return stages


def _stage(name: str) -> list[str]:
    """The instructions of the stage whose FROM line ends in `AS <name>`."""
    return next(body for line, body in _stages() if line.endswith(f" AS {name}"))


def test_the_default_target_is_the_generic_image() -> None:
    assert _stages()[-1] == ("FROM generic", [])


def test_the_generic_image_holds_no_configuration() -> None:
    assert not [
        i
        for i in _stage("generic")
        if "/etc/jaws" in i or i.split()[:2] in (["COPY", "config"], ["COPY", "datasets"])
    ]


def test_the_image_carries_no_configuration() -> None:
    text = DOCKERFILE.read_text()
    assert "AS generic" in text
    for gone in ("AS jaws-cli", "COPY config", "COPY datasets"):
        assert gone not in text, gone


#: The platform's own stacks, at the repository root; the project stacks are stacks/*.
PLATFORM_STACKS = ("foundation", "monitoring", "data-access", "identity", "accounts")


def test_the_image_ships_every_stack_where_the_cli_looks() -> None:
    build = _stage("build")
    assert f"COPY stacks {IMAGE_STACKS_ROOT}" in build
    assert all(f"COPY {s} {IMAGE_STACKS_ROOT}/{s}" in build for s in PLATFORM_STACKS)
    loops = [i for i in build if i.startswith("RUN for ")]
    assert len(loops) == 1
    assert f"{IMAGE_STACKS_ROOT}/*/" in loops[0]
    assert f"terraform providers mirror {IMAGE_PLUGIN_DIR}" in loops[0]
    project_stacks = {p.name for p in (REPO_ROOT / "stacks").iterdir()}
    assert not set(PLATFORM_STACKS) & project_stacks, (
        "a platform stack would shadow a project stack"
    )


def test_the_build_context_keeps_backends_lock_files_and_stack_tests_out() -> None:
    """A backend names a platform's state bucket (`jaws platform` writes the platform
    stacks' from `state`), and the stacks' tests/ hold fixtures: neither may reach the
    public image."""
    ignored = set((REPO_ROOT / ".dockerignore").read_text().split())
    assert {
        "**/backend",
        "**/tests",
        "**/.terraform",
        "**/.terraform.lock.hcl",
    } <= ignored
    assert not ignored & {"stacks", *PLATFORM_STACKS, "config", "datasets", "src"}


#: Services whose model the image leaves out on purpose: the check that reads it
#: skips when the model is missing (DBX-LIVE-008, jaws.checks.databricks_live).
UNSHIPPED_MODELS = {"service-quotas"}


def _kept_models() -> set[str]:
    """The botocore service models the build keeps: the `! -name` list of its prune."""
    prune = next(i for i in _stage("build") if i.startswith("RUN ") and "/botocore/data" in i)
    return set(re.findall(r"! -name (\S+)", prune))


def _client_services() -> set[str]:
    """Every service a boto3 client of the CLI is made for: `<session>.client("<svc>")`."""
    sources = (REPO_ROOT / "src" / "jaws").rglob("*.py")
    calls = re.compile(r"\.client\(\s*([^\s)][^,)]*)")
    found: set[str] = set()
    for path in sources:
        for argument in calls.findall(path.read_text()):
            literal = re.fullmatch(r"\"([a-z0-9-]+)\"", argument.strip())
            assert literal, f"{path}: a client of {argument} names no service literally"
            found.add(literal[1])
    return found


def test_the_image_keeps_the_model_of_every_service_the_cli_calls() -> None:
    """The build prunes botocore's models; a client of a pruned service raises
    UnknownServiceError in the image, and in every hub image built FROM it."""
    services = _client_services()
    assert {"sso-admin", "identitystore", "ce", "s3", "sts", "route53"} <= services
    missing = services - UNSHIPPED_MODELS - _kept_models()
    assert not missing, f"the Dockerfile prunes the models of {sorted(missing)}"
    assert not UNSHIPPED_MODELS & _kept_models()
