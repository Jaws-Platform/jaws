"""Mirror projects: a private, versioned bucket that follows folders of a repository.

A mirror project has no stack. The foundation builds its bucket and its two CI
roles from the hub's entry (foundation/mirrors.tf), and the project's own
workflows keep the bucket's current objects equal to the files under the folders
its file names: `mirror plan` on a pull request, `mirror sync` on its main
branch. The repository is the source of truth; nobody writes the bucket directly,
and it can always be rebuilt from the repository (docs/mirrors.md).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .errors import ConfigError
from .settings import Settings
from .site import SiteConfig, platform_tag_problems

MirrorRole = Literal["plan", "sync"]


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
