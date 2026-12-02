"""`jaws config projects`: the project list a hub's workflows read."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from jaws import cli
from tests.conftest import CONFIG_DIR

runner = CliRunner()

#: The fixture's projects of each type, in the fixture's order.
BOT_AND_RESEARCH = [
    {"project": "braveheart", "repository": "Braveheart-Chess/braveheart", "type": "research"},
    {
        "project": "braveheart-bot",
        "repository": "Braveheart-Chess/braveheart-lichess-bot",
        "type": "bot",
    },
    {
        "project": "braveheart-selfplay",
        "repository": "Braveheart-Chess/braveheart-selfplay",
        "type": "research",
    },
    {
        "project": "braveheart-trainer",
        "repository": "Braveheart-Chess/braveheart-trainer",
        "type": "research",
    },
    {
        "project": "pi-benchmarks",
        "repository": "Pi-Mathematical-Reasoning/pi-benchmarks",
        "type": "research",
    },
    {"project": "pi-prover", "repository": "Pi-Mathematical-Reasoning/pi", "type": "research"},
    {
        "project": "prog-strength-archive",
        "repository": "Prog-Strength/prog-strength-archive",
        "type": "research",
    },
]
DATABRICKS = [
    {
        "project": "braveheart-databricks",
        "repository": "Braveheart-Chess/braveheart-databricks",
        "type": "databricks",
    },
]
SITES = [
    {"project": "main-site", "repository": "example-owner/site", "type": "site"},
    {
        "project": "cs-survival-guide",
        "repository": "example-owner/cs-survival-guide",
        "type": "site",
    },
    {
        "project": "guitar-knowledge-base",
        "repository": "example-owner/guitar-knowledge-base",
        "type": "site",
    },
]


MIRRORS = [
    {"project": "handbook", "repository": "example-owner/handbook", "type": "mirror"},
    {"project": "field-notes", "repository": "example-owner/field-notes", "type": "mirror"},
]
PRIVATE_SITES = [
    {"project": "internal", "repository": "example-owner/internal", "type": "private-site"},
]


@pytest.mark.parametrize(
    ("types", "expected"),
    [
        (["bot", "research"], BOT_AND_RESEARCH),
        (["databricks"], DATABRICKS),
        (["site"], SITES),
        (["mirror"], MIRRORS),
        (["private-site"], PRIVATE_SITES),
    ],
)
def test_config_projects_lists_the_fixture_s_projects_of_the_given_types(
    types: list[str], expected: list[dict[str, str]]
) -> None:
    result = runner.invoke(cli.app, ["--config", str(CONFIG_DIR), "config", "projects", *types])
    assert result.exit_code == 0, result.output
    listed = json.loads(result.stdout)
    assert listed == expected
    assert result.stdout.strip() == json.dumps(listed, separators=(",", ":"))


def test_a_private_site_is_listed_only_as_a_private_site() -> None:
    others = ["site", "bot", "research", "databricks", "mirror"]
    result = runner.invoke(cli.app, ["--config", str(CONFIG_DIR), "config", "projects", *others])
    assert result.exit_code == 0, result.output
    listed = json.loads(result.stdout)
    assert listed and "internal" not in {entry["project"] for entry in listed}


def test_config_projects_refuses_an_unknown_type() -> None:
    result = runner.invoke(cli.app, ["--config", str(CONFIG_DIR), "config", "projects", "app"])
    assert result.exit_code == 2
    assert (
        "unknown project type: app (site, bot, research, databricks, mirror or private-site)"
        in result.output
    )
