"""Private sites: a static site behind the platform's sign-in.

A private site has no stack. The foundation builds its bucket, its distribution
and its sync role from the hub's entry, which also holds its domain and the users
who may sign in, so the repository can change neither. The project's file says
only that it is a private site (`private_site: {}`), and the project's workflow
deploys its built site with `private-site deploy`.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .errors import ConfigError
from .settings import Settings, SyncSection
from .site import SiteConfig, platform_tag_problems


class PrivateSite(BaseModel):
    """A validated private site's file, with everything derived from it and the hub's entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project: str
    #: `<name_root>-<project>`, as the foundation names it. `prod/` is its only prefix.
    bucket: str
    #: The hub entry's domain: the file states none.
    domain: str
    #: `https://<domain>`.
    url: str
    region: str
    #: `<name_root>-<project>-ci-sync`, the one role the project's repository can assume.
    sync_role: str
    #: The platform's cache-control settings (config/tool.yaml `sync`).
    sync_settings: SyncSection

    @classmethod
    def from_config(cls, config: SiteConfig, settings: Settings) -> PrivateSite:
        """The file against the hub's entry: the project must be onboarded there as a
        private site, under the repository the file names. A file can't widen its entry:
        what the foundation built came from the entry alone."""
        project = config.project
        if config.kind != "private-site":
            raise ConfigError(
                f"{project} is a {config.kind} project, not a private site; "
                "this command works on private sites only"
            )
        problems = platform_tag_problems(config.tags, settings)
        entry = settings.projects.get(project)
        if entry is None:
            problems.append(
                f"project {project!r} is not onboarded: add it to config/projects.yaml "
                "under its GitHub owner, with `type: private-site`"
            )
        elif entry.type != "private-site":
            problems.append(
                f"project {project!r} is onboarded as a {entry.type} project in "
                "config/projects.yaml, not a private site"
            )
        elif settings.repository(project) != config.repository:
            problems.append(
                f"repository must be {settings.repository(project)!r}, the repository "
                f"{project} is onboarded under, got {config.repository!r}"
            )
        if problems:
            raise ConfigError("; ".join(problems))
        assert entry is not None and entry.domain is not None  # the registry requires it
        name_root = settings.context.name_root
        return cls(
            project=project,
            bucket=f"{name_root}-{project}",
            domain=entry.domain,
            url=f"https://{entry.domain}",
            region=settings.state.region,
            sync_role=f"{name_root}-{project}-ci-sync",
            sync_settings=settings.sync,
        )
