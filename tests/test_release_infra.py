"""Jaws's release infrastructure (release-infra/) stays the owner's.

The root creates the ECR Public repository and the one role that pushes to it
and prunes it, in the production account (spec 6.8, ruling 14), applied only by
the owner. No workflow assumes a role for it, and no foundation role or state
prefix names it. A project registered under its key would get its state prefix.
It reads nothing outside its folder, and its checks read nothing else: they
compare it with itself and with GitHub's own environment, never with `config/`.
A failure names the field, never the value.
"""

from __future__ import annotations

import os
import re

import pytest

from tests.conftest import REPO_ROOT, onboarded, repo_config
from tests.workflow_steps import hcl_values, job, required_checks, workflows_that_only_check

RESERVED = "release-infra"
ROOT = REPO_ROOT / RESERVED


def test_no_project_is_registered_under_the_release_infra_key() -> None:
    """The fixture's registry; the hub checks the owner's."""
    assert RESERVED not in onboarded(repo_config()), (
        f"`{RESERVED}` is reserved: its CI roles would get the publishing infrastructure's state"
    )


def test_its_state_has_its_own_prefix() -> None:
    values = hcl_values(ROOT / "backend" / "prod.hcl")
    assert values["key"] == f"project={RESERVED}/env=prod/{RESERVED}-prod.tfstate"
    assert values["region"] == "us-east-1"
    assert sorted(p.name for p in (ROOT / "backend").iterdir()) == ["prod.hcl"]


def test_ci_never_plans_or_applies_release_infra() -> None:
    assert workflows_that_only_check(RESERVED) == ["ci.yml"]


def test_its_ci_check_is_required() -> None:
    check = "Release infrastructure validate, tflint, test"
    assert job("ci.yml", "release-infra-stack")["name"] == check
    assert check in required_checks()


def test_no_foundation_role_or_state_prefix_names_release_infra() -> None:
    for path in sorted((REPO_ROOT / "foundation").glob("*.tf")):
        text = path.read_text()
        assert f"project={RESERVED}" not in text, path.name
        assert RESERVED not in text, path.name


def test_it_reads_nothing_outside_its_folder() -> None:
    for path in sorted(ROOT.glob("*.tf")):
        assert "../" not in path.read_text(), path.name


def test_it_never_enters_the_image() -> None:
    assert RESERVED in (REPO_ROOT / ".dockerignore").read_text().splitlines()


def _main_tf() -> str:
    return (ROOT / "main.tf").read_text()


def test_its_state_is_in_its_own_account_s_bucket() -> None:
    account_ids = re.findall(r'account_id\s*=\s*"(\d{12})"', _main_tf())
    if len(account_ids) != 1:
        pytest.fail("release-infra/main.tf does not name one 12-digit account_id", pytrace=False)
    if (
        hcl_values(ROOT / "backend" / "prod.hcl")["bucket"]
        != f"jaws-terraform-state-{account_ids[0]}"
    ):
        pytest.fail(
            "release-infra/backend/prod.hcl's bucket is not jaws-terraform-state-<its account_id>",
            pytrace=False,
        )


def _local_repository() -> dict[str, str]:
    """The `name`, `owner_id` and `repository_id` inside `local.repository`."""
    block = re.search(r"repository\s*=\s*\{([^}]*)\}", _main_tf())
    assert block, "main.tf has no local.repository"
    return dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', block.group(1)))


def test_it_trusts_this_repository() -> None:
    found = _local_repository()
    if found.get("name") != "Jaws-Platform/jaws":
        pytest.fail(
            "release-infra/main.tf's local.repository.name is not Jaws-Platform/jaws", pytrace=False
        )
    if os.environ.get("GITHUB_REPOSITORY") != "Jaws-Platform/jaws":
        pytest.skip("GitHub's own IDs are known only to a run in Jaws-Platform/jaws")
    for field, variable in (
        ("owner_id", "GITHUB_REPOSITORY_OWNER_ID"),
        ("repository_id", "GITHUB_REPOSITORY_ID"),
    ):
        if found.get(field) != os.environ.get(variable):
            pytest.fail(
                f"release-infra/main.tf's local.repository.{field} differs from {variable}",
                pytrace=False,
            )


def test_the_publishing_role_is_outside_jaws_s_name_root() -> None:
    """The foundation's apply role manages every jaws-* role (AGENTS.md).

    A role named inside that root would be one that role could reshape.
    """
    module = _main_tf().split('module "publish_role"', 1)[1]
    name = re.search(r'\bname\s*=\s*"([^"]*)"', module)
    assert name, "main.tf's publish_role has no name"
    assert name.group(1) == "release-infra-publish"
    assert not name.group(1).startswith("jaws-")
