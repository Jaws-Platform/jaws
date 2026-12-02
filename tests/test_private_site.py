"""Private sites: the project file's `private_site` section, checked against the hub's entry,
and what is derived from the two."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from botocore.exceptions import ClientError

from jaws.errors import ConfigError, PreflightError
from jaws.private_site import (
    MAX_INVALIDATION_PATHS,
    PrivateSite,
    find_distribution,
    invalidation_paths,
    scan,
)
from jaws.project import Project
from jaws.settings import Settings, SyncSection
from jaws.site import Site, SiteConfig, private_site_refusal, site_config_from_text
from jaws.sync import LocalFile, SyncPlan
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


# -- the artifact -----------------------------------------------------------------

#: Headers no default shares, so a test can tell which one a file got.
HEADERS = SyncSection(
    cache_control="assets",
    html_cache_control="pages",
    immutable_cache_control="forever",
)


def _artifact(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_the_scan_gives_a_page_and_an_asset_their_headers(tmp_path: Path) -> None:
    dist = _artifact(
        tmp_path / "site",
        {
            "index.html": "<h1>home</h1>",
            "docs/index.html": "<h1>docs</h1>",
            "style.css": "body {}",
            "_astro/app.abc123.js": "1",
            # Only the top-level files/ is the mirrors' route: these deploy.
            "docs/files/a.pdf": "%PDF",
            "files.json": "{}",
        },
    )
    files = {item.rel_path: item for item in scan(dist, HEADERS)}
    assert sorted(files) == [
        "_astro/app.abc123.js",
        "docs/files/a.pdf",
        "docs/index.html",
        "files.json",
        "index.html",
        "style.css",
    ]
    assert files["index.html"].cache_control == "pages"
    assert files["docs/index.html"].cache_control == "pages"
    assert files["style.css"].cache_control == "assets"
    assert files["style.css"].content_type == "text/css; charset=utf-8"
    assert files["_astro/app.abc123.js"].cache_control == "assets", "a private site has none"


def test_the_scan_refuses_a_symbolic_link_to_a_file(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("a runner's file")
    dist = _artifact(tmp_path / "site", {"index.html": "<h1>home</h1>"})
    (dist / "notes.txt").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(PreflightError, match=r"notes\.txt is a symbolic link"):
        scan(dist, HEADERS)


def test_the_scan_refuses_a_symbolic_link_to_a_folder_without_following_it(
    tmp_path: Path,
) -> None:
    elsewhere = _artifact(tmp_path / "elsewhere", {"page.html": "<h1>outside</h1>"})
    dist = _artifact(tmp_path / "site", {"index.html": "<h1>home</h1>"})
    (dist / "docs").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(PreflightError, match="docs is a symbolic link") as raised:
        scan(dist, HEADERS)
    assert "page.html" not in str(raised.value), "a link is never followed"


def test_the_scan_refuses_every_file_under_files(tmp_path: Path) -> None:
    dist = _artifact(
        tmp_path / "site",
        {"index.html": "<h1>home</h1>", "files/x/y.html": "<h1>y</h1>", "files/a.pdf": "%PDF"},
    )
    with pytest.raises(PreflightError) as raised:
        scan(dist, HEADERS)
    message = str(raised.value)
    assert "files/a.pdf is under files/" in message
    assert "files/x/y.html is under files/" in message
    assert message.index("files/a.pdf") < message.index("files/x/y.html"), "sorted"
    assert "nothing was uploaded" in message


def test_the_scan_names_every_offending_path_at_once_sorted(tmp_path: Path) -> None:
    dist = _artifact(tmp_path / "site", {"index.html": "<h1>home</h1>", "files/a.pdf": "%PDF"})
    (dist / "z-link.html").symlink_to(dist / "index.html")
    (dist / "a-link").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(PreflightError) as raised:
        scan(dist, HEADERS)
    message = str(raised.value)
    named = [message.index(path) for path in ("a-link", "files/a.pdf", "z-link.html")]
    assert named == sorted(named)


def test_the_scan_refuses_an_artifact_without_index_html(tmp_path: Path) -> None:
    dist = _artifact(tmp_path / "site", {"style.css": "body {}"})
    with pytest.raises(PreflightError, match=r"does not contain index\.html"):
        scan(dist, HEADERS)


def test_the_scan_refuses_a_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(PreflightError, match="is not a directory"):
        scan(tmp_path / "missing", HEADERS)


# -- the invalidation ---------------------------------------------------------------


def _local(rel_path: str) -> LocalFile:
    return LocalFile(
        rel_path=rel_path,
        path=Path(rel_path),
        size=1,
        md5="0" * 32,
        content_type="text/html; charset=utf-8",
        cache_control="pages",
    )


def _plan(upload: Sequence[str] = (), delete: Sequence[str] = ()) -> SyncPlan:
    return SyncPlan(
        prefix="prod/",
        upload=[_local(name) for name in upload],
        skip=[_local("unchanged.html")],
        delete=sorted(f"prod/{name}" for name in delete),
    )


def test_a_changed_file_is_invalidated_by_its_own_path(logger: logging.Logger) -> None:
    assert invalidation_paths(_plan(upload=["about.html"]), logger) == ["/about.html"]
    assert invalidation_paths(_plan(upload=["docs/guide.html"]), logger) == ["/docs/guide.html"]


def test_a_deleted_key_is_invalidated_too(logger: logging.Logger) -> None:
    planned = _plan(upload=["about.html"], delete=["old.css"])
    assert invalidation_paths(planned, logger) == ["/about.html", "/old.css"]


@pytest.mark.parametrize(
    ("name", "paths"),
    [
        ("index.html", ["/", "/index.html"]),
        ("docs/index.html", ["/docs", "/docs/", "/docs/index.html"]),
        ("docs/v2/index.html", ["/docs/v2", "/docs/v2/", "/docs/v2/index.html"]),
        ("my docs/index.html", ["/my%20docs", "/my%20docs/", "/my%20docs/index.html"]),
    ],
    ids=["root", "folder", "nested", "encoded"],
)
def test_an_index_page_is_invalidated_as_visitors_request_it_too(
    logger: logging.Logger, name: str, paths: list[str]
) -> None:
    """The edge function rewrites `/docs/` and `/docs` to `/docs/index.html`, so a
    visitor's own URI is invalidated beside the page's key."""
    assert invalidation_paths(_plan(upload=[name]), logger) == paths
    assert invalidation_paths(_plan(delete=[name]), logger) == paths


def test_only_a_page_called_index_html_stands_for_its_folder(logger: logging.Logger) -> None:
    planned = _plan(upload=["docs/index.htm", "docs/my-index.html", "index.html.bak"])
    assert invalidation_paths(planned, logger) == [
        "/docs/index.htm",
        "/docs/my-index.html",
        "/index.html.bak",
    ]


@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("a b.html", "/a%20b.html"),
        ("café.html", "/caf%C3%A9.html"),
        ('u"<>#%{}|\\^[]`.html', "/u%22%3C%3E%23%25%7B%7D%7C%5C%5E%5B%5D%60.html"),
        ("tab\there.html", "/tab%09here.html"),
        ("x*.js", "/x*.js"),
        ("notes*", "/notes*"),
        ("a+b(1),;:@=&$!'.css", "/a+b(1),;:@=&$!'.css"),
    ],
    ids=[
        "space",
        "non-ascii as utf-8",
        "rfc 1738 unsafe",
        "control",
        "asterisk literal",
        "trailing asterisk",
        "reserved literal",
    ],
)
def test_a_path_encodes_what_cloudfront_asks_and_nothing_else(
    logger: logging.Logger, name: str, path: str
) -> None:
    """CloudFront's guide: encode non-ASCII and RFC 1738's unsafe characters, and no
    other, or the old copy is not invalidated. A `*` but the last is literal, and a
    last one only widens the invalidation."""
    assert invalidation_paths(_plan(upload=[name]), logger) == [path]
    assert invalidation_paths(_plan(delete=[name]), logger) == [path]


@pytest.mark.parametrize("name", ["a~b.html", "docs~/index.html", "what?.html"])
def test_a_key_no_invalidation_path_can_name_invalidates_everything(
    logger: logging.Logger, caplog: pytest.LogCaptureFixture, name: str
) -> None:
    """CloudFront takes no `~` in an invalidation path, encoded or not, and a `?` starts
    its query string: the whole deploy falls back to `/*`, saying why."""
    with caplog.at_level(logging.INFO, logger=logger.name):
        assert invalidation_paths(_plan(upload=["about.html", name]), logger) == ["/*"]
    assert name in caplog.text
    assert "/*" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=logger.name):
        assert invalidation_paths(_plan(delete=[name]), logger) == ["/*"]
    assert name in caplog.text


def test_nothing_changed_invalidates_nothing(logger: logging.Logger) -> None:
    assert invalidation_paths(_plan(), logger) == []


def test_past_the_limit_everything_is_invalidated(
    logger: logging.Logger, caplog: pytest.LogCaptureFixture
) -> None:
    assert MAX_INVALIDATION_PATHS == 100
    names = [f"page-{n:03}.html" for n in range(101)]
    at_limit = invalidation_paths(_plan(upload=names[:60], delete=names[60:100]), logger)
    assert at_limit == sorted(f"/{name}" for name in names[:100])
    with caplog.at_level(logging.INFO, logger=logger.name):
        assert invalidation_paths(_plan(upload=names[:60], delete=names[60:]), logger) == ["/*"]
    assert "101 paths" in caplog.text


def test_the_limit_counts_the_paths_a_visitor_requests(logger: logging.Logger) -> None:
    """33 index pages are 99 paths: one more file is 100, and one more page is 102."""
    pages = [f"d{n:02}/index.html" for n in range(34)]
    assert len(invalidation_paths(_plan(upload=[*pages[:33], "a.css"]), logger)) == 100
    assert invalidation_paths(_plan(upload=pages), logger) == ["/*"]


# -- the distribution ---------------------------------------------------------------

DOMAIN = "internal.example.com"


def _distribution(distribution_id: str, *aliases: str) -> dict[str, Any]:
    """A distribution's summary as ListDistributions gives it. CloudFront leaves
    `Items` out of an empty list."""
    listed: dict[str, Any] = {"Quantity": len(aliases)}
    if aliases:
        listed["Items"] = list(aliases)
    return {"Id": distribution_id, "Aliases": listed}


class _Distributions:
    """A CloudFront client that pages through `pages` of distribution summaries;
    a page of None is an empty listing, which holds no `Items`."""

    def __init__(self, *pages: list[dict[str, Any]] | None, fail: Exception | None = None) -> None:
        self.pages = pages
        self.fail = fail
        self.paginators: list[str] = []

    def get_paginator(self, name: str) -> _Distributions:
        self.paginators.append(name)
        return self

    def paginate(self) -> Iterator[dict[str, Any]]:
        for items in self.pages:
            listing: dict[str, Any] = {"Marker": "", "MaxItems": 100, "IsTruncated": False}
            listing["Quantity"] = len(items or [])
            if items is not None:
                listing["Items"] = items
            yield {"DistributionList": listing}
        if self.fail is not None:
            raise self.fail


def test_the_distribution_is_the_one_whose_aliases_hold_the_domain() -> None:
    cloudfront = _Distributions(
        [_distribution("E0OTHER", "www.example.com"), _distribution("E0NONE")],
        [_distribution("E1234567890ABC", "docs.example.com", DOMAIN)],
    )
    assert find_distribution(cloudfront, DOMAIN) == "E1234567890ABC"  # type: ignore[arg-type]
    assert cloudfront.paginators == ["list_distributions"]


def test_a_distribution_without_aliases_is_skipped() -> None:
    cloudfront = _Distributions(
        [{"Id": "E0NOALIASES"}, _distribution("E0EMPTY"), _distribution("E1234567890ABC", DOMAIN)]
    )
    assert find_distribution(cloudfront, DOMAIN) == "E1234567890ABC"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "pages",
    [[None], [[_distribution("E0OTHER", "www.example.com")], [_distribution("E0NONE")]]],
    ids=["no distribution at all", "none with the alias"],
)
def test_no_distribution_serving_the_domain_is_refused(
    pages: list[list[dict[str, Any]] | None],
) -> None:
    with pytest.raises(PreflightError) as raised:
        find_distribution(_Distributions(*pages), DOMAIN)  # type: ignore[arg-type]
    message = str(raised.value)
    assert f"no CloudFront distribution serves {DOMAIN}" in message
    assert "the hub's release builds it" in message


def test_two_distributions_serving_the_domain_are_refused() -> None:
    cloudfront = _Distributions(
        [_distribution("E1234567890ABC", DOMAIN)], [_distribution("E2SECONDONE", DOMAIN)]
    )
    with pytest.raises(PreflightError) as raised:
        find_distribution(cloudfront, DOMAIN)  # type: ignore[arg-type]
    message = str(raised.value)
    assert DOMAIN in message
    assert "E1234567890ABC" in message and "E2SECONDONE" in message


def test_a_listing_that_fails_is_named() -> None:
    denied = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "not authorized"}}, "ListDistributions"
    )
    cloudfront = _Distributions([_distribution("E0OTHER")], fail=denied)
    with pytest.raises(PreflightError, match=r"cloudfront:ListDistributions"):
        find_distribution(cloudfront, DOMAIN)  # type: ignore[arg-type]
