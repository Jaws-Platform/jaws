"""The CLI on a private site's project file: validate, `private-site deploy`, and the
commands that refuse it."""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws
from typer.testing import CliRunner

from jaws import cli
from tests.conftest import FIXTURES, fixture_config, write_config

runner = CliRunner()


@pytest.fixture
def private_site_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A working directory holding the internal private site's file and the tool config."""
    root = tmp_path / "private-site-workspace"
    root.mkdir()
    shutil.copy(FIXTURES / "private-sites" / "internal.yaml", root / "jaws.yaml")
    write_config(root, fixture_config(), sort_keys=False)
    monkeypatch.chdir(root)
    yield root


def _ran_no_terraform(log: Path) -> bool:
    return not log.exists() or log.read_text() == ""


def test_validate_reads_a_private_site_file_offline(
    private_site_workspace: Path, fake_terraform: Path
) -> None:
    result = runner.invoke(cli.app, ["validate"])
    assert result.exit_code == 0, result.output
    assert "project file ok: project internal, kind private-site" in result.output
    assert "bucket jaws-internal" in result.output
    assert "domain internal.example.com" in result.output
    # A private site has no stack: nothing is rendered and Terraform never runs.
    assert _ran_no_terraform(fake_terraform)


def test_validate_checks_the_file_against_the_hub_s_entry(
    private_site_workspace: Path, fake_terraform: Path
) -> None:
    jaws_yaml = private_site_workspace / "jaws.yaml"
    jaws_yaml.write_text(
        jaws_yaml.read_text().replace("example-owner/internal", "intruder/internal")
    )
    result = runner.invoke(cli.app, ["validate"])
    assert result.exit_code == 2, result.output
    assert "repository must be 'example-owner/internal'" in result.output
    assert _ran_no_terraform(fake_terraform)


@pytest.mark.parametrize(
    "command",
    [
        ["plan"],
        ["apply"],
        ["destroy", "--yes"],
        ["outputs"],
        ["release"],
        ["publish"],
        ["preview", "deploy", "--pr", "7"],
        ["task", "list"],
        ["bot", "status"],
    ],
    ids=lambda command: " ".join(command),
)
def test_a_stack_command_refuses_a_private_site(
    private_site_workspace: Path, fake_terraform: Path, command: list[str]
) -> None:
    result = runner.invoke(cli.app, command)
    assert result.exit_code == 2, result.output
    assert "internal is a private site: the foundation builds it" in result.output
    assert "`jaws private-site deploy`" in result.output
    assert _ran_no_terraform(fake_terraform)


def test_mirror_sync_refuses_a_private_site(private_site_workspace: Path) -> None:
    result = runner.invoke(cli.app, ["mirror", "sync"])
    assert result.exit_code == 2, result.output
    assert "internal is a private-site project, not a mirror" in result.output


# -- private-site deploy ------------------------------------------------------------

BUCKET = "jaws-internal"
DOMAIN = "internal.example.com"
DISTRIBUTION = "E1234567890ABC"
SYNC_ROLE = "arn:aws:sts::222222222222:assumed-role/jaws-internal-ci-sync/gha"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
PAGES = "public, max-age=0, must-revalidate"
ASSETS = "public, max-age=3600"

#: Every call `private-site/deploy` grants (jaws-ci's modules/ci-policies/private-site/deploy):
#: ListSiteBucket (under prod/), WriteSiteObjects (prod/*; DeleteObjects needs
#: s3:DeleteObject on each key), FindSiteDistribution and InvalidateSite. The role
#: check's sts:GetCallerIdentity needs no grant.
GRANTED = {"ListObjectsV2", "PutObject", "DeleteObjects", "ListDistributions", "CreateInvalidation"}


def _distribution(distribution_id: str, *aliases: str) -> dict[str, Any]:
    listed: dict[str, Any] = {"Quantity": len(aliases)}
    if aliases:
        listed["Items"] = list(aliases)
    return {"Id": distribution_id, "Aliases": listed}


@dataclass
class Cloud:
    """The account a deploy sees: the site's bucket in moto, and CloudFront as a fake,
    since moto names a distribution at random. Every call the command makes, of
    either, lands in `calls` in order."""

    s3: Any
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    distributions: list[dict[str, Any]] = field(
        default_factory=lambda: [_distribution(DISTRIBUTION, DOMAIN)]
    )
    role: str = SYNC_ROLE
    #: The key whose upload fails.
    fail_put: str | None = None
    fail_list: bool = False
    fail_invalidation: bool = False

    def put(self, objects: dict[str, bytes]) -> None:
        for key, body in objects.items():
            self.s3.put_object(Bucket=BUCKET, Key=key, Body=body)

    def keys(self) -> list[str]:
        listed = self.s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])
        return sorted(item["Key"] for item in listed)

    def made(self, name: str) -> list[dict[str, Any]]:
        return [params for call, params in self.calls if call == name]

    @property
    def names(self) -> list[str]:
        return [call for call, _ in self.calls]

    # CloudFront, as the command uses it.

    def get_paginator(self, name: str) -> Cloud:
        assert name == "list_distributions"
        return self

    def paginate(self, **kwargs: Any) -> Iterator[dict[str, Any]]:
        self.calls.append(("ListDistributions", kwargs))
        yield {
            "DistributionList": {"Quantity": len(self.distributions), "Items": self.distributions}
        }

    def create_invalidation(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("CreateInvalidation", kwargs))
        if self.fail_invalidation:
            raise ClientError(
                {"Error": {"Code": "TooManyInvalidationsInProgress", "Message": "slow down"}},
                "CreateInvalidation",
            )
        return {"Invalidation": {"Id": "I2J0I21PCUYOIK"}}


@pytest.fixture
def cloud(
    private_site_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Cloud]:
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "gh-summary"))
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        account = Cloud(s3=s3)

        def record(params: dict[str, Any], model: Any, **_: Any) -> None:
            account.calls.append((model.name, dict(params)))
            if (model.name == "PutObject" and params.get("Key") == account.fail_put) or (
                model.name == "ListObjectsV2" and account.fail_list
            ):
                raise ClientError(
                    {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, model.name
                )

        original = boto3.session.Session.client

        def client(self: boto3.session.Session, service_name: str, *args: Any, **kw: Any) -> Any:
            if service_name == "cloudfront":
                return account
            made = original(self, service_name, *args, **kw)  # type: ignore[call-overload]
            made.meta.events.register("before-parameter-build", record)
            return made

        monkeypatch.setattr(boto3.session.Session, "client", client)
        with patch(
            "jaws.aws.caller_identity", side_effect=lambda _: ("222222222222", account.role)
        ):
            yield account


def _built(root: Path, files: dict[str, str]) -> Path:
    dist = root / "site"
    for name, text in files.items():
        path = dist / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return dist


def _summary(tmp_path: Path) -> str:
    path = tmp_path / "gh-summary"
    return path.read_text() if path.exists() else ""


def test_a_deploy_makes_prod_equal_the_built_site_and_invalidates_what_changed(
    cloud: Cloud, private_site_workspace: Path, tmp_path: Path
) -> None:
    _built(
        private_site_workspace,
        {
            "index.html": "<h1>home</h1>",
            "about.html": "<h1>about, again</h1>",
            "docs/index.html": "<h1>docs</h1>",
            "a b/c.css": "{}",
        },
    )
    cloud.put(
        {
            "prod/index.html": b"<h1>home</h1>",
            "prod/about.html": b"<h1>about</h1>",
            "prod/old.css": b"old",
        }
    )
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 0, result.output

    assert cloud.keys() == [
        "prod/a b/c.css",
        "prod/about.html",
        "prod/docs/index.html",
        "prod/index.html",
    ]
    page = cloud.s3.head_object(Bucket=BUCKET, Key="prod/about.html")
    assert (page["ContentType"], page["CacheControl"]) == ("text/html; charset=utf-8", PAGES)
    asset = cloud.s3.head_object(Bucket=BUCKET, Key="prod/a b/c.css")
    assert (asset["ContentType"], asset["CacheControl"]) == ("text/css; charset=utf-8", ASSETS)

    # The lookup, then the listing, then the uploads (HTML last), the delete, and the
    # invalidation: every one a call the role is granted.
    assert cloud.names == [
        "ListDistributions",
        "ListObjectsV2",
        "PutObject",
        "PutObject",
        "PutObject",
        "DeleteObjects",
        "CreateInvalidation",
    ]
    assert set(cloud.names) <= GRANTED
    assert [listed["Prefix"] for listed in cloud.made("ListObjectsV2")] == ["prod/"]
    assert [put["Key"] for put in cloud.made("PutObject")] == [
        "prod/a b/c.css",
        "prod/about.html",
        "prod/docs/index.html",
    ]
    [deleted] = cloud.made("DeleteObjects")
    assert deleted["Delete"]["Objects"] == [{"Key": "prod/old.css"}]
    [invalidation] = cloud.made("CreateInvalidation")
    assert invalidation == {
        "DistributionId": DISTRIBUTION,
        "InvalidationBatch": {
            "Paths": {
                "Quantity": 6,
                "Items": [
                    "/a%20b/c.css",
                    "/about.html",
                    "/docs",
                    "/docs/",
                    "/docs/index.html",
                    "/old.css",
                ],
            },
            "CallerReference": f"jaws-{COMMIT}-{int(NOW.timestamp())}",
        },
    }

    summary = _summary(tmp_path)
    assert "## Deployed" in summary
    assert f"- https://{DOMAIN}" in summary
    assert "3 uploaded" in summary and "1 unchanged, 1 deleted" in summary
    assert "CloudFront invalidation `I2J0I21PCUYOIK` created" in summary


def test_a_deploy_that_changes_nothing_invalidates_nothing(
    cloud: Cloud, private_site_workspace: Path, tmp_path: Path
) -> None:
    _built(private_site_workspace, {"index.html": "<h1>home</h1>"})
    cloud.put({"prod/index.html": b"<h1>home</h1>"})
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 0, result.output
    assert cloud.names == ["ListDistributions", "ListObjectsV2"]
    summary = _summary(tmp_path)
    assert "0 uploaded (0 bytes), 1 unchanged, 0 deleted" in summary
    assert "invalidation" not in summary


def test_a_deploy_must_run_as_the_sync_role(cloud: Cloud, private_site_workspace: Path) -> None:
    _built(private_site_workspace, {"index.html": "<h1>home</h1>"})
    cloud.role = "arn:aws:sts::222222222222:assumed-role/jaws-handbook-ci-sync/gha"
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 3, result.output
    assert "jaws-internal-ci-sync" in result.output
    assert cloud.calls == [], "nothing is looked up or listed"


def test_a_deploy_refuses_an_artifact_holding_files(
    cloud: Cloud, private_site_workspace: Path
) -> None:
    _built(private_site_workspace, {"index.html": "<h1>home</h1>", "files/a.pdf": "%PDF"})
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 3, result.output
    assert "files/a.pdf" in result.output
    assert cloud.names == ["ListDistributions"], "nothing is listed or uploaded"


@pytest.mark.parametrize(
    ("distributions", "exit_code"),
    [
        ([_distribution("E0OTHERSITE", "www.example.com")], 3),
        ([_distribution(DISTRIBUTION, DOMAIN), _distribution("E0OTHERSITE", "www.example.com")], 0),
        ([_distribution(DISTRIBUTION, DOMAIN), _distribution("E2SECONDONE", DOMAIN)], 3),
    ],
    ids=["none", "one", "two"],
)
def test_a_deploy_needs_exactly_one_distribution_serving_its_domain(
    cloud: Cloud,
    private_site_workspace: Path,
    distributions: list[dict[str, Any]],
    exit_code: int,
) -> None:
    _built(private_site_workspace, {"index.html": "<h1>home</h1>"})
    cloud.distributions = distributions
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == exit_code, result.output
    if exit_code:
        assert DOMAIN in result.output
        assert cloud.names == ["ListDistributions"], "nothing is listed or uploaded"
    else:
        assert cloud.keys() == ["prod/index.html"]
        [invalidation] = cloud.made("CreateInvalidation")
        assert invalidation["DistributionId"] == DISTRIBUTION


def test_a_failed_upload_stops_before_any_delete_or_invalidation(
    cloud: Cloud, private_site_workspace: Path
) -> None:
    _built(private_site_workspace, {"index.html": "<h1>home</h1>", "site.css": "body {}"})
    cloud.put({"prod/old.css": b"old"})
    cloud.fail_put = "prod/site.css"
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 1, result.output
    assert "prod/site.css" in result.output
    assert "DeleteObjects" not in cloud.names
    assert "CreateInvalidation" not in cloud.names
    assert cloud.keys() == ["prod/old.css"]


def test_a_failed_invalidation_fails_the_run_naming_the_paths(
    cloud: Cloud, private_site_workspace: Path
) -> None:
    """After the uploads and the deletes, which stand: the run is red, says that a re-run
    finds nothing to change, and gives the three recoveries, the last for this site's
    distribution."""
    _built(private_site_workspace, {"index.html": "<h1>home, again</h1>", "a b.css": "{}"})
    cloud.put({"prod/index.html": b"<h1>home</h1>", "prod/old.css": b"old"})
    cloud.fail_invalidation = True
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 1, result.output
    assert cloud.names[-2:] == ["DeleteObjects", "CreateInvalidation"]
    assert cloud.keys() == ["prod/a b.css", "prod/index.html"]
    output = " ".join(result.output.split())
    assert "TooManyInvalidationsInProgress" in output
    assert "/, /a%20b.css, /index.html, /old.css" in output
    assert "a re-run finds nothing to change" in output.lower()
    assert (
        "wait out the cache; push again with the affected files actually changed; or have an "
        "administrator run aws cloudfront create-invalidation --distribution-id "
        f'{DISTRIBUTION} --paths "/*"'
    ) in output


def test_the_help_gives_the_recoveries_from_a_failed_invalidation(
    private_site_workspace: Path,
) -> None:
    result = runner.invoke(cli.app, ["private-site", "deploy", "--help"])
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split()).lower()
    assert "a re-run finds nothing to change" in text
    assert (
        "wait out the cache; push again with the affected files actually changed; or have an "
        "administrator run, for the site's distribution:"
    ) in text
    # Click's `\b` keeps the command on one line, unbroken at its hyphen.
    assert (
        '\n  aws cloudfront create-invalidation --distribution-id <id> --paths "/*"\n'
        in result.output
    )


def test_a_listing_that_fails_is_named_and_nothing_is_uploaded(
    cloud: Cloud, private_site_workspace: Path
) -> None:
    _built(private_site_workspace, {"index.html": "<h1>home</h1>"})
    cloud.fail_list = True
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 3, result.output
    assert f"s3://{BUCKET}/prod/" in result.output
    assert "PutObject" not in cloud.names


def test_a_deploy_refuses_a_mirror_s_file(cloud: Cloud, private_site_workspace: Path) -> None:
    shutil.copy(FIXTURES / "mirrors" / "handbook.yaml", private_site_workspace / "jaws.yaml")
    _built(private_site_workspace, {"index.html": "<h1>home</h1>"})
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 2, result.output
    assert "handbook is a mirror project, not a private site" in result.output
    assert cloud.calls == []


def test_the_reference_is_the_head_sha_or_local(
    cloud: Cloud, private_site_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_SHA")
    _built(private_site_workspace, {"index.html": "<h1>home</h1>"})
    result = runner.invoke(cli.app, ["private-site", "deploy", "site"])
    assert result.exit_code == 0, result.output
    [invalidation] = cloud.made("CreateInvalidation")
    reference = invalidation["InvalidationBatch"]["CallerReference"]
    assert re.fullmatch(r"jaws-local-\d+", reference), reference
