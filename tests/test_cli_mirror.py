"""The CLI on a mirror project's file: validate, the two mirror commands, and the
stack commands, which refuse it."""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import boto3
import pytest
from moto import mock_aws
from typer.testing import CliRunner

from jaws import cli

runner = CliRunner()
BUCKET = "jaws-handbook-mirror"
PLAN_ROLE = "arn:aws:sts::222222222222:assumed-role/jaws-handbook-ci-plan/s"
SYNC_ROLE = "arn:aws:sts::222222222222:assumed-role/jaws-handbook-ci-sync/s"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ARTICLES = "documents/legal/articles.pdf"
CALENDAR = "documents/calendar.ics"


def _as_role(arn: str) -> AbstractContextManager[Any]:
    return patch("jaws.aws.caller_identity", return_value=("222222222222", arn))


def _bucket(objects: dict[str, bytes]) -> Any:
    """The mirror's bucket, versioned as the foundation builds it, holding `objects`."""
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket=BUCKET)
    s3.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
    for key, body in objects.items():
        s3.put_object(Bucket=BUCKET, Key=key, Body=body)
    return s3


def _keys(s3: Any) -> list[str]:
    return sorted(o["Key"] for o in s3.list_objects_v2(Bucket=BUCKET).get("Contents", []))


def _outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    output, summary = tmp_path / "gh-output", tmp_path / "gh-summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    return output, summary


def test_validate_reads_a_mirror_file_offline(mirror_workspace: Path, fake_terraform: Path) -> None:
    result = runner.invoke(cli.app, ["validate"])
    assert result.exit_code == 0, result.output
    assert "project file ok: project handbook, kind mirror" in result.output
    assert "bucket jaws-handbook-mirror" in result.output
    assert "documents/" in result.output
    # A mirror has no stack: nothing is rendered and Terraform never runs.
    assert not fake_terraform.exists() or fake_terraform.read_text() == ""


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
def test_a_stack_command_refuses_a_mirror_project(
    mirror_workspace: Path, fake_terraform: Path, command: list[str]
) -> None:
    result = runner.invoke(cli.app, command)
    assert result.exit_code == 2, result.output
    assert "handbook is a mirror project: it has no stack" in result.output
    assert "`jaws mirror plan`" in result.output
    assert not fake_terraform.exists() or fake_terraform.read_text() == ""


# -- mirror plan ------------------------------------------------------------------


def test_mirror_plan_on_a_bucket_that_matches(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, _ = _outputs(tmp_path, monkeypatch)
    with mock_aws(), _as_role(PLAN_ROLE):
        _bucket(
            {
                ARTICLES: (mirror_workspace / ARTICLES).read_bytes(),
                CALENDAR: (mirror_workspace / CALENDAR).read_bytes(),
            }
        )
        result = runner.invoke(cli.app, ["mirror", "plan"])
    assert result.exit_code == 0, result.output
    assert output.read_text() == "result=no-changes\nchanges=false\n"
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert "> [!NOTE]" in comment
    assert "<code>handbook</code>" in comment
    assert "**Bucket:** versioned · nothing expires" in comment


def test_mirror_plan_lists_what_a_merge_would_do_and_writes_nothing(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, summary = _outputs(tmp_path, monkeypatch)
    with mock_aws(), _as_role(PLAN_ROLE):
        s3 = _bucket({"documents/old.pdf": b"old", CALENDAR: b"an older calendar"})
        result = runner.invoke(cli.app, ["mirror", "plan"])
        assert _keys(s3) == [CALENDAR, "documents/old.pdf"], "a plan never writes"
    assert result.exit_code == 0, result.output
    assert output.read_text() == "result=changes\nchanges=true\n"
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert "> [!CAUTION]" in comment
    assert "**1 file leaves the bucket's current view.**" in comment
    for key in (ARTICLES, CALENDAR, "documents/old.pdf"):
        assert f"<code>{key}</code>" in comment
    assert "README.md" not in comment, "only the declared folders are mirrored"
    assert "Mirror plan: changes" in summary.read_text()


def test_mirror_plan_must_run_as_the_plan_role(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, _ = _outputs(tmp_path, monkeypatch)
    with mock_aws(), _as_role("arn:aws:sts::222222222222:assumed-role/jaws-other-ci-plan/s"):
        _bucket({})
        result = runner.invoke(cli.app, ["mirror", "plan"])
    assert result.exit_code == 3
    assert "jaws-handbook-ci-plan" in result.output
    assert output.read_text() == "result=failed\nchanges=false\n"
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert "**The mirror plan failed.**" in comment


def test_mirror_plan_stops_on_a_missing_folder(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, _ = _outputs(tmp_path, monkeypatch)
    (mirror_workspace / "documents").rename(mirror_workspace / "renamed")
    with mock_aws(), _as_role(PLAN_ROLE):
        _bucket({ARTICLES: b"x"})
        result = runner.invoke(cli.app, ["mirror", "plan"])
    assert result.exit_code == 3
    assert "documents/ is not a directory" in result.output
    assert output.read_text() == "result=failed\nchanges=false\n"
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert "documents/ is not a directory" in comment
    assert "leaves the bucket" not in comment, "an unreadable folder is never planned as empty"


def test_the_mirror_commands_work_on_mirror_projects_only(workspace: Path) -> None:
    for command in ("plan", "sync"):
        result = runner.invoke(cli.app, ["mirror", command])
        assert result.exit_code == 2, result.output
        assert "is a site project, not a mirror" in result.output


# -- mirror sync ------------------------------------------------------------------


def test_mirror_sync_makes_the_bucket_match_the_folders(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, summary = _outputs(tmp_path, monkeypatch)
    with mock_aws(), _as_role(SYNC_ROLE):
        s3 = _bucket({"documents/old.pdf": b"old", CALENDAR: b"an older calendar"})
        result = runner.invoke(cli.app, ["mirror", "sync"])
        assert result.exit_code == 0, result.output
        assert _keys(s3) == [CALENDAR, ARTICLES]
        head = s3.head_object(Bucket=BUCKET, Key=ARTICLES)
        assert head["ContentType"] == "application/pdf"
        assert head["Metadata"] == {"jaws-commit": COMMIT}
        versions = s3.list_object_versions(Bucket=BUCKET)
        assert any(v["Key"] == "documents/old.pdf" for v in versions["Versions"]), (
            "a removal keeps the old version"
        )
        again = runner.invoke(cli.app, ["mirror", "sync"])
        assert again.exit_code == 0, again.output
    assert output.read_text() == (
        "result=changes\nchanges=true\nresult=no-changes\nchanges=false\n"
    )
    text = summary.read_text()
    assert "## Mirror synced" in text
    assert "1 added, 1 changed, 1 removed, 0 unchanged" in text
    assert "commit `0123456`" in text
    assert "the bucket already matched: 2 unchanged" in text


def test_mirror_sync_must_run_as_the_sync_role(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _outputs(tmp_path, monkeypatch)
    with mock_aws(), _as_role(PLAN_ROLE):
        s3 = _bucket({"documents/old.pdf": b"old"})
        result = runner.invoke(cli.app, ["mirror", "sync"])
        assert _keys(s3) == ["documents/old.pdf"], "the plan role never writes"
    assert result.exit_code == 3
    assert "jaws-handbook-ci-sync" in result.output


def test_mirror_sync_stops_on_a_missing_folder_and_removes_nothing(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _outputs(tmp_path, monkeypatch)
    (mirror_workspace / "documents").rename(mirror_workspace / "renamed")
    with mock_aws(), _as_role(SYNC_ROLE):
        s3 = _bucket({ARTICLES: b"x", CALENDAR: b"y"})
        result = runner.invoke(cli.app, ["mirror", "sync"])
        assert _keys(s3) == [CALENDAR, ARTICLES]
    assert result.exit_code == 3
    assert "documents/ is not a directory" in result.output


def test_mirror_sync_stops_on_an_empty_folder_and_removes_nothing(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a submodule that was not checked out looks like: the folder is there, empty."""
    _outputs(tmp_path, monkeypatch)
    (mirror_workspace / "documents").rename(mirror_workspace / "renamed")
    (mirror_workspace / "documents").mkdir()
    with mock_aws(), _as_role(SYNC_ROLE):
        s3 = _bucket({ARTICLES: b"x", CALENDAR: b"y"})
        result = runner.invoke(cli.app, ["mirror", "sync"])
        assert _keys(s3) == [CALENDAR, ARTICLES]
    assert result.exit_code == 3
    assert "documents/ is an empty directory" in result.output


def test_a_mirror_plan_that_cannot_read_its_file_still_writes_its_comment(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a red check would sit beside an earlier run's "no changes" comment."""
    output, _ = _outputs(tmp_path, monkeypatch)
    file = mirror_workspace / "jaws.yaml"
    file.write_text(file.read_text().replace("example-owner/handbook", "intruder/handbook"))
    result = runner.invoke(cli.app, ["mirror", "plan"])
    assert result.exit_code == 2
    assert output.read_text() == "result=failed\nchanges=false\n"
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert "**The mirror plan failed.**" in comment
    assert "repository must be" in comment
    assert "**Bucket:**" not in comment


def test_an_unexpected_error_is_named_in_the_comment(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _outputs(tmp_path, monkeypatch)
    with (
        mock_aws(),
        _as_role(PLAN_ROLE),
        patch("jaws.mirror.scan", side_effect=PermissionError("documents/locked.pdf")),
    ):
        _bucket({})
        result = runner.invoke(cli.app, ["mirror", "plan"])
    assert result.exit_code != 0
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert "PermissionError: documents/locked.pdf" in comment


def test_the_folders_are_the_project_file_s_not_the_working_directory_s(
    mirror_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _outputs(tmp_path, monkeypatch)
    repository = mirror_workspace / "checkout"
    repository.mkdir()
    (mirror_workspace / "jaws.yaml").rename(repository / "jaws.yaml")
    (mirror_workspace / "documents").rename(repository / "documents")
    with mock_aws(), _as_role(PLAN_ROLE):
        _bucket({})
        result = runner.invoke(cli.app, ["--file", "checkout/jaws.yaml", "mirror", "plan"])
    assert result.exit_code == 0, result.output
    comment = (mirror_workspace / ".jaws" / "mirror-plan-comment.md").read_text()
    assert f"<code>{ARTICLES}</code>" in comment, "a key is the path under the file's folder"
