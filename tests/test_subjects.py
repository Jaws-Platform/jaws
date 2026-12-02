"""`jaws platform subjects`: which form of GitHub's OIDC subject each trusted repository
signs in with, read from CloudTrail."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
import pytest
import yaml
from botocore.exceptions import ClientError
from typer.testing import CliRunner

from jaws import cli, subjects
from jaws.settings import Settings, load_settings
from tests.conftest import fixture_config, project_entry

runner = CliRunner()
ROLE = "arn:aws:iam::222222222222:role/jaws-infra-ci-plan"
PROVIDER = "arn:aws:iam::222222222222:oidc-provider/token.actions.githubusercontent.com"

PLATFORM_NAME = "repo:Jaws-Platform/jaws:pull_request"
PLATFORM_IMMUTABLE = "repo:Jaws-Platform@10000001/jaws@20000001:pull_request"
SITE_NAME = "repo:example-owner/site:environment:prod"
SITE_IMMUTABLE = "repo:example-owner@10000002/site@20000002:environment:prod"


def _event(subject: str, *, error: str | None = None, provider: str = PROVIDER) -> dict[str, Any]:
    detail: dict[str, Any] = {
        "eventName": "AssumeRoleWithWebIdentity",
        "userIdentity": {
            "type": "WebIdentityUser",
            "principalId": f"{provider}:sts.amazonaws.com:{subject}",
            "userName": subject,
            "identityProvider": provider,
        },
        "requestParameters": {"roleArn": ROLE, "roleSessionName": "GitHubActions"},
    }
    if error:
        detail["errorCode"] = error
    return {"EventName": "AssumeRoleWithWebIdentity", "CloudTrailEvent": json.dumps(detail)}


class _Paginator:
    def __init__(self, pages: list[list[dict[str, Any]]], calls: list[dict[str, Any]]) -> None:
        self.pages = pages
        self.calls = calls

    def paginate(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.calls.append(kwargs)
        return [{"Events": page} for page in self.pages]


class _CloudTrail:
    def __init__(self, pages: list[list[dict[str, Any]]], error: Exception | None = None) -> None:
        self.pages = pages
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def get_paginator(self, name: str) -> _Paginator:
        assert name == "lookup_events"
        if self.error:
            raise self.error
        return _Paginator(self.pages, self.calls)


class _Sts:
    def __init__(self, account: str) -> None:
        self.account = account

    def get_caller_identity(self) -> dict[str, str]:
        return {"Account": self.account}


class _Session:
    def __init__(self, cloudtrail: _CloudTrail, account: str, regions: list[str]) -> None:
        self.cloudtrail = cloudtrail
        self.account = account
        self.regions = regions

    def __call__(self, region_name: str) -> _Session:
        self.regions.append(region_name)
        return self

    def client(self, name: str, **_: Any) -> Any:
        return _Sts(self.account) if name == "sts" else self.cloudtrail


def _raw(*, platform_flag: bool = False, site_flag: bool = False) -> dict[str, Any]:
    raw = fixture_config()
    if platform_flag:
        raw["platform"]["repositories"][0]["trust_name_subject"] = True
    if site_flag:
        project_entry(raw, "main-site")["trust_name_subject"] = True
    return raw


def _config_file(tmp_path: Path, raw: dict[str, Any]) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    return path


def _settings(tmp_path: Path, **flags: bool) -> Settings:
    return load_settings(_config_file(tmp_path, _raw(**flags)), environ={})


def test_the_trusted_repositories_are_the_platform_s_and_each_project_s_but_databricks(
    tmp_path: Path,
) -> None:
    found = {r.repository: r for r in subjects.trusted_repositories(_settings(tmp_path))}
    assert found["Jaws-Platform/jaws"].trusted_as == ("platform.repositories",)
    assert found["Jaws-Platform/jaws"].repository_id == "20000001"
    assert found["example-owner/site"].trusted_as == ("main-site",)
    assert found["example-owner/handbook"].owner_id == "10000002"
    assert found["example-owner/internal"].trusted_as == ("internal",)
    assert found["example-owner/internal"].repository_id == "20000015"
    assert "Braveheart-Chess/braveheart-lichess-bot" in found
    databricks = {
        f"{owner}/{p.repository}"
        for owner, group in _settings(tmp_path).owners.items()
        for p in group.projects.values()
        if p.type == "databricks"
    }
    assert databricks and not databricks & set(found)


def test_the_flag_is_read_from_each_entry(tmp_path: Path) -> None:
    found = {
        r.repository: r.trust_name_subject
        for r in subjects.trusted_repositories(_settings(tmp_path, site_flag=True))
    }
    assert found["example-owner/site"] is True
    assert found["Jaws-Platform/jaws"] is False


def test_an_event_is_a_github_sign_in_only_from_github_s_provider() -> None:
    sign_in = subjects.parse_event(_event(PLATFORM_NAME, error="AccessDenied"))
    assert sign_in == subjects.SignIn(PLATFORM_NAME, ROLE, failed=True)
    other = "arn:aws:iam::222222222222:oidc-provider/accounts.google.com"
    assert subjects.parse_event(_event(PLATFORM_NAME, provider=other)) is None
    assert subjects.parse_event({"CloudTrailEvent": "not json"}) is None
    assert subjects.parse_event({}) is None


def test_a_subject_is_matched_by_id_in_the_immutable_form_and_by_name_in_the_other(
    tmp_path: Path,
) -> None:
    repositories = subjects.trusted_repositories(_settings(tmp_path))
    match = subjects.classify(PLATFORM_IMMUTABLE, repositories)
    assert match is not None and match[0].repository == "Jaws-Platform/jaws"
    assert match[1] == "immutable"
    renamed = "repo:Jaws-Platform@10000001/renamed@20000001:pull_request"
    assert subjects.classify(renamed, repositories) == match
    match = subjects.classify(SITE_NAME, repositories)
    assert match is not None and (match[0].repository, match[1]) == ("example-owner/site", "name")
    assert subjects.classify("repo:Someone/else:pull_request", repositories) is None
    assert subjects.classify("repo:Someone@1/else@2:pull_request", repositories) is None


def test_a_repository_on_the_name_form_without_the_flag_is_a_problem(tmp_path: Path) -> None:
    repositories = subjects.trusted_repositories(_settings(tmp_path))
    sign_ins = [
        subjects.SignIn(PLATFORM_IMMUTABLE, ROLE, failed=False),
        subjects.SignIn(SITE_NAME, ROLE, failed=False),
        subjects.SignIn(SITE_NAME, ROLE, failed=True),
    ]
    tallies = subjects.tally(sign_ins, repositories)
    assert tallies["example-owner/site"].signed_in["name"] == 1
    assert tallies["example-owner/site"].refused["name"] == 1
    found = {f.repository.repository: f for f in subjects.findings(repositories, tallies)}
    assert found["Jaws-Platform/jaws"].status == "ok"
    assert found["example-owner/site"].status == "problem"
    assert "trust_name_subject: true" in found["example-owner/site"].message
    assert found["example-owner/cs-survival-guide"].status == "unknown"


def test_the_flag_turns_a_name_form_repository_ok_and_is_stale_once_it_is_unneeded(
    tmp_path: Path,
) -> None:
    repositories = subjects.trusted_repositories(
        _settings(tmp_path, platform_flag=True, site_flag=True)
    )
    tallies = subjects.tally(
        [
            subjects.SignIn(SITE_NAME, ROLE, failed=False),
            subjects.SignIn(PLATFORM_IMMUTABLE, ROLE, failed=False),
        ],
        repositories,
    )
    found = {f.repository.repository: f for f in subjects.findings(repositories, tallies)}
    assert found["example-owner/site"].status == "ok"
    assert found["Jaws-Platform/jaws"].status == "stale"


def test_the_report_puts_problems_first(tmp_path: Path) -> None:
    repositories = subjects.trusted_repositories(_settings(tmp_path))
    tallies = subjects.tally(
        [
            subjects.SignIn(PLATFORM_IMMUTABLE, ROLE, failed=False),
            subjects.SignIn(SITE_NAME, ROLE, failed=True),
        ],
        repositories,
    )
    text = subjects.render(subjects.findings(repositories, tallies), 14, ["us-east-1"])
    rows = [line for line in text.splitlines() if line.startswith("| `")]
    assert rows[0].startswith(
        "| `example-owner/site` | main-site | 0 (1 refused) | 0 | no | problem"
    )
    assert "over the last 14 days (us-east-1)" in text


def test_lookup_reads_every_page_for_the_event_name_and_window() -> None:
    trail = _CloudTrail([[_event(PLATFORM_IMMUTABLE)], [_event(SITE_NAME), {"x": 1}]])
    start, end = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 15, tzinfo=UTC)
    found = list(subjects.lookup_sign_ins(trail, start, end))
    assert [s.subject for s in found] == [PLATFORM_IMMUTABLE, SITE_NAME]
    assert trail.calls == [
        {
            "LookupAttributes": [
                {"AttributeKey": "EventName", "AttributeValue": "AssumeRoleWithWebIdentity"}
            ],
            "StartTime": start,
            "EndTime": end,
        }
    ]


def _invoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    trail: _CloudTrail,
    *args: str,
    account: str = "222222222222",
    raw: dict[str, Any] | None = None,
) -> tuple[Any, list[str]]:
    regions: list[str] = []
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(boto3.session, "Session", _Session(trail, account, regions))
    config = _config_file(tmp_path, raw or _raw())
    result = runner.invoke(cli.app, ["--config", str(config), "platform", "subjects", *args])
    return result, regions


def test_the_command_fails_when_a_repository_would_be_locked_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trail = _CloudTrail([[_event(PLATFORM_IMMUTABLE), _event(SITE_NAME)]])
    result, regions = _invoke(tmp_path, monkeypatch, trail)
    assert result.exit_code == 1, result.output
    assert "| `example-owner/site` | main-site | 1 | 0 | no | problem" in result.output
    assert regions == ["us-east-1"]


def test_the_command_passes_when_every_name_form_repository_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trail = _CloudTrail([[_event(PLATFORM_IMMUTABLE), _event(SITE_NAME)]])
    result, regions = _invoke(
        tmp_path,
        monkeypatch,
        trail,
        "--days",
        "30",
        "--region",
        "us-east-1",
        "--region",
        "eu-west-1",
        raw=_raw(site_flag=True),
    )
    assert result.exit_code == 0, result.output
    assert "over the last 30 days (us-east-1, eu-west-1)" in result.output
    assert regions == ["us-east-1", "eu-west-1"]
    assert trail.calls[0]["EndTime"] - trail.calls[0]["StartTime"] == timedelta(days=30)


def test_the_command_refuses_another_account_s_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _ = _invoke(tmp_path, monkeypatch, _CloudTrail([]), account="333333333333")
    assert result.exit_code != 0
    assert "not the primary account's (222222222222)" in result.output


def test_the_command_says_which_permission_it_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "LookupEvents")
    result, _ = _invoke(tmp_path, monkeypatch, _CloudTrail([], error=denied))
    assert result.exit_code != 0
    assert "AccessDeniedException" in result.output
    assert "cloudtrail:LookupEvents" in result.output
