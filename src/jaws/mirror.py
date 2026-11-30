"""Mirror projects: a private, versioned bucket that follows folders of a repository.

A mirror project has no stack. The foundation builds its bucket and its two CI
roles from the hub's entry (foundation/mirrors.tf), and the project's own
workflows keep the bucket's current objects equal to the files under the folders
its file names: `mirror plan` on a pull request, `mirror sync` on its main
branch. The repository is the source of truth; nobody writes the bucket directly,
and it can always be rebuilt from the repository (docs/mirrors.md).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from logging import Logger
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

from .errors import ConfigError, PreflightError, RunError
from .settings import Settings
from .site import SiteConfig, platform_tag_problems
from .sync import RemoteObject, content_type_for

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

MirrorRole = Literal["plan", "sync"]

#: How a Git LFS pointer file starts. A repository that uses LFS checks out pointers
#: unless the checkout asks for the files; a mirror of pointers would look complete.
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"

#: Document types `mimetypes` does not know on a slim image, or gives no charset. A
#: browser opens an object by its content type, so a PDF must not be a download.
#: The type is set when an object is put and a file is unchanged by its bytes alone,
#: so a type added here later never reaches an object already in a bucket: the table
#: names the document types up front.
CONTENT_TYPES = {
    ".csv": "text/csv; charset=utf-8",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ics": "text/calendar; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".pdf": "application/pdf",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".rtf": "application/rtf",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
}

#: The most keys one DeleteObjects call takes.
DELETE_BATCH = 1000


class Mirror(BaseModel):
    """A validated mirror project's file, with everything derived from it and the hub's entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    config: SiteConfig
    #: The root of every name (config/tool.yaml `context.name_root`).
    name_root: str
    region: str
    #: Days before a noncurrent version expires, from the hub's entry. None keeps every version.
    expire_noncurrent_days: int | None

    @classmethod
    def from_config(cls, config: SiteConfig, settings: Settings) -> Mirror:
        """The file against the hub's entry: the project must be onboarded there as a
        mirror, under the repository the file names. A file can't widen its entry:
        what the foundation built came from the entry alone."""
        project = config.project
        if config.kind != "mirror":
            raise ConfigError(
                f"{project} is a {config.kind} project, not a mirror; "
                "this command works on mirror projects only"
            )
        problems = platform_tag_problems(config.tags, settings)
        entry = settings.projects.get(project)
        if entry is None:
            problems.append(
                f"project {project!r} is not onboarded: add it to config/projects.yaml "
                "under its GitHub owner, with `type: mirror`"
            )
        elif entry.type != "mirror":
            problems.append(
                f"project {project!r} is onboarded as a {entry.type} project in "
                "config/projects.yaml, not a mirror"
            )
        elif settings.repository(project) != config.repository:
            problems.append(
                f"repository must be {settings.repository(project)!r}, the repository "
                f"{project} is onboarded under, got {config.repository!r}"
            )
        if problems:
            raise ConfigError("; ".join(problems))
        assert entry is not None
        return cls(
            config=config,
            name_root=settings.context.name_root,
            region=settings.state.region,
            expire_noncurrent_days=entry.mirror.expire_noncurrent_days if entry.mirror else None,
        )

    @property
    def project(self) -> str:
        return self.config.project

    @property
    def bucket(self) -> str:
        """`<name_root>-<project>-mirror`, as foundation/mirrors.tf names it."""
        return f"{self.name_root}-{self.project}-mirror"

    @property
    def paths(self) -> tuple[str, ...]:
        assert self.config.mirror is not None  # from_config admits mirrors only
        return self.config.mirror.paths

    def role_name(self, role: MirrorRole) -> str:
        return f"{self.name_root}-{self.project}-ci-{role}"

    @property
    def retention(self) -> str:
        """What the bucket keeps, in the words the plan comment uses."""
        if self.expire_noncurrent_days is None:
            return "nothing expires"
        return f"old versions expire after {self.expire_noncurrent_days} days"


# -- the engine -----------------------------------------------------------------
#
# The mirror is every file under the declared folders, at the checked-out commit.
# A key is the file's path in the repository. Planning is a pure function of the
# two listings; execution uploads first and deletes last, so a run that fails
# partway has removed nothing it did not first replace, and the next run, which
# compares again, finishes the job.


@dataclass(frozen=True)
class MirrorFile:
    #: The object's key: the file's path in the repository, with `/` separators.
    key: str
    path: Path
    size: int
    md5: str
    content_type: str


@dataclass
class MirrorPlan:
    add: list[MirrorFile] = field(default_factory=list)
    change: list[MirrorFile] = field(default_factory=list)
    unchanged: list[MirrorFile] = field(default_factory=list)
    #: Keys the bucket holds and the repository does not, sorted.
    remove: list[str] = field(default_factory=list)

    @property
    def changes(self) -> bool:
        return bool(self.add or self.change or self.remove)

    @property
    def upload(self) -> list[MirrorFile]:
        """What a sync puts: the added and the changed files, by key."""
        return sorted([*self.add, *self.change], key=lambda item: item.key)

    @property
    def upload_bytes(self) -> int:
        return sum(item.size for item in self.upload)


@dataclass(frozen=True)
class MirrorResult:
    added: int
    changed: int
    removed: int
    unchanged: int
    bytes_uploaded: int


def _content_type(key: PurePosixPath) -> str:
    return CONTENT_TYPES.get(key.suffix.lower()) or content_type_for(key)


def _refuse_empty(folder: Path, name: str) -> None:
    if not any(folder.iterdir()):
        raise PreflightError(
            f"{name} is an empty directory. Git tracks none, so in a checkout it is a "
            "submodule that was not checked out, and a mirror does not support submodules; "
            "nothing is planned, since it would read as a folder whose files were removed"
        )


def scan(root: Path, paths: Sequence[str]) -> list[MirrorFile]:
    """Every file under the declared folders of the checkout at `root`, by key.

    A declared folder that is not there stops the run, and so does an empty one,
    at any depth: read as "no files", either would plan the removal of everything
    the bucket holds under it. Git tracks no empty directory, so in a checkout an
    empty one is a submodule that was not checked out. A symbolic link is refused,
    never followed, at or above a declared folder and below it, since it could
    point outside the repository; and so is a Git LFS pointer, which is not the
    file it stands for.
    """
    files: list[MirrorFile] = []
    for declared in paths:
        above = root
        segments = declared.rstrip("/").split("/")
        for depth, segment in enumerate(segments, start=1):
            above = above / segment
            if above.is_symlink():
                name = "/".join(segments[:depth]) + ("/" if depth == len(segments) else "")
                raise PreflightError(
                    f"{name} is a symbolic link; a mirror follows real folders only"
                )
        folder = root / declared
        if not folder.is_dir():
            raise PreflightError(
                f"{declared} is not a directory in the repository at this commit; "
                "nothing is planned, since an unreadable folder would read as an empty one"
            )
        _refuse_empty(folder, declared)
        for path in sorted(folder.rglob("*")):
            key = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise PreflightError(
                    f"{key} is a symbolic link; a mirror holds files only: "
                    "replace it with the file itself, or remove it"
                )
            if path.is_dir():
                _refuse_empty(path, f"{key}/")
                continue
            if not path.is_file():
                raise PreflightError(f"{key} is not a regular file")
            data = path.read_bytes()
            if data.startswith(LFS_POINTER):
                raise PreflightError(
                    f"{key} is a Git LFS pointer, not the file it stands for; "
                    "a mirror does not support Git LFS"
                )
            files.append(
                MirrorFile(
                    key=key,
                    path=path,
                    size=len(data),
                    md5=hashlib.md5(data).hexdigest(),
                    content_type=_content_type(PurePosixPath(key)),
                )
            )
    return sorted(files, key=lambda item: item.key)


def plan(local: Iterable[MirrorFile], remote: Iterable[RemoteObject]) -> MirrorPlan:
    """What a sync would do. Pure.

    A file is unchanged when the object's ETag is its MD5, whatever its size or
    name says. An ETag that is not a plain MD5 (a multipart upload from another
    tool) never matches, so that object is put once and compares exactly afterwards.
    A key the repository does not have is removed, wherever it sits: the bucket
    holds the mirror and nothing else.
    """
    etags = {obj.key: obj.etag.strip('"') for obj in remote}
    planned = MirrorPlan()
    seen: set[str] = set()
    for item in local:
        seen.add(item.key)
        etag = etags.get(item.key)
        if etag is None:
            planned.add.append(item)
        elif etag == item.md5:
            planned.unchanged.append(item)
        else:
            planned.change.append(item)
    planned.remove = sorted(key for key in etags if key not in seen)
    return planned


def execute(
    s3: S3Client, bucket: str, planned: MirrorPlan, commit: str | None, logger: Logger
) -> MirrorResult:
    """Upload, then remove. Single-part uploads only, so an ETag stays an MD5.

    Each upload carries its content type and, in a workflow run, the commit that
    put it (`jaws-commit`). On a versioned bucket a removal only adds a delete
    marker: the sync role holds no permission that erases a version.
    """
    metadata = {"Metadata": {"jaws-commit": commit}} if commit else {}
    for item in planned.upload:
        logger.debug("put %s (%s, %d bytes)", item.key, item.content_type, item.size)
        try:
            response = s3.put_object(
                Bucket=bucket,
                Key=item.key,
                Body=item.path.read_bytes(),
                ContentType=item.content_type,
                **metadata,  # type: ignore[arg-type]
            )
        except Exception as exc:  # boto3 raises several ClientError subclasses
            raise RunError(
                f"upload of s3://{bucket}/{item.key} failed: {exc}. Nothing was removed; "
                "the next sync compares again and finishes the job"
            ) from exc
        # Unchanged is decided by ETag against MD5. If the bucket stopped answering
        # MD5s, every sync would upload every file again, a new version each time.
        etag = str(response.get("ETag") or "").strip('"')
        if etag and etag != item.md5:
            raise RunError(
                f"s3://{bucket}/{item.key} was stored with the ETag {etag}, which is not the "
                "file's MD5. A mirror compares the two, so its bucket's default encryption "
                "must be SSE-S3: otherwise every sync uploads every file again. Nothing "
                "was removed"
            )
    refused: list[str] = []
    for start in range(0, len(planned.remove), DELETE_BATCH):
        batch = planned.remove[start : start + DELETE_BATCH]
        logger.debug("remove %d objects", len(batch))
        try:
            removed = s3.delete_objects(
                Bucket=bucket,
                Delete={"Objects": [{"Key": key} for key in batch], "Quiet": True},
            )
        except Exception as exc:
            raise RunError(f"removing objects from s3://{bucket} failed: {exc}") from exc
        refused += [f"{e.get('Key')} ({e.get('Code')})" for e in removed.get("Errors", [])]
    if refused:
        shown = ", ".join(refused[:20]) + (
            f" and {len(refused) - 20} more" if len(refused) > 20 else ""
        )
        noun = "object" if len(refused) == 1 else "objects"
        raise RunError(f"s3://{bucket} refused to remove {len(refused)} {noun}: {shown}")
    result = MirrorResult(
        added=len(planned.add),
        changed=len(planned.change),
        removed=len(planned.remove),
        unchanged=len(planned.unchanged),
        bytes_uploaded=planned.upload_bytes,
    )
    logger.info(
        "synced s3://%s: %d added, %d changed (%d bytes), %d removed, %d unchanged",
        bucket,
        result.added,
        result.changed,
        result.bytes_uploaded,
        result.removed,
        result.unchanged,
    )
    return result
