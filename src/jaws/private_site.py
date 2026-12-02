"""Private sites: a static site behind the platform's sign-in.

A private site has no stack. The foundation builds its bucket, its distribution
and its sync role from the hub's entry, which also holds its domain and the users
who may sign in, so the repository can change neither. The project's file says
only that it is a private site (`private_site: {}`), and the project's workflow
deploys its built site with `private-site deploy`.
"""

from __future__ import annotations

from logging import Logger
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict

from . import sync
from .errors import ConfigError, PreflightError
from .settings import Settings, SyncSection
from .site import SiteConfig, platform_tag_problems

if TYPE_CHECKING:
    from mypy_boto3_cloudfront import CloudFrontClient

#: Past this many changed paths, a deploy invalidates `/*` instead.
MAX_INVALIDATION_PATHS = 100

#: What an invalidation path percent-encodes, with non-ASCII and control characters:
#: RFC 1738's unsafe characters. CloudFront's guide says to encode those and no other,
#: or the old copy is not invalidated, so `*`, `+`, `(` and the like stay literal. A `*`
#: but the last is literal to CloudFront, and a last one only widens the invalidation.
UNSAFE = ' "#%<>[\\]^`{|}'
_LITERAL = "".join(chr(code) for code in range(0x21, 0x7F) if chr(code) not in UNSAFE)

#: What no invalidation path can name: CloudFront takes no `~`, encoded or not, and a
#: `?` starts the path's query string. A key holding one invalidates `/*`.
INEXPRESSIBLE = "~?"

#: The page the edge function serves for `/<folder>/` and `/<folder>`.
INDEX = "index.html"

#: The site's paths under which its distribution serves the mirrors' folders
#: (`/files/<mirror>/<folder>`), so the site's own files never go there.
MIRRORS_ROUTE = "files/"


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


def find_distribution(cloudfront: CloudFrontClient, domain: str) -> str:
    """The ID of the one distribution whose aliases hold `domain`.

    No role the project can assume reads the foundation's outputs, so the deploy
    pages through every distribution's summary (`cloudfront:ListDistributions`) and
    stops, before it uploads anything, unless exactly one carries the domain.
    `CreateInvalidation` is granted on that one distribution alone.
    """
    matches: list[str] = []
    try:
        for page in cloudfront.get_paginator("list_distributions").paginate():
            for summary in page.get("DistributionList", {}).get("Items", []):
                aliases = summary.get("Aliases", {}).get("Items", [])
                if domain in aliases:
                    matches.append(summary["Id"])
    except Exception as exc:  # boto3 raises several ClientError subclasses
        raise PreflightError(
            f"cannot find the CloudFront distribution serving {domain}: "
            f"cloudfront:ListDistributions failed: {exc}"
        ) from exc
    if not matches:
        raise PreflightError(
            f"no CloudFront distribution serves {domain}: the hub's release builds it, so "
            "a private site deploys once the release that adds it has applied. Nothing "
            "was uploaded"
        )
    if len(matches) > 1:
        raise PreflightError(
            f"{len(matches)} CloudFront distributions serve {domain} "
            f"({', '.join(sorted(matches))}), and a private site deploys to exactly one. "
            "Nothing was uploaded"
        )
    return matches[0]


def scan(dist: Path, sync_settings: SyncSection) -> list[sync.LocalFile]:
    """Every file of the built site at `dist`, with its headers, sorted.

    The walk never follows a link. A symbolic link, to a file or a folder, is
    refused: it could reach anything on the runner. So is any file under `files/`,
    where the site's distribution serves its mirrors' folders. Every such path is
    named at once, sorted, before anything is uploaded. A missing folder and one
    without `index.html` are refused too. A page gets `html_cache_control` and
    every other file `cache_control`: a private site has no immutable paths.
    """
    problems: list[tuple[str, str]] = []
    # Without following links, `walk` lists a link to a folder among the files.
    for folder, folders, files in dist.walk():
        for name in (*folders, *files):
            if (folder / name).is_symlink():
                problems.append(((folder / name).relative_to(dist).as_posix(), "a symbolic link"))
        for name in files:
            rel = (folder / name).relative_to(dist).as_posix()
            if rel.startswith(MIRRORS_ROUTE) and not (folder / name).is_symlink():
                problems.append(
                    (rel, f"under {MIRRORS_ROUTE}, where the site serves its mirrors' folders")
                )
    if problems:
        raise PreflightError(
            f"{dist} holds what a private site never deploys, so nothing was uploaded: "
            + "; ".join(f"{rel} is {reason}" for rel, reason in sorted(problems))
        )
    return sync.scan_local(
        dist,
        cache_control=sync_settings.cache_control,
        immutable_cache_control=sync_settings.immutable_cache_control,
        immutable_paths=(),
        html_cache_control=sync_settings.html_cache_control,
    )


def _requested(rel: str) -> list[str]:
    """The paths, under the site's root, that a visitor gets the file at `rel` by: its
    own, and for an index page its folder's, with and without the trailing slash,
    which the edge function rewrites to it. The root's is `/`."""
    if rel == INDEX:
        return [rel, ""]
    if rel.endswith("/" + INDEX):
        folder = rel.removesuffix(INDEX)
        return [rel, folder, folder.removesuffix("/")]
    return [rel]


def invalidation_paths(plan: sync.SyncPlan, logger: Logger) -> list[str]:
    """The paths a deploy invalidates, sorted: every key it uploaded or deleted, and
    for an index page the URIs a visitor requests it by.

    Each is encoded as CloudFront's guide asks: non-ASCII, control and RFC 1738's
    unsafe characters only. A key that no path can name falls back to `/*`, and so
    does a deploy past `MAX_INVALIDATION_PATHS`, counting every path. Nothing
    changed gives none.
    """
    rels = [item.rel_path for item in plan.upload]
    rels += [key.removeprefix(plan.prefix) for key in plan.delete]
    unnamed = sorted(rel for rel in rels if any(char in rel for char in INEXPRESSIBLE))
    if unnamed:
        logger.info(
            "invalidating /*: no invalidation path can name %s, since CloudFront refuses "
            "a ~ and reads a ? as the start of a query string",
            ", ".join(plan.prefix + rel for rel in unnamed),
        )
        return ["/*"]
    paths = sorted({"/" + quote(path, safe=_LITERAL) for rel in rels for path in _requested(rel)})
    if len(paths) > MAX_INVALIDATION_PATHS:
        logger.info(
            "invalidating /*: %d paths changed, more than %d",
            len(paths),
            MAX_INVALIDATION_PATHS,
        )
        return ["/*"]
    return paths
