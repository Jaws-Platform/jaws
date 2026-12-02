"""The Markdown the tool writes: sticky PR comments and step summaries.

Every comment is a branded card: a centred header with the platform's brand, one GitHub alert
that says the single most important thing (no changes / changes / destructive
changes / failed), the detail a reviewer needs without expanding anything, and
a provenance footer. GitHub strips styles from comments, so the layout uses
only what its Markdown keeps: `align`, alerts, tables, `<details>` and `<sub>`.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .product import PLAN_COMMENT_MAX_BYTES
from .settings import BrandSection
from .stack import PLAN_CHANGES, PLAN_NO_CHANGES
from .sync import SyncResult

if TYPE_CHECKING:
    from .email.reconcile import Change, EmailPlan
    from .mirror import MirrorPlan, MirrorResult
    from .settings import EmailSection

PRODUCT = "Jaws"
MARK_HEIGHT = 28
MAX_RESOURCE_ROWS = 40
#: A run summary is read in the run's page, not a pull request: it lists more.
MAX_SUMMARY_ROWS = 500
_MIN_BODY_BYTES = 256
_SEP = " &nbsp;·&nbsp; "

_PLAN_LINE = re.compile(r"^Plan: (\d+) to add, (\d+) to change, (\d+) to destroy\.", re.MULTILINE)
_RESOURCE_LINE = re.compile(
    r"^\s*# (?P<address>\S.*?) (?P<verb>will be created|will be updated in-place|"
    r"must be replaced|will be destroyed|will be read during apply)\s*$",
    re.MULTILINE,
)
_VERB_ACTIONS = {
    "will be created": "create",
    "will be updated in-place": "update",
    "must be replaced": "replace",
    "will be destroyed": "destroy",
    "will be read during apply": "read",
}
_ADD_ICON = "➕"  # noqa: RUF001 -- the emoji, not a plus sign
_ACTION_ICONS = {
    "create": _ADD_ICON,
    "update": "🔄",
    "replace": "♻️",
    "destroy": "🗑️",
    "read": "👁️",
}
_ACTION_LABELS = {
    "create": "create",
    "update": "update in-place",
    "replace": "replace (destroy, then create)",
    "destroy": "destroy",
    "read": "read during apply",
}
_DESTRUCTIVE = {"replace", "destroy"}


@dataclass(frozen=True)
class Provenance:
    """Where a comment came from: the tool version, the commit and the run."""

    version: str
    sha: str | None = None
    commit_url: str | None = None
    run_url: str | None = None
    platform_sha: str | None = None
    platform_url: str | None = None


@dataclass(frozen=True)
class ResourceChange:
    address: str
    action: str


@dataclass(frozen=True)
class PlanSummary:
    """What `terraform plan -no-color` said, parsed from its text."""

    add: int | None
    change: int | None
    destroy: int | None
    resources: tuple[ResourceChange, ...]
    outputs_changed: bool

    @property
    def destructive(self) -> bool:
        return bool(self.destroy) or any(r.action in _DESTRUCTIVE for r in self.resources)


def plan_result_name(exit_code: int) -> str:
    return {PLAN_NO_CHANGES: "no-changes", PLAN_CHANGES: "changes"}.get(exit_code, "failed")


def parse_plan(text: str) -> PlanSummary:
    """Pull the counts and the per-resource actions out of plan text."""
    counts = _PLAN_LINE.search(text)
    add: int | None = None
    change: int | None = None
    destroy: int | None = None
    if counts:
        add, change, destroy = (int(n) for n in counts.groups())
    elif "No changes." in text:
        add = change = destroy = 0
    resources = tuple(
        ResourceChange(m.group("address"), _VERB_ACTIONS[m.group("verb")])
        for m in _RESOURCE_LINE.finditer(text)
    )
    return PlanSummary(add, change, destroy, resources, "Changes to Outputs:" in text)


def truncate_tail(text: str, max_bytes: int) -> tuple[str, bool]:
    """Keep the tail of `text` within `max_bytes`; the tail holds the summary."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False
    tail = encoded[-max_bytes:].decode("utf-8", errors="ignore")
    return tail, True


# -- building blocks ----------------------------------------------------------


def _header(kind: str, subject: str, brand: BrandSection, extra: str | None = None) -> list[str]:
    parts = [f"<b>{kind}</b>", f"<code>{subject}</code>"]
    if extra:
        parts.append(extra)
    name = html.escape(brand.name)
    if brand.mark is None:
        title = name
    elif brand.mark.startswith("https://"):
        title = f'<img src="{html.escape(brand.mark)}" alt="" height="{MARK_HEIGHT}"> {name}'
    else:
        title = f"{html.escape(brand.mark)} {name}"
    return [
        f'<h2 align="center">{title}</h2>',
        f'<p align="center">{_SEP.join(parts)}</p>',
        "",
    ]


def _alert(kind: str, *lines: str) -> list[str]:
    return [f"> [!{kind}]", *(f"> {line}" for line in lines), ""]


def _footer(provenance: Provenance, brand: BrandSection, note: str | None = None) -> list[str]:
    product = f"<b>{PRODUCT}</b> v{provenance.version}"
    parts = [product if brand.name == PRODUCT else f"Built with {product}"]
    if provenance.platform_sha:
        short = f"<code>{html.escape(provenance.platform_sha[:7])}</code>"
        if provenance.platform_url:
            parts.append(f'Platform <a href="{html.escape(provenance.platform_url)}">{short}</a>')
        else:
            parts.append(f"Platform {short}")
    if provenance.sha:
        short = f"<code>{provenance.sha[:7]}</code>"
        if provenance.commit_url:
            parts.append(f'Commit <a href="{provenance.commit_url}">{short}</a>')
        else:
            parts.append(f"Commit <code>{provenance.sha}</code>")
    if provenance.run_url:
        parts.append(f'<a href="{provenance.run_url}">Workflow run</a>')
    if note:
        parts.append(note)
    return ["---", "", f'<p align="center"><sub>{_SEP.join(parts)}</sub></p>']


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _counts_table(summary: PlanSummary) -> list[str]:
    return [
        f"| {_ADD_ICON} Add | 🔄 Change | 🗑️ Destroy |",
        "| :---: | :---: | :---: |",
        f"| **{summary.add}** | **{summary.change}** | **{summary.destroy}** |",
        "",
    ]


def _resource_table(summary: PlanSummary) -> list[str]:
    rows = summary.resources[:MAX_RESOURCE_ROWS]
    lines = ["| | Resource | Action |", "| :---: | --- | --- |"]
    lines += [
        f"| {_ACTION_ICONS[r.action]} | `{_cell(r.address)}` | {_ACTION_LABELS[r.action]} |"
        for r in rows
    ]
    hidden = len(summary.resources) - len(rows)
    if hidden:
        lines.append(f"| … | _and {hidden} more in the full plan output_ | |")
    return [*lines, ""]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _plan_alert(
    exit_code: int,
    summary: PlanSummary,
    subject: str,
    applied_by: str | None = None,
    release: bool = False,
    rollback: bool = False,
) -> list[str]:
    """`applied_by` names the manual workflow that applies the stack (bot stacks);
    without it, merging the pull request applies it (sites, foundation), or for a
    `release`, approving the release does (a hub release's plan before its approval).
    A `rollback`'s plan is the rolled-back-to build's before the rollback's approval: the
    rollback applies nothing, but the next apply with that build would."""
    act = "Approving this release" if release else "Merging this pull request"
    if exit_code == PLAN_NO_CHANGES and rollback:
        return _alert(
            "NOTE",
            f"**No changes.** The infrastructure of `{subject}` already matches the release "
            "this rolls back to: no apply with its build would touch it.",
        )
    if exit_code == PLAN_NO_CHANGES and release:
        return _alert(
            "NOTE",
            f"**No changes.** The infrastructure of `{subject}` already matches this release. "
            "Approving it will not touch it.",
        )
    if exit_code == PLAN_NO_CHANGES:
        if applied_by:
            return _alert(
                "NOTE",
                f"**No changes.** The infrastructure of `{subject}` already matches this pull "
                f"request. A **{applied_by}** would not touch AWS.",
            )
        return _alert(
            "NOTE",
            f"**No changes.** The infrastructure of `{subject}` already matches this pull "
            "request. Merging will not touch AWS.",
        )
    if exit_code != PLAN_CHANGES:
        return _alert(
            "CAUTION",
            "**Plan failed.** Terraform exited with an error before producing a plan. "
            "Its output is below; the debug log is in the workflow run's artifacts.",
        )
    if summary.add is None:
        what = (
            "This plan only updates Terraform outputs; no resources change."
            if summary.outputs_changed
            else "Review the plan output below before "
            + ("approving." if release or rollback else "merging.")
        )
        return _alert("WARNING", f"**Changes pending.** {what}")
    counts = (
        f"**{summary.add}** to add, **{summary.change}** to change, "
        f"**{summary.destroy}** to destroy"
    )
    if rollback:
        lead = (
            "Rolling back changes nothing in AWS by itself, but the next apply with this build "
            "(the sweep, or a by-hand apply) would"
        )
        if summary.destructive:
            return _alert(
                "CAUTION",
                f"**Destructive changes pending.** {lead} destroy or replace "
                f"{_plural(summary.destroy or 0, 'resource')} of `{subject}`: {counts}. "
                "Check every 🗑️ and ♻️ row below before approving.",
            )
        return _alert(
            "WARNING",
            f"**Changes pending.** {lead} change the infrastructure of `{subject}`: {counts}.",
        )
    if applied_by:
        manual = (
            f" Merging this pull request alone changes nothing: `{subject}` is applied by "
            f"hand with **{applied_by}**."
        )
        if summary.destructive:
            return _alert(
                "CAUTION",
                f"**Destructive changes pending.** The next **{applied_by}** would destroy or "
                f"replace {_plural(summary.destroy or 0, 'resource')} of `{subject}`: {counts}."
                f"{manual} Check every 🗑️ and ♻️ row below before running it.",
            )
        return _alert(
            "WARNING",
            f"**Changes pending.** The next **{applied_by}** would change the infrastructure "
            f"of `{subject}`: {counts}.{manual}",
        )
    if summary.destructive:
        return _alert(
            "CAUTION",
            f"**Destructive changes pending.** {act} will destroy or "
            f"replace {_plural(summary.destroy or 0, 'resource')} of `{subject}`: {counts}. "
            "Check every 🗑️ and ♻️ row below before approving.",
        )
    return _alert(
        "WARNING",
        f"**Changes pending.** {act} will change the infrastructure of `{subject}`: {counts}.",
    )


# -- comments -----------------------------------------------------------------


def plan_comment(
    exit_code: int,
    plan_text: str,
    max_bytes: int,
    subject: str,
    provenance: Provenance,
    applied_by: str | None = None,
    *,
    brand: BrandSection,
    release: bool = False,
    rollback: bool = False,
) -> str:
    """The sticky plan comment. `max_bytes` bounds the whole comment. `applied_by`
    names the manual workflow for stacks that merging does not apply. A `release`'s is
    the plan a hub's release shows before its prod approval, worded for that approval."""
    summary = parse_plan(plan_text)
    failed = exit_code not in (PLAN_NO_CHANGES, PLAN_CHANGES)
    head = _header("Terraform plan", subject, brand) + _plan_alert(
        exit_code, summary, subject, applied_by, release, rollback
    )
    if exit_code == PLAN_CHANGES and summary.add is not None:
        head += _counts_table(summary)
    if exit_code == PLAN_CHANGES and summary.resources:
        head += _resource_table(summary)
    details = "<details open>" if failed else "<details>"
    title = "Terraform output" if failed else "Full plan output"
    head += [f"{details}<summary>📄 {title}</summary>", ""]
    truncated_note = "_Plan output truncated to its tail; the full plan is in the run's artifacts._"
    note = (
        "Planned before the release's approval"
        if release
        else "Planned before the rollback's approval"
        if rollback
        else "Updated on every push"
    )
    tail = ["```", "", "</details>", "", *_footer(provenance, brand, note), ""]

    fixed = "\n".join([*head, truncated_note, "", "```hcl", *tail]).encode("utf-8")
    budget = max(max_bytes - len(fixed) - 1, _MIN_BODY_BYTES)  # -1: the newline before the body
    body, truncated = truncate_tail(plan_text.rstrip("\n"), budget)
    lines = list(head)
    if truncated:
        lines += [truncated_note, ""]
    lines += ["```hcl", body, *tail]
    return "\n".join(lines)


@dataclass(frozen=True)
class StackSection:
    """One stack of a multi-stack plan comment. `exit_code` is None when the
    stack was not planned; `note` is Markdown shown above its plan."""

    title: str
    exit_code: int | None
    plan_text: str = ""
    note: str | None = None


def _overall_exit_code(sections: list[StackSection]) -> int:
    codes = [s.exit_code for s in sections if s.exit_code is not None]
    if any(code not in (PLAN_NO_CHANGES, PLAN_CHANGES) for code in codes) or not codes:
        return -1
    return PLAN_CHANGES if PLAN_CHANGES in codes else PLAN_NO_CHANGES


def _merged_summary(sections: list[StackSection]) -> PlanSummary:
    summaries = [parse_plan(s.plan_text) for s in sections if s.exit_code is not None]

    def total(values: list[int | None]) -> int | None:
        return None if any(v is None for v in values) else sum(v or 0 for v in values)

    return PlanSummary(
        add=total([p.add for p in summaries]),
        change=total([p.change for p in summaries]),
        destroy=total([p.destroy for p in summaries]),
        resources=tuple(r for p in summaries for r in p.resources),
        outputs_changed=any(p.outputs_changed for p in summaries),
    )


def stacks_plan_comment(
    sections: list[StackSection],
    checks_markdown: str | None,
    max_bytes: int,
    subject: str,
    provenance: Provenance,
    applied_by: str | None = None,
    *,
    brand: BrandSection,
) -> str:
    """One sticky plan comment for a project of several stacks, with the check
    table. `max_bytes` bounds the whole comment; the plan bodies share it."""
    exit_code = _overall_exit_code(sections)
    head = _header("Terraform plan", subject, brand)
    head += _plan_alert(exit_code, _merged_summary(sections), subject, applied_by)
    parts: list[tuple[list[str], str | None]] = []  # (lines before the body, the body)
    for section in sections:
        lines = [f"### {section.title}", ""]
        if section.note:
            lines += [section.note.rstrip("\n"), ""]
        failed = section.exit_code not in (PLAN_NO_CHANGES, PLAN_CHANGES)
        if section.exit_code is None or (failed and not section.plan_text.strip()):
            parts.append((lines, None))
            continue
        summary = parse_plan(section.plan_text)
        if section.exit_code == PLAN_NO_CHANGES:
            lines += ["No changes.", ""]
        if section.exit_code == PLAN_CHANGES and summary.add is not None:
            lines += _counts_table(summary)
        if section.exit_code == PLAN_CHANGES and summary.resources:
            lines += _resource_table(summary)
        details = "<details open>" if failed else "<details>"
        title = "Terraform output" if failed else "Full plan output"
        lines += [f"{details}<summary>📄 {title}</summary>", "", "```hcl"]
        parts.append((lines, section.plan_text.rstrip("\n")))
    after_body = ["```", "", "</details>", ""]
    checks = ["### Preflight checks", "", checks_markdown, ""] if checks_markdown else []
    tail = [*checks, *_footer(provenance, brand, "Updated on every push"), ""]
    truncated_note = "_Plan output truncated to its tail; the full plan is in the run's artifacts._"

    bodies = [body for _, body in parts if body is not None]
    fixed_lines = list(head)
    for lines, body in parts:
        fixed_lines += lines
        if body is not None:
            fixed_lines += [truncated_note, "", *after_body]
    fixed = len("\n".join([*fixed_lines, *tail]).encode("utf-8")) + len(bodies)
    budget = max((max_bytes - fixed) // max(len(bodies), 1), _MIN_BODY_BYTES)

    out = list(head)
    for lines, body in parts:
        if body is None:
            out += lines
            continue
        text, truncated = truncate_tail(body, budget)
        if truncated:
            out += [*lines[:-1], truncated_note, "", lines[-1]]
        else:
            out += lines
        out += [text, *after_body]
    return "\n".join([*out, *tail])


def preview_comment(
    url: str, pr: int, subject: str, provenance: Provenance, *, brand: BrandSection
) -> str:
    built = "this pull request"
    if provenance.sha:
        short = f"`{provenance.sha[:7]}`"
        built = f"[{short}]({provenance.commit_url})" if provenance.commit_url else short
    lines = _header("Preview", subject, brand, f"#{pr}")
    lines += _alert(
        "TIP",
        f"**Preview deployed.** The site built from this pull request is live at **{url}**",
    )
    lines += [
        "| | |",
        "| --- | --- |",
        f"| 🌐 Preview | **{url}** |",
        f"| 🔖 Built from | {built} |",
        "| ♻️ Lifecycle | Updated on every push, removed when the pull request closes |",
        "",
    ]
    lines += _footer(provenance, brand)
    return "\n".join(lines) + "\n"


def preview_removed_comment(
    pr: int, subject: str, provenance: Provenance, *, brand: BrandSection
) -> str:
    lines = _header("Preview", subject, brand, f"#{pr}")
    lines += _alert(
        "NOTE",
        f"**Preview removed.** Pull request #{pr} is closed, so its preview of `{subject}` "
        "has been deleted.",
    )
    lines += _footer(provenance, brand)
    return "\n".join(lines) + "\n"


# -- mirror plans -------------------------------------------------------------


def _size(count: int) -> str:
    """A byte count as a person reads it: `512 B`, `84 KB`, `1.2 MB`."""
    if count < 1024:
        return f"{count} B"
    if count < 1024**2:
        return f"{count / 1024:.0f} KB"
    if count < 1024**3:
        return f"{count / 1024**2:.1f} MB"
    return f"{count / 1024**3:.1f} GB"


#: Markdown stays live inside an HTML code span, so a name such as `__init__.py`
#: would show as bold `init.py`, and a name could draw a link or an image. Each mark
#: becomes its character reference (none of them holds `&`, `#` or `;`).
_MARKDOWN_MARKS = {
    "\\": "&#92;",
    "|": "&#124;",
    "`": "&#96;",
    "*": "&#42;",
    "_": "&#95;",
    "[": "&#91;",
    "]": "&#93;",
    "(": "&#40;",
    ")": "&#41;",
    "!": "&#33;",
    "~": "&#126;",
}


def _key_cell(key: str) -> str:
    """An object key as one table cell. A key is any bytes a repository's path can
    hold, so nothing in it may end the cell, the code span or the row."""
    escaped = html.escape(key)
    for mark, entity in _MARKDOWN_MARKS.items():
        escaped = escaped.replace(mark, entity)
    return f"<code>{' '.join(escaped.split())}</code>"


def _mirror_rows(plan: MirrorPlan) -> list[str]:
    """One row per file a sync would touch: what leaves the bucket first, since that
    is what a reviewer must not miss, then what is added, then what changes."""
    rows = [f"| 🗑️ | {_key_cell(key)} | kept as a prior version |" for key in plan.remove]
    rows += [f"| {_ADD_ICON} | {_key_cell(f.key)} | {_size(f.size)} |" for f in plan.add]
    rows += [f"| 🔄 | {_key_cell(f.key)} | {_size(f.size)} |" for f in plan.change]
    return rows


def _mirror_alert(plan: MirrorPlan, bucket: str) -> list[str]:
    where = f"`s3://{bucket}/`"
    if not plan.changes:
        return _alert(
            "NOTE",
            f"**No changes.** The bucket already matches: merging will not change {where}.",
        )
    parts = []
    if plan.add:
        parts.append(f"adds {_plural(len(plan.add), 'file')}")
    if plan.change:
        parts.append(f"changes {_plural(len(plan.change), 'file')}")
    if not plan.remove:
        return _alert("WARNING", f"**Changes pending.** Merging {' and '.join(parts)} in {where}.")
    count = len(plan.remove)
    verb = "leaves" if count == 1 else "leave"
    also = f" It also {' and '.join(parts)}." if parts else ""
    return _alert(
        "CAUTION",
        f"**{_plural(count, 'file')} {verb} the bucket's current view.** Merging removes "
        f"{'it' if count == 1 else 'them'} from {where}.{also}",
        "Nothing is erased: the bucket is versioned, so each stays as a prior version.",
    )


def mirror_plan_comment(
    plan: MirrorPlan | None,
    bucket: str,
    subject: str,
    retention: str | None,
    max_bytes: int,
    provenance: Provenance,
    *,
    brand: BrandSection,
    error: str | None = None,
) -> str:
    """The sticky comment of a mirror project's pull request: what merging would do
    to the bucket. `error` (with no plan) is a plan that could not be made; with no
    `retention` either, the file itself could not be read, and nothing is said of a
    bucket. `max_bytes` bounds the whole comment: rows are dropped, and counted, to fit."""
    head = _header("Mirror plan", subject, brand)
    bucket_line = [f"**Bucket:** versioned · {retention}", ""] if retention is not None else []
    tail = [*bucket_line, *_footer(provenance, brand, "Updated on every push"), ""]
    if plan is None:
        # An error can quote a file's name, which is any text: in a <pre> block, escaped,
        # it can end neither the block nor the comment's layout.
        message = html.escape(error or "no error message").replace("`", "&#96;")
        body = [*_alert("CAUTION", "**The mirror plan failed.**"), f"<pre>{message}</pre>", ""]
        return "\n".join([*head, *body, *tail])
    head += _mirror_alert(plan, bucket)
    if not plan.changes:
        return "\n".join([*head, *tail])
    table = ["| | File | Size |", "| :---: | --- | ---: |"]
    rows = _mirror_rows(plan)
    shown = rows[:MAX_RESOURCE_ROWS]

    def render(visible: list[str]) -> str:
        hidden = len(rows) - len(visible)
        more = [f"| … | _and {hidden} more_ | |"] if hidden else []
        return "\n".join([*head, *table, *visible, *more, "", *tail])

    comment = render(shown)
    while shown and len(comment.encode("utf-8")) > max_bytes:
        shown = shown[:-1]
        comment = render(shown)
    return comment


def mirror_sync_summary(
    bucket: str, plan: MirrorPlan, result: MirrorResult, commit: str | None
) -> str:
    """The run summary of a sync: where, at which commit, and every file it touched."""
    lines = ["## Mirror synced", "", f"- `s3://{bucket}/`"]
    if commit:
        lines.append(f"- commit `{commit[:7]}`")
    if not plan.changes:
        lines.append(f"- the bucket already matched: {result.unchanged} unchanged")
        return "\n".join(lines) + "\n"
    lines.append(
        f"- {result.added} added, {result.changed} changed, {result.removed} removed, "
        f"{result.unchanged} unchanged ({_size(result.bytes_uploaded)} uploaded)"
    )
    rows = _mirror_rows(plan)
    lines += ["", "| | File | Size |", "| :---: | --- | ---: |", *rows[:MAX_SUMMARY_ROWS]]
    if len(rows) > MAX_SUMMARY_ROWS:
        lines.append(f"| … | _and {len(rows) - MAX_SUMMARY_ROWS} more_ | |")
    return "\n".join(lines) + "\n"


# -- email plans --------------------------------------------------------------

#: What each kind of change does, as a reviewer reads it; `{detail}` is the change's.
_EMAIL_TEXT = {
    "verify-ownership": "verify the domain's ownership",
    "enable-hosting": "turn on mail hosting for the domain",
    "verify-mx": "verify the MX records",
    "verify-spf": "verify the SPF record",
    "verify-dkim": "verify DKIM selector {detail}",
    "default-dkim": "make DKIM selector {detail} the default",
    "create": "create the mailbox, as {detail}",
    "display-name": "set the display name to {detail}",
    "move-alias": "move alias {detail} to it",
    "add-alias": "add alias {detail}",
    "enable": "enable the mailbox",
    "disable": "disable the mailbox: it refuses new mail, and keeps its mail and aliases",
    "remove-alias": "remove alias {detail}: mail for it will be refused",
}
_EMAIL_ICONS = {
    "create": _ADD_ICON,
    "add-alias": _ADD_ICON,
    "display-name": "🔄",
    "move-alias": "🔄",
    "enable": "🔄",
    "disable": "⛔",
    "remove-alias": "🗑️",
}
_EMAIL_DOMAIN_ICON = "🌐"
#: What the counts in a WARNING say, per kind: (verb, noun).
_EMAIL_COUNTS = (
    ("create", "creates", "mailbox"),
    ("display-name", "renames", "mailbox"),
    ("add-alias", "adds", "alias"),
    ("move-alias", "moves", "alias"),
    ("enable", "enables", "mailbox"),
)
_EMAIL_DOMAIN_KINDS = frozenset(
    {
        "verify-ownership",
        "enable-hosting",
        "verify-mx",
        "verify-spf",
        "verify-dkim",
        "default-dkim",
    }
)
#: What an address the comment must not name becomes (an unmanaged mailbox's).
_UNMANAGED = "another mailbox"


def _email_plural(count: int, noun: str) -> str:
    if count == 1:
        return f"1 {noun}"
    return f"{count} {'mailboxes' if noun == 'mailbox' else noun + 'es'}"


def email_change_text(change: Change) -> str:
    """One change as plain text, for a table row or the owner's terminal."""
    return _EMAIL_TEXT[change.kind].format(detail=change.detail)


def _escape(text: str) -> str:
    """Free text (a display name, a message) as Markdown that stays text."""
    escaped = html.escape(text)
    for mark, entity in _MARKDOWN_MARKS.items():
        escaped = escaped.replace(mark, entity)
    return " ".join(escaped.split())


def _email_rows(changes: tuple[Change, ...] | list[Change]) -> list[str]:
    rows = []
    for change in changes:
        icon = _EMAIL_ICONS.get(change.kind, _EMAIL_DOMAIN_ICON)
        rows.append(
            f"| {icon} | {_key_cell(change.address)} | {_escape(email_change_text(change))} |"
        )
    return rows


def _email_hidden(plan: EmailPlan, section: EmailSection | None) -> list[str]:
    """The addresses the comment must not name: the unmanaged mailboxes, and their
    aliases that aren't the section's own. Longest first, so none hides in another."""
    own: set[str] = set()
    if section is not None:
        own = {section.address(n).lower() for n in [*section.mailboxes, *section.aliases]}
    hidden = set(plan.unmanaged)
    for address in plan.unmanaged:
        mailbox = plan.observed.get(address)
        if mailbox is not None:
            hidden |= {a.lower() for a in mailbox.aliases} - own
    return sorted(hidden - own, key=len, reverse=True)


def _scrub(text: str, hidden: list[str]) -> str:
    """`text` without the hidden addresses, whole ones only: `jo@d` is not in `bigjo@d`."""
    for address in hidden:
        pattern = rf"(?<![\w.+%-]){re.escape(address)}(?![\w-]|\.\w)"
        text = re.sub(pattern, _UNMANAGED, text, flags=re.IGNORECASE)
    return text


def scrub_email_refusals(
    plan: EmailPlan, section: EmailSection | None, refusals: Sequence[str]
) -> list[str]:
    """The plan's refusals as the comment shows them: no unmanaged mailbox named."""
    hidden = _email_hidden(plan, section)
    return [_scrub(refusal, hidden) for refusal in refusals]


def _email_alert(plan: EmailPlan, hidden: list[str]) -> list[str]:
    if plan.refusals:
        return _alert(
            "CAUTION",
            "**This email plan can't be applied.** The check fails until each is fixed:",
            *(f"- {_escape(_scrub(refusal, hidden))}" for refusal in plan.refusals),
        )
    if not plan.changes:
        return _alert("NOTE", "**No changes.** The release will change nothing at the provider.")
    counts = []
    for kind, verb, noun in _EMAIL_COUNTS:
        count = sum(1 for c in plan.changes if c.kind == kind)
        if count:
            counts.append(f"{verb} {_email_plural(count, noun)}")
    steps = sum(1 for c in plan.changes if c.kind in _EMAIL_DOMAIN_KINDS)
    if steps:
        counts.append(f"takes {steps} domain {'step' if steps == 1 else 'steps'}")
    refused = [
        c.detail if c.kind == "remove-alias" else c.address
        for c in plan.changes
        if c.kind in {"remove-alias", "disable"}
    ]
    if not refused:
        return _alert("WARNING", f"**Changes pending.** The release {', '.join(counts)}.")
    names = ", ".join(_key_cell(r) for r in refused)
    also = f" It also {', '.join(counts)}." if counts else ""
    return _alert(
        "CAUTION",
        f"**{_email_plural(len(refused), 'address')} will refuse mail.** The release removes "
        f"or disables {names}: mail for {'it' if len(refused) == 1 else 'them'} will be "
        f"refused.{also}",
    )


def _check(ok: bool, yes: str = "verified", no: str = "not verified") -> str:
    return f"✅ {yes}" if ok else f"❌ {no}"


def _email_state(plan: EmailPlan, section: EmailSection | None) -> list[str]:
    state = plan.state
    if state is None:
        return []
    rows = [
        f"| Ownership | {_check(state.ownership_verified)} |",
        f"| Mail hosting | {_check(state.hosting_enabled, 'on', 'off')} |",
        f"| MX | {_check(state.mx_verified)} |",
        f"| SPF | {_check(state.spf_verified)} |",
    ]
    for selector in state.dkim:
        default = ", default" if selector.default else ""
        rows.append(
            f"| DKIM {_key_cell(selector.selector)} | {_check(selector.verified)}{default} |"
        )
    if not state.dkim:
        rows.append("| DKIM | ❌ no selector: mail isn't signed |")
    if section is not None:
        rows.append(
            f"| DMARC | <code>p={section.dmarc.policy}</code>, published from the section |"
        )
    return ["| Domain | State |", "| --- | --- |", *rows, ""]


def _email_facts(plan: EmailPlan) -> list[str]:
    licenses = plan.licenses
    if licenses is None:
        seats = "**Licenses:** the provider didn't report license counts"
    else:
        free = licenses.total - licenses.used
        seats = f"**Licenses:** {licenses.used} in use, {free} free ({licenses.total} bought)"
    count = len(plan.unmanaged)
    left = (
        f"**Not managed:** {_email_plural(count, 'mailbox')} on the domain "
        f"{'isn' if count == 1 else 'aren'}'t in the section; Jaws leaves "
        f"{'it' if count == 1 else 'them'} alone"
    )
    return [f"{seats}<br>", left, ""]


def _email_paste(plan: EmailPlan) -> list[str]:
    if not plan.missing_dkim:
        return []
    lines = [f"    {json.dumps(s.selector)}: {json.dumps(s.public_key)}" for s in plan.missing_dkim]
    return [
        "**DKIM selectors the section lacks.** To publish them, add their lines under "
        "`zoho.dkim` in `config/email.yaml`:",
        "",
        "```yaml",
        "  zoho:",
        "    dkim:",
        *(f"  {line}" for line in lines),
        "```",
        "",
    ]


def email_plan_comment(
    plan: EmailPlan | None,
    provenance: Provenance,
    brand: BrandSection,
    error: str | None = None,
    *,
    section: EmailSection | None = None,
    max_bytes: int = PLAN_COMMENT_MAX_BYTES,
    release: bool = False,
) -> str:
    """The sticky comment of a hub pull request's email plan: what the release will do
    at the provider. `error` (with no plan) is a plan that could not be made. The
    comment names only the section's own addresses: the mailboxes it leaves alone are
    counted. `section` gives the subject and the DMARC row. `max_bytes` bounds it: change
    rows are dropped, and counted, to fit. A `release`'s is the plan a hub release shows
    before its approval."""
    subject = section.domain if section is not None else plan.domain if plan else "email"
    head = _header("Email plan", subject, brand)
    note = "Planned before the release's approval" if release else "Updated on every push"
    tail = _footer(provenance, brand, note)
    if plan is None:
        message = html.escape(error or "no error message").replace("`", "&#96;")
        body = [*_alert("CAUTION", "**The email plan failed.**"), f"<pre>{message}</pre>", ""]
        return "\n".join([*head, *body, *tail, ""])
    hidden = _email_hidden(plan, section)
    head += _email_alert(plan, hidden)
    after = [*_email_state(plan, section), *_email_facts(plan), *_email_paste(plan), *tail, ""]
    rows = _email_rows(plan.changes)
    if not rows:
        return "\n".join([*head, *after])
    table = ["| | Address | Change |", "| :---: | --- | --- |"]

    def render(visible: list[str]) -> str:
        hidden_rows = len(rows) - len(visible)
        more = [f"| … | _and {hidden_rows} more_ | |"] if hidden_rows else []
        return "\n".join([*head, *table, *visible, *more, "", *after])

    shown = rows[:MAX_RESOURCE_ROWS]
    comment = render(shown)
    while shown and len(comment.encode("utf-8")) > max_bytes:
        shown = shown[:-1]
        comment = render(shown)
    return comment


def email_apply_summary(
    domain: str,
    changes: list[Change] | tuple[Change, ...],
    refusals: tuple[str, ...] = (),
) -> str:
    """The run summary of an email apply: what it changed, or why it refused to."""
    if refusals:
        lines = [
            "## Email apply: refused",
            "",
            f"Nothing was changed at the provider for `{domain}`; the plan refuses:",
            "",
            *(f"- {_escape(r)}" for r in refusals),
        ]
        return "\n".join(lines) + "\n"
    if not changes:
        return f"## Email apply: no-changes\n\n- `{domain}` already matched the section\n"
    lines = [
        "## Email apply: applied",
        "",
        f"- `{domain}`: {len(changes)} {'change' if len(changes) == 1 else 'changes'}",
        "",
        "| | Address | Change |",
        "| :---: | --- | --- |",
        *_email_rows(list(changes))[:MAX_SUMMARY_ROWS],
    ]
    return "\n".join(lines) + "\n"


# -- step summaries -----------------------------------------------------------


def sync_summary(title: str, url: str, result: SyncResult, invalidation_id: str | None) -> str:
    lines = [
        f"## {title}",
        "",
        f"- {url}",
        f"- {result.uploaded} uploaded ({result.bytes_uploaded} bytes), "
        f"{result.unchanged} unchanged, {result.deleted} deleted",
    ]
    if invalidation_id:
        lines.append(f"- CloudFront invalidation `{invalidation_id}` created")
    return "\n".join(lines) + "\n"


def run_summary(title: str, items: dict[str, str]) -> str:
    lines = [f"## {title}", ""]
    lines += [f"- {key}: {value}" for key, value in items.items()]
    return "\n".join(lines) + "\n"
