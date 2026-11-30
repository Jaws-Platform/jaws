"""Mirror projects: the project file's `mirror` section and what is derived from it."""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from jaws.errors import ConfigError
from jaws.mirror import Mirror
from jaws.settings import Settings
from jaws.site import SiteConfig, site_config_from_text
from tests.conftest import FIXTURES

BASE: dict[str, Any] = {
    "version": 1,
    "project": "handbook",
    "repository": "example-owner/handbook",
    "tags": {
        "Project": "handbook",
        "Environment": "prod",
        "Repository": "example-owner/handbook",
        "Owner": "example-owner",
    },
    "mirror": {"paths": ["documents/"]},
}


def _config(**changes: Any) -> SiteConfig:
    return site_config_from_text(yaml.safe_dump({**BASE, **changes}), "jaws.yaml")


def _named(project: str, repository: str) -> SiteConfig:
    tags = {**BASE["tags"], "Project": project, "Repository": repository}
    return _config(project=project, repository=repository, tags=tags)


# -- the file -------------------------------------------------------------------


def test_a_file_with_a_mirror_section_is_a_mirror() -> None:
    config = _config()
    assert config.kind == "mirror"
    assert config.mirror is not None
    assert config.mirror.paths == ("documents/",)


def test_the_fixture_is_a_mirror() -> None:
    text = (FIXTURES / "mirrors" / "handbook.yaml").read_text()
    assert site_config_from_text(text, "handbook.yaml").kind == "mirror"


@pytest.mark.parametrize(
    "extra",
    [
        {"domain": "handbook.example.com"},
        {"site": {"output_dir": "site"}},
        {"dev": {"domain": "dev.handbook.example.com"}},
        {"preview": {"enabled": False}},
        {
            "components": [
                {"kind": "dataset", "name": "a", "bucket": "jaws-handbook-a", "prefix": "data/"}
            ]
        },
    ],
    ids=["domain", "site", "dev", "preview", "components"],
)
def test_a_mirror_has_nothing_beside_its_section(extra: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="a mirror project has only its mirror section"):
        _config(**extra)


def test_a_mirror_names_at_least_one_folder() -> None:
    with pytest.raises(ConfigError, match=r"mirror\.paths"):
        _config(mirror={"paths": []})


def test_a_mirror_may_name_several_folders() -> None:
    config = _config(mirror={"paths": ["documents/", "handbook/policies/"]})
    assert config.mirror is not None
    assert config.mirror.paths == ("documents/", "handbook/policies/")


@pytest.mark.parametrize(
    ("paths", "message"),
    [
        (["/documents/"], "must be relative"),
        (["documents"], "must end in /"),
        (["documents/../secrets/"], r"may not hold a `\.\.` segment"),
        (["./documents/"], r"may not hold a `\.` segment"),
        (["/"], "must be relative"),
        (["./"], r"may not hold a `\.` segment"),
        (["documents//legal/"], "may not hold an empty segment"),
        (["documents/", "documents/legal/"], "overlap"),
        (["documents/legal/", "documents/"], "overlap"),
        (["documents/", "documents/"], "overlap"),
    ],
    ids=[
        "absolute",
        "no-slash",
        "parent",
        "current",
        "root",
        "dot-root",
        "empty-segment",
        "nested",
        "nested-reversed",
        "twice",
    ],
)
def test_each_path_is_a_folder_of_the_repository(paths: list[str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        _config(mirror={"paths": paths})


def test_a_folder_whose_name_starts_like_another_does_not_overlap_it() -> None:
    config = _config(mirror={"paths": ["doc/", "documents/"]})
    assert config.mirror is not None
    assert config.mirror.paths == ("doc/", "documents/")


# -- what is derived ------------------------------------------------------------


def test_names_follow_the_name_root_and_the_project(settings: Settings) -> None:
    mirror = Mirror.from_config(_config(), settings)
    assert mirror.project == "handbook"
    assert mirror.bucket == "jaws-handbook-mirror"
    assert mirror.role_name("plan") == "jaws-handbook-ci-plan"
    assert mirror.role_name("sync") == "jaws-handbook-ci-sync"
    assert mirror.paths == ("documents/",)
    assert mirror.region == settings.state.region
    assert mirror.expire_noncurrent_days is None
    assert mirror.retention == "nothing expires"


def test_the_hub_s_entry_decides_the_retention(settings: Settings) -> None:
    mirror = Mirror.from_config(_named("field-notes", "example-owner/field-notes"), settings)
    assert mirror.expire_noncurrent_days == 365
    assert mirror.retention == "old versions expire after 365 days"


def test_a_site_file_is_not_a_mirror(settings: Settings) -> None:
    text = (FIXTURES / "sites" / "guitar-knowledge-base.yaml").read_text()
    with pytest.raises(ConfigError, match="is a site project, not a mirror"):
        Mirror.from_config(site_config_from_text(text, "jaws.yaml"), settings)


def test_a_mirror_must_be_onboarded(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="project 'wiki' is not onboarded"):
        Mirror.from_config(_named("wiki", "example-owner/wiki"), settings)


def test_a_mirror_must_be_onboarded_as_a_mirror(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="is onboarded as a research project"):
        Mirror.from_config(_named("pi-prover", "Pi-Mathematical-Reasoning/pi"), settings)


def test_the_file_s_repository_is_the_onboarded_one(settings: Settings) -> None:
    with pytest.raises(
        ConfigError, match=r"repository must be 'example-owner/handbook'.*'intruder/handbook'"
    ):
        Mirror.from_config(_named("handbook", "intruder/handbook"), settings)


def test_a_mirror_file_cannot_state_a_platform_tag(settings: Settings) -> None:
    tagged = settings.model_copy(
        update={"context": settings.context.model_copy(update={"tags": {"Department": "ops"}})}
    )
    config = _config(tags={**BASE["tags"], "Department": "ops"})
    with pytest.raises(ConfigError, match=r"tags\.Department is set by jaws"):
        Mirror.from_config(config, tagged)
