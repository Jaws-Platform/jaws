"""`jaws` is the product: a platform's own configuration, datasets and roots live in its hub.

The owner's configuration (`config/`), onboarded datasets (`datasets/`), the owner's
roots (`owner-access/`, `billing-export/`) and the platform stacks' backends left with
the hub split. A hub's image holds its configuration and datasets, and `jaws platform`
writes each platform stack's backend from `state`.
"""

from __future__ import annotations

from tests.conftest import REPO_ROOT

WORKFLOWS = REPO_ROOT / ".github" / "workflows"
BACKENDS = (
    "foundation/backend",
    "monitoring/backend",
    "data-access/backend",
    "identity/backend",
    "accounts/backend",
)


def test_the_owner_s_platform_is_not_in_the_product() -> None:
    owned = ("config", "datasets", "owner-access", "billing-export", *BACKENDS)
    assert [path for path in owned if (REPO_ROOT / path).exists()] == []


def test_no_workflow_names_an_owner_s_folder() -> None:
    """Names only on failure: pytest would otherwise print the workflow's text."""
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text()
        named = "owner-access" in text or "billing-export" in text
        assert not named, path.name
