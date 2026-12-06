"""The configurations the foundation's tests plan against.

`foundation/tests/foundation.tftest.hcl` plans the platform configuration
(tests/fixtures/platform/) as written, and a few states it isn't in: a ManagedBy no code
spells, a tag of the platform's own, no task runner, the Databricks host before its URL
is recorded, an admin role of another account, no monitoring section, a private
monitoring node, no email section, email with another sender and no DMARC reports,
another name root (acme) with the Databricks names left out so that they derive, a
second repository or a hub, a hub beside the old CLI image with a private site, and the account
registry grouped by organization. Each fixture under
`foundation/tests/fixtures/` is tests/fixtures/platform/ as one file
(`jaws.settings.load_document`) with a few values set; this test keeps them from drifting.

Regenerate after changing the fixture:

    uv run python -m tests.test_foundation_fixtures
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest
import yaml

from tests.conftest import REPO_ROOT, onboarded, repo_config

FIXTURES_DIR = REPO_ROOT / "foundation" / "tests" / "fixtures"


def _relabelled(config: dict[str, Any]) -> dict[str, Any]:
    """Values no code spells: the stacks must take them from the file."""
    config["context"]["managed_by"] = "jaws-relabelled"
    config["context"]["owner"] = "example-owner"
    config["platform"]["repositories"][0]["repository"] = "Example-Org/platform"
    config["dns"]["zone"] = "example.com"
    config["dns"]["txt_records"] = {"_example-challenge": ["example-token"]}
    onboarded(config)["main-site"]["production_publisher"] = "core"
    onboarded(config)["handbook"]["production_publisher"] = "core"
    return config


def _platform_tags(config: dict[str, Any]) -> dict[str, Any]:
    """A tag of the platform's own: the platform's stacks stamp it from the file."""
    config["context"]["tags"] = {"Department": "platform"}
    return config


def _no_task_runners(config: dict[str, Any]) -> dict[str, Any]:
    """No project may start a task instance."""
    for project in onboarded(config).values():
        project.pop("instance_types", None)
        project.pop("task_profiles", None)
    return config


def _awaiting_host(config: dict[str, Any]) -> dict[str, Any]:
    """Databricks before its shared host's URL is recorded (the first apply)."""
    config["databricks"]["shared_host_url"] = None
    return config


def _foreign_admin(config: dict[str, Any]) -> dict[str, Any]:
    """An admin role that is not in the primary account: the plan must stop."""
    primary = config["aws"]["accounts"][config["aws"]["primary"]]
    primary["admin_role_arn"] = primary["admin_role_arn"].replace(
        primary["account_id"], "111111111111"
    )
    return config


def _without_private_sites(config: dict[str, Any]) -> dict[str, Any]:
    """No private site: none onboarded, no mirror readers, and no mirror entry left empty."""
    for group in config["projects"].values():
        group["projects"] = {
            key: project
            for key, project in group["projects"].items()
            if project["type"] != "private-site"
        }
        for project in group["projects"].values():
            mirror = project.get("mirror")
            if mirror is None:
                continue
            mirror.pop("readers", None)
            if not mirror:
                del project["mirror"]
    return config


def _no_access(config: dict[str, Any]) -> dict[str, Any]:
    """A platform that does not manage Identity Center: no owner, so no person check, and
    no private site, whose users are people of aws.access."""
    config["aws"].pop("access")
    return _without_private_sites(config)


def _no_monitoring(config: dict[str, Any]) -> dict[str, Any]:
    """No monitoring section: no billing bucket, job, roles or state prefix."""
    config.pop("monitoring")
    return config


def _private_node(config: dict[str, Any]) -> dict[str, Any]:
    """A private monitoring node: no domain, so no record and no off-hours page."""
    config["monitoring"].pop("domain")
    return config


def _no_guardrails(config: dict[str, Any]) -> dict[str, Any]:
    """No monitoring.cost.guardrails: no AWS Budget, anomaly monitor or guard."""
    config["monitoring"]["cost"].pop("guardrails")
    return config


def _guardrails_tuned(config: dict[str, Any]) -> dict[str, Any]:
    """Guardrails with the budget off, sustained_vcpus on at its default hours,
    and the node's budget levels and forecast alert changed."""
    monitoring = config["monitoring"]
    monitoring["cost"]["guardrails"].update(
        {"budgets": False, "anomaly_detection": False, "sustained_vcpus": {"vcpus": 64}}
    )
    monitoring["thresholds"] = {"budget_spent_percent": {"warning": 90, "critical": 120}}
    monitoring.pop("alerts")
    return config


def _no_email(config: dict[str, Any]) -> dict[str, Any]:
    """No email section: no mail records in the zone and no email roles."""
    config.pop("email")
    return config


def _email_senders(config: dict[str, Any]) -> dict[str, Any]:
    """Another sender in SPF, and a DMARC policy with no reports address."""
    config["email"]["spf"] = {"include": ["mail.example.net"]}
    config["email"]["dmarc"] = {"policy": "quarantine"}
    return config


def _email_duplicate_apex(config: dict[str, Any]) -> dict[str, Any]:
    """The zone owner's apex already holds Zoho's verification value, which email adds
    too: the merged apex set must carry it once (the settings check refuses the entry)."""
    config["dns"]["txt_records"]["@"].append(config["email"]["zoho"]["verification"])
    return config


def _databricks_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Another name root, and Databricks without the names that follow it: the foundation
    derives them as the CLI does. Moves the root, the dataset bucket keys and the Slack
    channels to acme; the foundation and monitoring runs both use this fixture.
    The audit bucket stays explicit (acme-audit), so a stated name must win the merge."""
    config["context"]["name_root"] = "acme"
    for key in ("secret_parameter", "metastore_name"):
        config["databricks"].pop(key)
    config["databricks"]["audit_bucket"] = "acme-audit"
    # A dataset bucket is <name_root>-<project>-<dataset>, and the project file spells it.
    for group in config["projects"].values():
        for project in group["projects"].values():
            if "datasets" in project:
                project["datasets"] = {
                    name.replace("jaws-", "acme-", 1): dataset
                    for name, dataset in project["datasets"].items()
                }
    # The CLI refuses Slack channels outside /<name_root>/monitoring/.
    channels = config["monitoring"]["slack"]["channels"]
    for name, parameter in channels.items():
        channels[name] = parameter.replace("/jaws/monitoring/", "/acme/monitoring/", 1)
    return config


HUB_REPOSITORY = {
    "repository": "Example-Hub/platform",
    "owner_id": "10000099",
    "repository_id": "20000099",
}
HUB = {"repository": "Example-Hub/platform", "image": "jaws-platform"}


def _two_repositories(config: dict[str, Any]) -> dict[str, Any]:
    """A second repository trusted beside the platform's own."""
    config["platform"]["repositories"].append(dict(HUB_REPOSITORY))
    return config


def _hub(config: dict[str, Any]) -> dict[str, Any]:
    """The second repository is the hub: it also plans every site. No private site: beside
    the old CLI image (ecr.repository), a hub leaves the infra apply role nine of IAM's ten
    managed policies, no room for the private-site policies, so the plan would stop."""
    config = _two_repositories(config)
    config["platform"]["hub"] = dict(HUB)
    return _without_private_sites(config)


def _name_subjects(config: dict[str, Any]) -> dict[str, Any]:
    """Repositories that still issue GitHub's name subject form: the platform's own (but
    not the second one beside it), a site, a bot and a mirror keep it beside the
    immutable form."""
    config = _two_repositories(config)
    config["platform"]["repositories"][0]["trust_name_subject"] = True
    projects = config["projects"]["example-owner"]["projects"]
    projects["main-site"]["trust_name_subject"] = True
    projects["handbook"]["trust_name_subject"] = True
    bots = config["projects"]["Braveheart-Chess"]["projects"]
    bots["braveheart-bot"]["trust_name_subject"] = True
    return config


def _hub_not_trusted(config: dict[str, Any]) -> dict[str, Any]:
    """A hub that is not among platform.repositories: the plan must stop. No private site:
    beside the old CLI image, the hub leaves no room for its policies, which would stop the
    plan a second time."""
    config["platform"]["hub"] = dict(HUB)
    return _without_private_sites(config)


def _hub_image_outside_the_name_root(config: dict[str, Any]) -> dict[str, Any]:
    """A hub image the apply role may not create (not named <name_root>-*): the plan must stop."""
    config = _hub(config)
    config["platform"]["hub"]["image"] = "platform"
    return config


def _hub_image_is_the_cli_image(config: dict[str, Any]) -> dict[str, Any]:
    """A hub image named like ecr.repository: the plan must stop."""
    config = _hub(config)
    config["platform"]["hub"]["image"] = config["ecr"]["repository"]
    return config


def _hub_image_is_a_project_repository(config: dict[str, Any]) -> dict[str, Any]:
    """A hub image named like a bot project's repository (<name_root>-<key>): the plan must stop."""
    config = _hub(config)
    root = config["context"]["name_root"]
    key = "braveheart-bot"
    assert any(key in group["projects"] for group in config["projects"].values())
    config["platform"]["hub"]["image"] = f"{root}-{key}"
    return config


def _no_cli_image(config: dict[str, Any]) -> dict[str, Any]:
    """A hub, and no repository for the old jaws-cli image: the owner's shape. Its hub is
    built here, not by _hub, so it keeps the private site, for which it has room."""
    config = _two_repositories(config)
    config["platform"]["hub"] = dict(HUB)
    config["ecr"].pop("repository")
    return config


def _hub_and_cli_image_with_a_private_site(config: dict[str, Any]) -> dict[str, Any]:
    """A hub beside the old CLI image, with a private site: the infra apply role has no
    room for the private-site policies, so the plan must stop."""
    config = _two_repositories(config)
    config["platform"]["hub"] = dict(HUB)
    return config


def _no_image(config: dict[str, Any]) -> dict[str, Any]:
    """No repository for the old image and no hub: the plan must stop."""
    config["ecr"].pop("repository")
    return config


def _grouped_registry(config: dict[str, Any]) -> dict[str, Any]:
    """The registry grouped by GitHub organization (aws.organizations): the same accounts
    under Example-Org, named <organization>/<type>, and a second organization's pair."""
    aws = config["aws"]
    accounts = aws.pop("accounts")
    renamed = {name: f"Example-Org/{account['type']}" for name, account in accounts.items()}
    aws["organizations"] = {
        "Example-Org": {
            account.pop("type"): account for account in copy.deepcopy(accounts).values()
        },
        "Other-Org": {
            "development": {"account_id": "123456789012"},
            "production": {"account_id": "111122223333"},
        },
    }
    aws["primary"] = renamed[aws["primary"]]
    for user in aws["access"]["users"].values():
        user["grants"] = {renamed[name]: kinds for name, kinds in user["grants"].items()}
    return config


FIXTURES: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "relabelled.yaml": _relabelled,
    "platform-tags.yaml": _platform_tags,
    "no-task-runners.yaml": _no_task_runners,
    "awaiting-host.yaml": _awaiting_host,
    "foreign-admin.yaml": _foreign_admin,
    "no-access.yaml": _no_access,
    "no-monitoring.yaml": _no_monitoring,
    "private-node.yaml": _private_node,
    "no-guardrails.yaml": _no_guardrails,
    "guardrails-tuned.yaml": _guardrails_tuned,
    "no-email.yaml": _no_email,
    "email-senders.yaml": _email_senders,
    "email-duplicate-apex.yaml": _email_duplicate_apex,
    "databricks-defaults.yaml": _databricks_defaults,
    "two-repositories.yaml": _two_repositories,
    "hub.yaml": _hub,
    "name-subjects.yaml": _name_subjects,
    "hub-not-trusted.yaml": _hub_not_trusted,
    "hub-image-outside-the-name-root.yaml": _hub_image_outside_the_name_root,
    "hub-image-is-the-cli-image.yaml": _hub_image_is_the_cli_image,
    "hub-image-is-a-project-repository.yaml": _hub_image_is_a_project_repository,
    "no-cli-image.yaml": _no_cli_image,
    "hub-and-cli-image-with-a-private-site.yaml": _hub_and_cli_image_with_a_private_site,
    "no-image.yaml": _no_image,
    "grouped-registry.yaml": _grouped_registry,
}


def _expected(name: str) -> dict[str, Any]:
    return FIXTURES[name](copy.deepcopy(repo_config()))


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_a_foundation_fixture_is_the_config_with_its_few_changes(name: str) -> None:
    actual = yaml.safe_load((FIXTURES_DIR / name).read_text())
    assert actual == _expected(name), (
        f"{name} has drifted from tests/fixtures/platform/: "
        "uv run python -m tests.test_foundation_fixtures"
    )


def test_every_fixture_file_is_accounted_for() -> None:
    assert {p.name for p in FIXTURES_DIR.glob("*.yaml")} == set(FIXTURES)


if __name__ == "__main__":
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    for fixture in sorted(FIXTURES):
        header = (
            "# Generated from tests/fixtures/platform/ by tests/test_foundation_fixtures.py: "
            "do not edit.\n"
        )
        (FIXTURES_DIR / fixture).write_text(
            header + yaml.safe_dump(_expected(fixture), sort_keys=False)
        )
        print(f"wrote {FIXTURES_DIR / fixture}")
