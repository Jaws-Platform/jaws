"""No CI role gains Identity Center or management-account access (spec 2's anti-goal).

The foundation's CI roles take their permissions only as managed policies from
jaws-ci's `ci-policies` catalog, named `<family>/<policy>`. This pins the policies
they may take, so a new one is a reviewed change to `KNOWN_POLICIES`.
"""

from __future__ import annotations

import re

from tests.conftest import REPO_ROOT

#: Every catalog policy the foundation's roles take. None reaches IAM Identity Center
#: or AWS Organizations.
KNOWN_POLICIES = frozenset(
    {
        "compute/manage",
        "compute/read",
        "container/manage",
        "container/read",
        "container/release",
        "container/schedule",
        "databricks/manage",
        "databricks/read",
        "dataset/manage",
        "dataset/read",
        "ecr-public/pull",
        "ecr/pull",
        "ecr/push",
        "email/manage",
        "email/read",
        "foundation/manage",
        "foundation/read",
        "mirror/read",
        "mirror/sync",
        "monitoring/backup",
        "monitoring/config",
        "monitoring/functions",
        "monitoring/node",
        "monitoring/off-hours-page",
        "monitoring/read",
        "private-site/deploy",
        "private-site/manage",
        "private-site/read",
        "static-site/deploy",
        "static-site/previews",
        "static-site/read",
        "task/launch",
        "task/manage",
        "task/read",
        "task/records",
        "tfstate/read",
        "tfstate/write",
    }
)
_POLICY = re.compile(r'"([a-z0-9-]+/[a-z0-9-]+)"')


def test_the_ci_roles_take_only_known_catalog_policies() -> None:
    """A new policy family is a reviewed change to KNOWN_POLICIES, and none may reach
    IAM Identity Center or AWS Organizations: no CI role may administer the owner's
    access or the organization's management account. versions.tf names providers,
    not policies."""
    found = {
        name
        for path in sorted((REPO_ROOT / "foundation").glob("*.tf"))
        if path.name != "versions.tf"
        for name in _POLICY.findall(path.read_text())
    }
    assert found, "no catalog policy found: the search no longer matches the roles"
    assert sorted(found - KNOWN_POLICIES) == []
