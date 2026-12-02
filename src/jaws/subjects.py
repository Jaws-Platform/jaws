"""Which form of GitHub's OIDC subject each trusted repository presents.

GitHub signs a workflow's token with a `sub` claim in one of two forms: the name form
`repo:<owner>/<name>:...` and the immutable form
`repo:<owner>@<owner_id>/<name>@<repository_id>:...`. GitHub issues the immutable form
by default for repositories created since 2026-07-15 and for older ones that opt in.
When a repository's IDs are known, the CI roles trust the immutable form only, and the
name form only where `trust_name_subject` keeps it. A repository that still issues the
name form without that flag would be locked out.

GitHub offers no API that says which form a repository issues, but every sign-in says
so: CloudTrail records each `AssumeRoleWithWebIdentity` with the token's subject as
the web identity's user name. `jaws platform subjects` reads those events over a recent
window and reports, for each repository the roles trust, which forms it signed in with.
It reads CloudTrail and nothing else, and changes nothing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from .settings import Settings

#: The OIDC provider whose sign-ins are GitHub Actions'.
GITHUB_ISSUER = "token.actions.githubusercontent.com"

#: The project types whose own repository a CI role trusts. A Databricks project's
#: repository signs in to Databricks, not to AWS: its roles trust the platform's
#: repositories, which the check covers anyway.
TRUSTED_PROJECT_TYPES = ("site", "bot", "research", "mirror", "private-site")

_IMMUTABLE = re.compile(r"^repo:([^/@:]+)@(\d+)/([^/@:]+)@(\d+):")
_NAME = re.compile(r"^repo:([^/@:]+)/([^/@:]+):")

Form = Literal["name", "immutable"]


@dataclass(frozen=True)
class TrustedRepository:
    """A repository the CI roles trust, with the IDs its immutable subject carries."""

    repository: str
    owner_id: str
    repository_id: str
    trust_name_subject: bool
    #: What trusts it: `platform.repositories` or the project keys.
    trusted_as: tuple[str, ...]


@dataclass(frozen=True)
class SignIn:
    """One GitHub Actions sign-in, as CloudTrail recorded it."""

    subject: str
    role_arn: str | None
    failed: bool


@dataclass
class Tally:
    """A repository's sign-ins by subject form, and whether they succeeded."""

    signed_in: dict[Form, int] = field(default_factory=lambda: {"name": 0, "immutable": 0})
    refused: dict[Form, int] = field(default_factory=lambda: {"name": 0, "immutable": 0})


@dataclass(frozen=True)
class Finding:
    repository: TrustedRepository
    tally: Tally
    #: ok: nothing to do. problem: it would lose its roles. unknown: no sign-in to go
    #: by. stale: it keeps the name form but signs in only in the immutable one.
    status: Literal["ok", "problem", "unknown", "stale"]
    message: str


def trusted_repositories(settings: Settings) -> list[TrustedRepository]:
    """Every repository a CI role trusts: the platform's, then each project's, once each.

    A repository listed twice (a project whose repository is also the platform's) keeps
    the name form if either entry asks for it, since one role per entry trusts it."""
    found: dict[str, TrustedRepository] = {}

    def add(repository: str, owner_id: str, repository_id: str, flag: bool, by: str) -> None:
        known = found.get(repository)
        if known is None:
            found[repository] = TrustedRepository(repository, owner_id, repository_id, flag, (by,))
            return
        found[repository] = TrustedRepository(
            repository,
            owner_id,
            repository_id,
            known.trust_name_subject or flag,
            (*known.trusted_as, by),
        )

    for entry in settings.platform.repositories:
        add(
            entry.repository,
            entry.owner_id,
            entry.repository_id,
            entry.trust_name_subject,
            "platform.repositories",
        )
    for owner, group in settings.owners.items():
        for key, project in group.projects.items():
            if project.type not in TRUSTED_PROJECT_TYPES:
                continue
            add(
                f"{owner}/{project.repository}",
                group.owner_id,
                project.repository_id,
                project.trust_name_subject,
                key,
            )
    return list(found.values())


def parse_event(event: Mapping[str, Any]) -> SignIn | None:
    """A `lookup_events` record as a GitHub sign-in, or None if it is not one."""
    raw = event.get("CloudTrailEvent")
    if not isinstance(raw, str):
        return None
    try:
        detail = json.loads(raw)
    except ValueError:
        return None
    identity = detail.get("userIdentity") or {}
    provider = str(identity.get("identityProvider") or "")
    subject = identity.get("userName")
    if not provider.endswith(GITHUB_ISSUER) or not isinstance(subject, str):
        return None
    role = (detail.get("requestParameters") or {}).get("roleArn")
    return SignIn(
        subject=subject,
        role_arn=role if isinstance(role, str) else None,
        failed=bool(detail.get("errorCode")),
    )


def lookup_sign_ins(cloudtrail: Any, start: datetime, end: datetime) -> Iterable[SignIn]:
    """Every GitHub Actions `AssumeRoleWithWebIdentity` CloudTrail holds in [start, end]."""
    pages = cloudtrail.get_paginator("lookup_events").paginate(
        LookupAttributes=[
            {"AttributeKey": "EventName", "AttributeValue": "AssumeRoleWithWebIdentity"}
        ],
        StartTime=start,
        EndTime=end,
    )
    for page in pages:
        for event in page.get("Events", []):
            sign_in = parse_event(event)
            if sign_in is not None:
                yield sign_in


def classify(
    subject: str, repositories: Iterable[TrustedRepository]
) -> tuple[TrustedRepository, Form] | None:
    """The trusted repository a subject names, and in which form; None for another's.

    The immutable form is matched on the repository's ID (a rename keeps it), the name
    form on `<owner>/<name>` exactly, as IAM compares it."""
    immutable = _IMMUTABLE.match(subject)
    if immutable:
        owner_id, repository_id = immutable[2], immutable[4]
        for repository in repositories:
            if repository.repository_id == repository_id and repository.owner_id == owner_id:
                return repository, "immutable"
        return None
    name = _NAME.match(subject)
    if name:
        full = f"{name[1]}/{name[2]}"
        for repository in repositories:
            if repository.repository == full:
                return repository, "name"
    return None


def tally(sign_ins: Iterable[SignIn], repositories: list[TrustedRepository]) -> dict[str, Tally]:
    """Each trusted repository's sign-ins by form, keyed by `<owner>/<name>`."""
    tallies = {r.repository: Tally() for r in repositories}
    for sign_in in sign_ins:
        match = classify(sign_in.subject, repositories)
        if match is None:
            continue
        repository, form = match
        counts = tallies[repository.repository]
        (counts.refused if sign_in.failed else counts.signed_in)[form] += 1
    return tallies


def findings(repositories: list[TrustedRepository], tallies: Mapping[str, Tally]) -> list[Finding]:
    """What each repository's sign-ins say about the subject form its roles must trust."""
    out: list[Finding] = []
    for repository in repositories:
        counts = tallies[repository.repository]
        name = counts.signed_in["name"] + counts.refused["name"]
        immutable = counts.signed_in["immutable"] + counts.refused["immutable"]
        if name and not repository.trust_name_subject:
            out.append(
                Finding(
                    repository,
                    counts,
                    "problem",
                    "issues the name form: without the name form its roles refuse it. Set "
                    "`trust_name_subject: true` on its entry, or opt it in to immutable "
                    "subjects on GitHub",
                )
            )
        elif name:
            out.append(
                Finding(
                    repository,
                    counts,
                    "ok",
                    "issues the name form, which `trust_name_subject` keeps; remove the flag "
                    "once it is opted in to immutable subjects on GitHub",
                )
            )
        elif immutable and repository.trust_name_subject:
            out.append(
                Finding(
                    repository,
                    counts,
                    "stale",
                    "signs in in the immutable form only: `trust_name_subject` can go",
                )
            )
        elif immutable:
            out.append(Finding(repository, counts, "ok", "issues the immutable form"))
        else:
            out.append(
                Finding(
                    repository,
                    counts,
                    "unknown",
                    "no sign-in in the window: run one of its workflows, or look at its OIDC "
                    "settings on GitHub",
                )
            )
    return out


def render(found: list[Finding], days: int, regions: Iterable[str]) -> str:
    """The report: a Markdown table, one row per repository, problems first."""
    order = {"problem": 0, "unknown": 1, "stale": 2, "ok": 3}
    lines = [
        f"GitHub OIDC subjects over the last {days} days ({', '.join(regions)}):",
        "",
        "| Repository | Trusted as | Name form | Immutable form | Keeps name form | Status |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for f in sorted(found, key=lambda f: (order[f.status], f.repository.repository)):
        counts = f.tally

        def cell(form: Form, counts: Tally = counts) -> str:
            refused = counts.refused[form]
            return f"{counts.signed_in[form]}" + (f" ({refused} refused)" if refused else "")

        lines.append(
            f"| `{f.repository.repository}` | {', '.join(f.repository.trusted_as)} "
            f"| {cell('name')} | {cell('immutable')} "
            f"| {'yes' if f.repository.trust_name_subject else 'no'} "
            f"| {f.status}: {f.message} |"
        )
    return "\n".join(lines)
