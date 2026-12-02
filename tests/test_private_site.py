"""Private sites: the project file's `private_site` section, checked against the hub's entry,
and what is derived from the two."""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from jaws.errors import ConfigError
from jaws.private_site import PrivateSite
from jaws.project import Project
from jaws.settings import Settings
from jaws.site import Site, SiteConfig, private_site_refusal, site_config_from_text
from tests.conftest import FIXTURES, project_entry

BASE: dict[str, Any] = {
    "version": 1,
    "project": "internal",
    "repository": "example-owner/internal",
    "tags": {
        "Project": "internal",
        "Environment": "prod",
        "Repository": "example-owner/internal",
        "Owner": "example-owner",
    },
    "private_site": {},
}


def _config(**changes: Any) -> SiteConfig:
    return site_config_from_text(yaml.safe_dump({**BASE, **changes}), "jaws.yaml")


def _named(project: str, repository: str) -> SiteConfig:
    tags = {**BASE["tags"], "Project": project, "Repository": repository}
    return _config(project=project, repository=repository, tags=tags)


def _with_platform_tags(settings: Settings, tags: dict[str, str]) -> Settings:
    return settings.model_copy(
        update={"context": settings.context.model_copy(update={"tags": tags})}
    )


# -- the file -------------------------------------------------------------------


def test_the_fixture_is_a_private_site() -> None:
    text = (FIXTURES / "private-sites" / "internal.yaml").read_text()
    assert site_config_from_text(text, "internal.yaml").kind == "private-site"


def test_the_stack_commands_refuse_a_private_site(settings: Settings) -> None:
    refusal = private_site_refusal("internal")
    assert refusal == (
        "internal is a private site: the foundation builds it, so this command does not "
        "apply. Use `jaws private-site deploy`"
    )
    for view in (Site, Project):
        with pytest.raises(ConfigError) as raised:
            view.from_config(_config(), settings)
        assert str(raised.value) == refusal


# -- what is derived ------------------------------------------------------------


def test_names_follow_the_name_root_and_the_project(settings: Settings) -> None:
    site = PrivateSite.from_config(_config(), settings)
    assert site.project == "internal"
    assert site.bucket == "jaws-internal"
    assert site.sync_role == "jaws-internal-ci-sync"
    assert site.domain == "internal.example.com"
    assert site.url == "https://internal.example.com"
    assert site.region == settings.state.region
    assert site.sync_settings == settings.sync


def test_the_domain_is_the_hub_s(settings: Settings) -> None:
    """The file states no domain: the site serves at the one its entry names."""
    raw = settings.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    project_entry(raw, "internal")["domain"] = "team.example.com"
    site = PrivateSite.from_config(_config(), Settings.model_validate(raw))
    assert site.domain == "team.example.com"
    assert site.url == "https://team.example.com"


def test_the_model_is_frozen(settings: Settings) -> None:
    site = PrivateSite.from_config(_config(), settings)
    with pytest.raises(Exception, match="frozen"):
        site.bucket = "jaws-other"


# -- against the hub's entry ------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "kind"),
    [("sites/guitar-knowledge-base.yaml", "site"), ("mirrors/handbook.yaml", "mirror")],
    ids=["site", "mirror"],
)
def test_another_kind_of_file_is_not_a_private_site(
    settings: Settings, fixture: str, kind: str
) -> None:
    config = site_config_from_text((FIXTURES / fixture).read_text(), "jaws.yaml")
    with pytest.raises(ConfigError, match=f"is a {kind} project, not a private site"):
        PrivateSite.from_config(config, settings)


def test_a_private_site_must_be_onboarded(settings: Settings) -> None:
    with pytest.raises(
        ConfigError,
        match=r"project 'wiki' is not onboarded: add it to config/projects\.yaml under its "
        r"GitHub owner, with `type: private-site`",
    ):
        PrivateSite.from_config(_named("wiki", "example-owner/wiki"), settings)


def test_a_private_site_must_be_onboarded_as_a_private_site(settings: Settings) -> None:
    with pytest.raises(
        ConfigError,
        match=r"project 'handbook' is onboarded as a mirror project in config/projects\.yaml, "
        "not a private site",
    ):
        PrivateSite.from_config(_named("handbook", "example-owner/handbook"), settings)


def test_the_file_s_repository_is_the_onboarded_one(settings: Settings) -> None:
    with pytest.raises(
        ConfigError, match=r"repository must be 'example-owner/internal'.*'intruder/internal'"
    ):
        PrivateSite.from_config(_named("internal", "intruder/internal"), settings)


def test_a_private_site_file_cannot_state_a_platform_tag(settings: Settings) -> None:
    tagged = _with_platform_tags(settings, {"Department": "ops"})
    config = _config(tags={**BASE["tags"], "Department": "ops"})
    with pytest.raises(ConfigError, match=r"tags\.Department is set by jaws"):
        PrivateSite.from_config(config, tagged)


def test_every_problem_is_named_at_once(settings: Settings) -> None:
    tagged = _with_platform_tags(settings, {"Department": "ops"})
    config = _config(
        repository="intruder/internal",
        tags={**BASE["tags"], "Repository": "intruder/internal", "Department": "ops"},
    )
    with pytest.raises(ConfigError, match=r"tags\.Department is set by jaws.*; repository must be"):
        PrivateSite.from_config(config, tagged)
