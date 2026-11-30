"""Mirror projects: the project file's `mirror` section and what is derived from it."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

import boto3
import pytest
import yaml
from moto import mock_aws

from jaws.errors import ConfigError, PreflightError, RunError
from jaws.mirror import Mirror, MirrorFile, MirrorPlan, execute, plan, scan
from jaws.settings import Settings
from jaws.site import SiteConfig, site_config_from_text
from jaws.sync import RemoteObject, list_remote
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


# -- the scan --------------------------------------------------------------------

LFS_POINTER = (
    b"version https://git-lfs.github.com/spec/v1\n"
    b"oid sha256:4d7a214614ab2935c943f9e0ff69d22eadbb8f32b1258daaa5e2ca24d17e2393\n"
    b"size 12345\n"
)


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def _tree(root: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def test_a_key_is_the_file_s_path_in_the_repository(tmp_path: Path) -> None:
    _tree(
        tmp_path,
        {
            "documents/legal/articles.pdf": b"%PDF-1.7",
            "documents/calendar.ics": b"BEGIN:VCALENDAR",
            "documents/.gitkeep": b"",
            "README.md": b"# handbook",
            "other/notes.txt": b"not mirrored",
        },
    )
    files = {f.key: f for f in scan(tmp_path, ["documents/"])}
    assert list(files) == [
        "documents/.gitkeep",
        "documents/calendar.ics",
        "documents/legal/articles.pdf",
    ]
    articles = files["documents/legal/articles.pdf"]
    assert articles.md5 == _md5(b"%PDF-1.7")
    assert articles.size == 8
    assert articles.content_type == "application/pdf"
    assert articles.path == tmp_path / "documents" / "legal" / "articles.pdf"
    assert files["documents/calendar.ics"].content_type == "text/calendar; charset=utf-8"


def test_every_declared_folder_is_scanned(tmp_path: Path) -> None:
    _tree(tmp_path, {"documents/a.pdf": b"a", "handbook/policies/b.md": b"b"})
    keys = [f.key for f in scan(tmp_path, ["handbook/policies/", "documents/"])]
    assert keys == ["documents/a.pdf", "handbook/policies/b.md"]


@pytest.mark.parametrize("make", ["nothing", "file"])
def test_a_declared_folder_must_be_a_folder(tmp_path: Path, make: str) -> None:
    if make == "file":
        (tmp_path / "documents").write_bytes(b"not a folder")
    with pytest.raises(PreflightError, match="documents/ is not a directory"):
        scan(tmp_path, ["documents/"])


def test_a_symbolic_link_to_a_file_is_refused(tmp_path: Path) -> None:
    _tree(tmp_path, {"documents/a.pdf": b"a", "secret.txt": b"s"})
    (tmp_path / "documents" / "link.pdf").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(PreflightError, match=r"documents/link\.pdf is a symbolic link"):
        scan(tmp_path, ["documents/"])


def test_a_symbolic_link_to_a_folder_is_refused_and_never_followed(tmp_path: Path) -> None:
    _tree(tmp_path, {"documents/a.pdf": b"a", "elsewhere/secret.txt": b"s"})
    (tmp_path / "documents" / "more").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    with pytest.raises(PreflightError, match="documents/more is a symbolic link"):
        scan(tmp_path, ["documents/"])


def test_a_declared_folder_that_is_a_symbolic_link_is_refused(tmp_path: Path) -> None:
    _tree(tmp_path, {"elsewhere/a.pdf": b"a"})
    (tmp_path / "documents").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    with pytest.raises(PreflightError, match="documents/ is a symbolic link"):
        scan(tmp_path, ["documents/"])


def test_an_empty_declared_folder_is_refused_never_read_as_no_files(tmp_path: Path) -> None:
    """Git tracks no empty directory: in a checkout, one is a submodule that was not
    checked out. Read as empty, it would plan the removal of everything under it."""
    (tmp_path / "documents").mkdir()
    with pytest.raises(PreflightError, match=r"documents/ is an empty directory.*submodule"):
        scan(tmp_path, ["documents/"])


def test_an_empty_folder_inside_a_declared_one_is_refused(tmp_path: Path) -> None:
    _tree(tmp_path, {"documents/a.pdf": b"a"})
    (tmp_path / "documents" / "vendor").mkdir()
    with pytest.raises(PreflightError, match=r"documents/vendor/ is an empty directory"):
        scan(tmp_path, ["documents/"])


def test_a_symbolic_link_above_a_declared_folder_is_refused(tmp_path: Path) -> None:
    _tree(tmp_path, {"real/docs/a.pdf": b"a"})
    (tmp_path / "shared").symlink_to(tmp_path / "real", target_is_directory=True)
    with pytest.raises(PreflightError, match="shared is a symbolic link"):
        scan(tmp_path, ["shared/docs/"])


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("a.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("a.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
        ("a.odt", "application/vnd.oasis.opendocument.text"),
        ("a.yaml", "application/yaml"),
        ("A.PDF", "application/pdf"),
        ("a.unknown-type", "application/octet-stream"),
    ],
)
def test_document_types_are_known_without_the_system_s_mime_table(
    tmp_path: Path, name: str, expected: str
) -> None:
    _tree(tmp_path, {f"documents/{name}": b"x"})
    assert scan(tmp_path, ["documents/"])[0].content_type == expected


def test_a_git_lfs_pointer_is_refused(tmp_path: Path) -> None:
    _tree(tmp_path, {"documents/scan.pdf": LFS_POINTER})
    with pytest.raises(PreflightError, match=r"documents/scan\.pdf is a Git LFS pointer"):
        scan(tmp_path, ["documents/"])


# -- the plan --------------------------------------------------------------------


def _file(key: str, data: bytes = b"x") -> MirrorFile:
    return MirrorFile(
        key=key, path=Path(key), size=len(data), md5=_md5(data), content_type="text/plain"
    )


def _remote(key: str, data: bytes = b"x") -> RemoteObject:
    return RemoteObject(key=key, etag=f'"{_md5(data)}"')


def test_a_plan_sorts_files_into_add_change_unchanged_and_remove() -> None:
    local = [_file("d/new.pdf"), _file("d/edited.pdf", b"new!"), _file("d/same.pdf")]
    remote = [_remote("d/edited.pdf", b"old!"), _remote("d/same.pdf"), _remote("d/gone.pdf")]
    planned = plan(local, remote)
    assert [f.key for f in planned.add] == ["d/new.pdf"]
    assert [f.key for f in planned.change] == ["d/edited.pdf"]
    assert [f.key for f in planned.unchanged] == ["d/same.pdf"]
    assert planned.remove == ["d/gone.pdf"]
    assert planned.changes
    assert [f.key for f in planned.upload] == ["d/edited.pdf", "d/new.pdf"]
    assert planned.upload_bytes == 5


def test_a_bucket_that_matches_plans_nothing() -> None:
    planned = plan([_file("d/a.pdf"), _file("d/b.pdf")], [_remote("d/a.pdf"), _remote("d/b.pdf")])
    assert not planned.changes
    assert len(planned.unchanged) == 2


def test_a_same_size_edit_is_a_change() -> None:
    planned = plan([_file("d/a.pdf", b"aaaa")], [_remote("d/a.pdf", b"bbbb")])
    assert [f.key for f in planned.change] == ["d/a.pdf"]


def test_a_rename_adds_one_key_and_removes_another() -> None:
    planned = plan([_file("d/2026_report.pdf")], [_remote("d/report.pdf")])
    assert [f.key for f in planned.add] == ["d/2026_report.pdf"]
    assert planned.remove == ["d/report.pdf"]


def test_a_key_outside_every_declared_folder_is_removed() -> None:
    planned = plan([_file("documents/a.pdf")], [_remote("documents/a.pdf"), _remote("tmp/x")])
    assert planned.remove == ["tmp/x"]


def test_an_etag_that_is_not_an_md5_is_a_change() -> None:
    multipart = RemoteObject(key="d/a.pdf", etag='"9b2cf535f27731c974343645a3985328-2"')
    assert [f.key for f in plan([_file("d/a.pdf")], [multipart]).change] == ["d/a.pdf"]


# -- the execution ---------------------------------------------------------------

BUCKET = "jaws-handbook-mirror"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


class _Recorder:
    """An S3 client that records its calls, and fails where a test tells it to."""

    def __init__(
        self,
        fail_put: str | None = None,
        delete_errors: list[str] | None = None,
        etag: str | None = None,
    ):
        self.calls: list[tuple[str, Any]] = []
        self.fail_put = fail_put
        self.delete_errors = delete_errors or []
        #: What every put answers as the object's ETag; None answers none.
        self.etag = etag

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        if kwargs["Key"] == self.fail_put:
            raise RuntimeError("AccessDenied")
        self.calls.append(("put", kwargs))
        return {"ETag": self.etag} if self.etag else {}

    def delete_objects(self, **kwargs: Any) -> dict[str, Any]:
        keys = [o["Key"] for o in kwargs["Delete"]["Objects"]]
        self.calls.append(("delete", keys))
        errors = [
            {"Key": key, "Code": "AccessDenied", "Message": "Access Denied"}
            for key in keys
            if key in self.delete_errors
        ]
        return {"Errors": errors} if errors else {}


def _planned(tmp_path: Path, files: dict[str, bytes], remote: list[RemoteObject]) -> MirrorPlan:
    _tree(tmp_path, files)
    return plan(scan(tmp_path, ["documents/"]), remote)


def test_a_sync_makes_the_bucket_equal_the_folders_and_keeps_old_versions(
    tmp_path: Path, logger: logging.Logger
) -> None:
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=BUCKET)
        s3.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
        s3.put_object(Bucket=BUCKET, Key="documents/edited.pdf", Body=b"old")
        s3.put_object(Bucket=BUCKET, Key="documents/gone.pdf", Body=b"gone")
        s3.put_object(Bucket=BUCKET, Key="documents/same.pdf", Body=b"same")
        files = {
            "documents/edited.pdf": b"new",
            "documents/same.pdf": b"same",
            "documents/legal/added.pdf": b"added",
        }
        planned = _planned(tmp_path, files, list_remote(s3, BUCKET, ""))
        result = execute(s3, BUCKET, planned, COMMIT, logger)

        assert (result.added, result.changed, result.removed, result.unchanged) == (1, 1, 1, 1)
        assert result.bytes_uploaded == len(b"new") + len(b"added")
        assert sorted(o.key for o in list_remote(s3, BUCKET, "")) == sorted(files)
        head = s3.head_object(Bucket=BUCKET, Key="documents/legal/added.pdf")
        assert head["ContentType"] == "application/pdf"
        assert head["Metadata"] == {"jaws-commit": COMMIT}
        # Versioned: the overwrite and the removal both leave the old bytes behind.
        versions = s3.list_object_versions(Bucket=BUCKET)
        assert sum(v["Key"] == "documents/edited.pdf" for v in versions["Versions"]) == 2
        assert sum(v["Key"] == "documents/gone.pdf" for v in versions["Versions"]) == 1
        assert [m["Key"] for m in versions["DeleteMarkers"]] == ["documents/gone.pdf"]
        # A second sync finds nothing to do, and rewrites nothing.
        again = plan(scan(tmp_path, ["documents/"]), list_remote(s3, BUCKET, ""))
        assert not again.changes


def test_uploads_run_before_removals_with_only_the_headers_a_mirror_sets(
    tmp_path: Path, logger: logging.Logger
) -> None:
    client = _Recorder()
    planned = _planned(tmp_path, {"documents/a.pdf": b"a"}, [_remote("documents/old.pdf")])
    execute(client, BUCKET, planned, COMMIT, logger)  # type: ignore[arg-type]
    assert [kind for kind, _ in client.calls] == ["put", "delete"]
    put = client.calls[0][1]
    assert set(put) == {"Bucket", "Key", "Body", "ContentType", "Metadata"}
    assert put["Key"] == "documents/a.pdf"
    assert put["Metadata"] == {"jaws-commit": COMMIT}


def test_a_sync_outside_a_commit_sets_no_metadata(tmp_path: Path, logger: logging.Logger) -> None:
    client = _Recorder()
    execute(client, BUCKET, _planned(tmp_path, {"documents/a.pdf": b"a"}, []), None, logger)  # type: ignore[arg-type]
    assert "Metadata" not in client.calls[0][1]


def test_a_failed_upload_stops_before_anything_is_removed(
    tmp_path: Path, logger: logging.Logger
) -> None:
    client = _Recorder(fail_put="documents/b.pdf")
    planned = _planned(
        tmp_path,
        {"documents/a.pdf": b"a", "documents/b.pdf": b"b"},
        [_remote("documents/old.pdf")],
    )
    with pytest.raises(RunError, match=r"upload of s3://jaws-handbook-mirror/documents/b\.pdf"):
        execute(client, BUCKET, planned, COMMIT, logger)  # type: ignore[arg-type]
    assert [kind for kind, _ in client.calls] == ["put"]


def test_removals_s3_refuses_are_named(tmp_path: Path, logger: logging.Logger) -> None:
    client = _Recorder(delete_errors=["documents/old.pdf"])
    planned = _planned(
        tmp_path,
        {"documents/a.pdf": b"a"},
        [_remote("documents/a.pdf", b"a"), _remote("documents/old.pdf"), _remote("documents/z")],
    )
    with pytest.raises(RunError, match=r"1 object.*documents/old\.pdf \(AccessDenied\)"):
        execute(client, BUCKET, planned, COMMIT, logger)  # type: ignore[arg-type]


def test_removals_go_in_batches_of_a_thousand(tmp_path: Path, logger: logging.Logger) -> None:
    client = _Recorder()
    remote = [_remote(f"documents/{n:04d}.pdf") for n in range(2500)]
    planned = _planned(tmp_path, {"documents/keep.pdf": b"k"}, remote)
    result = execute(client, BUCKET, planned, COMMIT, logger)  # type: ignore[arg-type]
    assert [len(keys) for kind, keys in client.calls if kind == "delete"] == [1000, 1000, 500]
    assert result.removed == 2500


def test_an_etag_that_is_not_the_upload_s_md5_stops_the_sync_before_it_removes(
    tmp_path: Path, logger: logging.Logger
) -> None:
    """A bucket whose ETags are not MD5s (default encryption other than SSE-S3) would
    have every sync upload every file again, a new version each time. It must be loud."""
    client = _Recorder(etag='"0123456789abcdef0123456789abcdef-1"')
    planned = _planned(tmp_path, {"documents/a.pdf": b"a"}, [_remote("documents/old.pdf")])
    with pytest.raises(RunError, match=r"ETag.*not the file's MD5.*SSE-S3"):
        execute(client, BUCKET, planned, COMMIT, logger)  # type: ignore[arg-type]
    assert [kind for kind, _ in client.calls] == ["put"], "nothing is removed"
