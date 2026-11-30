from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from jaws.email.provider import DkimSelector, Licenses
from jaws.email.reconcile import Change, EmailPlan
from jaws.mirror import MirrorFile, MirrorPlan, MirrorResult
from jaws.report import (
    MAX_RESOURCE_ROWS,
    PRODUCT,
    Provenance,
    StackSection,
    email_apply_summary,
    email_plan_comment,
    mirror_plan_comment,
    mirror_sync_summary,
    parse_plan,
    plan_comment,
    plan_result_name,
    preview_comment,
    preview_removed_comment,
    stacks_plan_comment,
    sync_summary,
    truncate_tail,
)
from jaws.settings import BrandSection
from jaws.stack import PLAN_CHANGES, PLAN_ERROR, PLAN_NO_CHANGES
from jaws.sync import SyncResult
from tests.conftest import fixture_settings
from tests.email_fakes import mailbox, verified_domain

JAWS = BrandSection()
ACME = BrandSection(name="Acme Platform", mark="🔧")
IMAGE = "https://raw.githubusercontent.com/Example-Org/example-branding/main/mark.png"
KINDS = ["plan", "stacks", "preview", "removed"]

HUB_COMMIT = "0123456789abcdef0123456789abcdef01234567"
HUB_URL = f"https://github.com/Example-Hub/platform/commit/{HUB_COMMIT}"

PROVENANCE = Provenance(
    version="0.9.1",
    sha="193fcc3deadbeef0000000000000000000000000",
    commit_url="https://github.com/o/r/commit/193fcc3deadbeef0000000000000000000000000",
    run_url="https://github.com/o/r/actions/runs/1",
)

PLAN_WITH_CHANGES = """\
Terraform used the selected providers to generate the following execution
plan. Resource actions are indicated with the following symbols:
  + create
  ~ update in-place
-/+ destroy and then create replacement

Terraform will perform the following actions:

  # module.site.aws_s3_bucket.this will be created
  + resource "aws_s3_bucket" "this" {
      + bucket = "jaws-site"
    }

  # module.dns[0].aws_route53_record.txt["_github-pages-challenge"] will be updated in-place
  ~ resource "aws_route53_record" "txt" {
      ~ records = [ "old" ] -> [ "new" ]
    }

  # module.cdn.aws_cloudfront_function.rewrite must be replaced
-/+ resource "aws_cloudfront_function" "rewrite" {
    }

  # data.aws_caller_identity.current will be read during apply
 <= data "aws_caller_identity" "current" {
    }

Plan: 2 to add, 1 to change, 1 to destroy.
"""

PLAN_ADD_ONLY = """\
Terraform will perform the following actions:

  # module.site.aws_s3_bucket.this will be created
  + resource "aws_s3_bucket" "this" {
    }

Plan: 1 to add, 0 to change, 0 to destroy.
"""

PLAN_WITH_DESTROY = """\
Terraform will perform the following actions:

  # module.site.aws_s3_bucket.legacy will be destroyed
  - resource "aws_s3_bucket" "legacy" {
    }

Plan: 0 to add, 0 to change, 1 to destroy.
"""

PLAN_NO_CHANGES_TEXT = """\
module.site.aws_s3_bucket.this: Refreshing state... [id=jaws-site]

No changes. Your infrastructure matches the configuration.
"""

PLAN_OUTPUTS_ONLY = """\
Changes to Outputs:
  + bucket = "jaws-site"

You can apply this plan to save these new output values to the Terraform
state, without changing any real infrastructure.
"""


def test_plan_result_names() -> None:
    assert plan_result_name(PLAN_NO_CHANGES) == "no-changes"
    assert plan_result_name(PLAN_CHANGES) == "changes"
    assert plan_result_name(PLAN_ERROR) == "failed"


# -- parse_plan ---------------------------------------------------------------


def test_parse_plan_counts_and_resources() -> None:
    summary = parse_plan(PLAN_WITH_CHANGES)
    assert (summary.add, summary.change, summary.destroy) == (2, 1, 1)
    assert [(r.address, r.action) for r in summary.resources] == [
        ("module.site.aws_s3_bucket.this", "create"),
        ('module.dns[0].aws_route53_record.txt["_github-pages-challenge"]', "update"),
        ("module.cdn.aws_cloudfront_function.rewrite", "replace"),
        ("data.aws_caller_identity.current", "read"),
    ]
    assert summary.outputs_changed is False


def test_parse_plan_destroy() -> None:
    summary = parse_plan(PLAN_WITH_DESTROY)
    assert (summary.add, summary.change, summary.destroy) == (0, 0, 1)
    assert [r.action for r in summary.resources] == ["destroy"]


def test_parse_plan_no_changes() -> None:
    summary = parse_plan(PLAN_NO_CHANGES_TEXT)
    assert (summary.add, summary.change, summary.destroy) == (0, 0, 0)
    assert summary.resources == ()


def test_parse_plan_outputs_only() -> None:
    summary = parse_plan(PLAN_OUTPUTS_ONLY)
    assert (summary.add, summary.change, summary.destroy) == (None, None, None)
    assert summary.outputs_changed is True


def test_parse_plan_garbage() -> None:
    summary = parse_plan("Error: something broke\n")
    assert (summary.add, summary.change, summary.destroy) == (None, None, None)
    assert summary.resources == ()


# -- plan_comment -------------------------------------------------------------


def test_plan_comment_is_branded() -> None:
    comment = plan_comment(
        PLAN_NO_CHANGES, PLAN_NO_CHANGES_TEXT, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert PRODUCT in comment
    assert "Terraform plan" in comment
    assert "a.example" in comment


def test_plan_comment_no_changes_is_a_note() -> None:
    comment = plan_comment(
        PLAN_NO_CHANGES, PLAN_NO_CHANGES_TEXT, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert "> [!NOTE]" in comment
    assert "No changes" in comment
    assert "[!WARNING]" not in comment and "[!CAUTION]" not in comment
    assert "<details><summary>" in comment  # collapsed
    assert "| Resource |" not in comment


def test_plan_comment_add_only_is_a_warning() -> None:
    comment = plan_comment(PLAN_CHANGES, PLAN_ADD_ONLY, 60000, "a.example", PROVENANCE, brand=JAWS)
    assert "> [!WARNING]" in comment
    assert "Changes pending" in comment
    assert "[!CAUTION]" not in comment
    assert "| **1** | **0** | **0** |" in comment


def test_plan_comment_changes_has_counts_and_resources() -> None:
    comment = plan_comment(
        PLAN_CHANGES, PLAN_WITH_CHANGES, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert "changes pending" in comment.lower()
    assert "| **2** | **1** | **1** |" in comment
    assert "`module.site.aws_s3_bucket.this`" in comment
    assert '`module.dns[0].aws_route53_record.txt["_github-pages-challenge"]`' in comment
    assert "create" in comment and "update in-place" in comment and "replace" in comment
    assert "`data.aws_caller_identity.current`" in comment
    assert "```hcl\n" in comment and "Plan: 2 to add, 1 to change, 1 to destroy." in comment


def test_plan_comment_destroy_is_a_caution() -> None:
    comment = plan_comment(
        PLAN_CHANGES, PLAN_WITH_DESTROY, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert "> [!CAUTION]" in comment
    assert "destroy" in comment.lower()
    assert "[!WARNING]" not in comment


def test_plan_comment_replace_counts_as_destructive() -> None:
    comment = plan_comment(
        PLAN_CHANGES, PLAN_WITH_CHANGES, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert "> [!CAUTION]" in comment


def test_plan_comment_outputs_only() -> None:
    comment = plan_comment(
        PLAN_CHANGES, PLAN_OUTPUTS_ONLY, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert "> [!WARNING]" in comment
    assert "outputs" in comment.lower()
    assert "| **" not in comment  # no counts table without a Plan: line


def test_plan_comment_failed_is_a_caution_with_open_details() -> None:
    comment = plan_comment(PLAN_ERROR, "Error: boom\n", 60000, "a.example", PROVENANCE, brand=JAWS)
    assert "> [!CAUTION]" in comment
    assert "Plan failed" in comment
    assert "<details open>" in comment
    assert "Error: boom" in comment


def test_plan_comment_footer_has_provenance() -> None:
    comment = plan_comment(
        PLAN_NO_CHANGES, PLAN_NO_CHANGES_TEXT, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert f"<b>{PRODUCT}</b> v0.9.1" in comment
    assert (
        '<a href="https://github.com/o/r/commit/193fcc3deadbeef0000000000000000000000000">'
        "<code>193fcc3</code></a>"
    ) in comment
    assert '<a href="https://github.com/o/r/actions/runs/1">Workflow run</a>' in comment


def test_plan_comment_footer_without_github_context() -> None:
    comment = plan_comment(
        PLAN_NO_CHANGES,
        PLAN_NO_CHANGES_TEXT,
        60000,
        "a.example",
        Provenance(version="1.0"),
        brand=JAWS,
    )
    assert "v1.0" in comment
    assert "Commit" not in comment
    assert "Workflow run" not in comment


def test_plan_comment_short_sha_without_commit_url_is_plain() -> None:
    comment = plan_comment(
        PLAN_NO_CHANGES,
        PLAN_NO_CHANGES_TEXT,
        60000,
        "a.example",
        Provenance(version="1.0", sha="193fcc3deadbeef0000000000000000000000000"),
        brand=JAWS,
    )
    assert "<code>193fcc3deadbeef0000000000000000000000000</code>" in comment
    assert "<a href" not in comment.split("<sub>")[1]


def test_plan_comment_fits_the_byte_budget() -> None:
    text = "head\n" + "x" * 5000 + "\nPlan: 2 to add, 0 to change, 0 to destroy."
    comment = plan_comment(PLAN_CHANGES, text, 2500, "a.example", PROVENANCE, brand=JAWS)
    assert len(comment.encode("utf-8")) <= 2500
    assert "truncated" in comment
    assert "Plan: 2 to add" in comment
    assert "head" not in comment


def test_plan_comment_caps_the_resource_table() -> None:
    lines = [f"  # aws_thing.r{i} will be created" for i in range(MAX_RESOURCE_ROWS + 5)]
    text = (
        "\n".join(lines) + f"\n\nPlan: {MAX_RESOURCE_ROWS + 5} to add, 0 to change, 0 to destroy.\n"
    )
    comment = plan_comment(PLAN_CHANGES, text, 60000, "a.example", PROVENANCE, brand=JAWS)
    assert f"`aws_thing.r{MAX_RESOURCE_ROWS - 1}`" in comment
    assert f"`aws_thing.r{MAX_RESOURCE_ROWS}`" not in comment
    assert "5 more" in comment


def test_truncate_tail_keeps_small_text() -> None:
    assert truncate_tail("abc", 10) == ("abc", False)


# -- preview comments ---------------------------------------------------------


def test_preview_comment() -> None:
    comment = preview_comment(
        "https://pr-3.preview.a.example/", 3, "a.example", PROVENANCE, brand=JAWS
    )
    assert PRODUCT in comment
    assert "Preview" in comment and "#3" in comment
    assert "> [!TIP]" in comment
    assert "**https://pr-3.preview.a.example/**" in comment
    assert "[`193fcc3`](https://github.com/o/r/commit/" in comment
    assert "removed when the pull request closes" in comment
    assert f"{PRODUCT}</b> v0.9.1" in comment


def test_preview_removed_comment() -> None:
    comment = preview_removed_comment(3, "a.example", PROVENANCE, brand=JAWS)
    assert PRODUCT in comment
    assert "> [!NOTE]" in comment
    assert "removed" in comment.lower()
    assert "#3" in comment
    assert f"{PRODUCT}</b> v0.9.1" in comment


def test_sync_summary() -> None:
    summary = sync_summary("Published prod", "https://x/", SyncResult(2, 3, 1, 99), "I1")
    assert "## Published prod" in summary
    assert "2 uploaded (99 bytes), 3 unchanged, 1 deleted" in summary
    assert "invalidation `I1`" in summary


# -- bot stacks are applied by hand, not by merging ---------------------------------


def test_bot_plan_comment_names_the_manual_apply_when_destructive() -> None:
    comment = plan_comment(
        PLAN_CHANGES,
        PLAN_WITH_DESTROY,
        60000,
        "braveheart",
        PROVENANCE,
        applied_by="Bot apply",
        brand=JAWS,
    )
    assert "Merging this pull request will" not in comment
    assert "The next **Bot apply** would destroy or replace" in comment
    assert "Merging this pull request alone changes nothing" in comment


def test_bot_plan_comment_names_the_manual_apply_for_changes() -> None:
    comment = plan_comment(
        PLAN_CHANGES,
        PLAN_ADD_ONLY,
        60000,
        "braveheart",
        PROVENANCE,
        applied_by="Bot apply",
        brand=JAWS,
    )
    assert "Merging this pull request will" not in comment
    assert "The next **Bot apply** would change" in comment


def test_bot_plan_comment_no_changes() -> None:
    comment = plan_comment(
        PLAN_NO_CHANGES,
        PLAN_NO_CHANGES_TEXT,
        60000,
        "braveheart",
        PROVENANCE,
        applied_by="Bot apply",
        brand=JAWS,
    )
    assert "Merging will not touch AWS" not in comment
    assert "A **Bot apply** would not touch AWS" in comment


def test_site_plan_comment_wording_is_unchanged() -> None:
    comment = plan_comment(
        PLAN_CHANGES, PLAN_WITH_DESTROY, 60000, "a.example", PROVENANCE, brand=JAWS
    )
    assert "Merging this pull request will destroy or replace" in comment


# -- the platform's brand -----------------------------------------------------


def _comments(brand: BrandSection) -> dict[str, str]:
    """Every kind of comment the tool posts, for `brand`."""
    account = StackSection("Account stack", PLAN_CHANGES, PLAN_WITH_CHANGES)
    return {
        "plan": plan_comment(
            PLAN_CHANGES, PLAN_WITH_CHANGES, 60000, "a.example", PROVENANCE, brand=brand
        ),
        "stacks": stacks_plan_comment([account], None, 60000, "dbx", PROVENANCE, brand=brand),
        "preview": preview_comment(
            "https://pr-3.preview.a.example/", 3, "a.example", PROVENANCE, brand=brand
        ),
        "removed": preview_removed_comment(3, "a.example", PROVENANCE, brand=brand),
    }


def _footer(comment: str) -> str:
    return next(line for line in comment.splitlines() if line.startswith('<p align="center"><sub>'))


def _header(brand: BrandSection) -> str:
    return _comments(brand)["removed"].splitlines()[0]


@pytest.mark.parametrize("kind", KINDS)
def test_jaws_s_brand_keeps_today_s_header_and_footer(kind: str) -> None:
    comment = _comments(JAWS)[kind]
    assert comment.splitlines()[0] == '<h2 align="center">🦈 Jaws</h2>'
    assert _footer(comment).startswith('<p align="center"><sub><b>Jaws</b> v0.9.1 &nbsp;·&nbsp; ')


def test_the_plan_comment_s_footer_is_today_s_to_the_byte() -> None:
    assert _footer(_comments(JAWS)["plan"]) == (
        '<p align="center"><sub><b>Jaws</b> v0.9.1 &nbsp;·&nbsp; Commit '
        '<a href="https://github.com/o/r/commit/193fcc3deadbeef0000000000000000000000000">'
        "<code>193fcc3</code></a> &nbsp;·&nbsp; "
        '<a href="https://github.com/o/r/actions/runs/1">Workflow run</a> &nbsp;·&nbsp; '
        "Updated on every push</sub></p>"
    )


def test_the_footer_names_the_platform_s_commit() -> None:
    provenance = dataclasses.replace(PROVENANCE, platform_sha=HUB_COMMIT, platform_url=HUB_URL)
    comment = preview_removed_comment(3, "a.example", provenance, brand=ACME)
    parts = _footer(comment).removeprefix('<p align="center"><sub>').split(" &nbsp;·&nbsp; ")
    assert parts[1] == f'Platform <a href="{HUB_URL}"><code>0123456</code></a>'


def test_the_platform_s_commit_without_a_url_is_plain_code() -> None:
    provenance = dataclasses.replace(PROVENANCE, platform_sha=HUB_COMMIT)
    comment = preview_removed_comment(3, "a.example", provenance, brand=ACME)
    assert " &nbsp;·&nbsp; Platform <code>0123456</code> &nbsp;·&nbsp; " in _footer(comment)


@pytest.mark.parametrize("kind", KINDS)
def test_a_platform_s_brand_heads_every_comment(kind: str) -> None:
    comment = _comments(ACME)[kind]
    assert comment.splitlines()[0] == '<h2 align="center">🔧 Acme Platform</h2>'
    assert "🦈" not in comment
    assert _footer(comment).startswith('<p align="center"><sub>Built with <b>Jaws</b> v0.9.1')


def test_an_image_mark_is_an_img_tag() -> None:
    assert _header(BrandSection(name="Acme Platform", mark=IMAGE)) == (
        f'<h2 align="center"><img src="{IMAGE}" alt="" height="28"> Acme Platform</h2>'
    )


def test_a_brand_without_a_mark_shows_its_name_alone() -> None:
    assert _header(BrandSection(name="Acme Platform")) == '<h2 align="center">Acme Platform</h2>'


def test_the_brand_s_text_is_escaped() -> None:
    assert _header(BrandSection(name="Smith & Jones", mark=f"{IMAGE}?v=1&s=2")) == (
        f'<h2 align="center"><img src="{IMAGE}?v=1&amp;s=2" alt="" height="28"> '
        "Smith &amp; Jones</h2>"
    )


# -- mirror plans ---------------------------------------------------------------

MIRROR_BUCKET = "jaws-handbook-mirror"
MAX_BYTES = 60000


def _mirror_file(key: str, size: int = 1024) -> MirrorFile:
    return MirrorFile(key=key, path=Path(key), size=size, md5="0" * 32, content_type="text/plain")


def _mirror_comment(
    plan: MirrorPlan | None,
    retention: str = "nothing expires",
    max_bytes: int = MAX_BYTES,
    error: str | None = None,
) -> str:
    return mirror_plan_comment(
        plan, MIRROR_BUCKET, "handbook", retention, max_bytes, PROVENANCE, brand=JAWS, error=error
    )


def test_a_mirror_plan_with_no_changes_is_a_note() -> None:
    comment = _mirror_comment(MirrorPlan(unchanged=[_mirror_file("documents/a.pdf")]))
    assert "<b>Mirror plan</b>" in comment and "<code>handbook</code>" in comment
    assert "> [!NOTE]" in comment
    assert "merging will not change `s3://jaws-handbook-mirror/`" in comment
    assert "| | File |" not in comment
    assert "**Bucket:** versioned · nothing expires" in comment
    assert f"<b>{PRODUCT}</b> v0.9.1" in comment


def test_adds_and_changes_are_a_warning_with_the_counts() -> None:
    plan = MirrorPlan(
        add=[_mirror_file("documents/new.pdf", 86016), _mirror_file("documents/big.pdf", 1258291)],
        change=[_mirror_file("documents/edited.ics", 512)],
    )
    comment = _mirror_comment(plan)
    assert "> [!WARNING]" in comment
    assert "Merging adds 2 files and changes 1 file in `s3://jaws-handbook-mirror/`" in comment
    assert "<code>documents/new.pdf</code> | 84 KB |" in comment
    assert "<code>documents/big.pdf</code> | 1.2 MB |" in comment
    assert "<code>documents/edited.ics</code> | 512 B |" in comment
    assert "[!CAUTION]" not in comment


def test_any_removal_is_a_caution_and_is_listed_first() -> None:
    plan = MirrorPlan(add=[_mirror_file("documents/a-new.pdf")], remove=["documents/z-old.pdf"])
    comment = _mirror_comment(plan)
    assert "> [!CAUTION]" in comment
    assert "**1 file leaves the bucket's current view.**" in comment
    assert "<code>documents/z-old.pdf</code> | kept as a prior version |" in comment
    assert comment.index("documents/z-old.pdf") < comment.index("documents/a-new.pdf")
    plural = _mirror_comment(MirrorPlan(remove=["documents/a.pdf", "documents/b.pdf"]))
    assert "**2 files leave the bucket's current view.**" in plural


def test_a_failed_mirror_plan_carries_the_error() -> None:
    comment = _mirror_comment(None, error="documents/ is not a directory in the repository")
    assert "> [!CAUTION]" in comment and "**The mirror plan failed.**" in comment
    assert "documents/ is not a directory in the repository" in comment
    assert "| | File |" not in comment


def test_a_mirror_plan_lists_at_most_forty_files_and_counts_the_rest() -> None:
    plan = MirrorPlan(add=[_mirror_file(f"documents/{n:03d}.pdf") for n in range(45)])
    comment = _mirror_comment(plan)
    assert comment.count("<code>documents/") == MAX_RESOURCE_ROWS
    assert "_and 5 more_" in comment
    assert "Merging adds 45 files" in comment


def test_a_file_name_cannot_break_the_table() -> None:
    hostile = "documents/a|b`c\nd<script>.pdf"
    comment = _mirror_comment(MirrorPlan(add=[_mirror_file(hostile)]))
    row = next(line for line in comment.splitlines() if "documents/a" in line)
    assert row.count("|") == 4, "one row of three cells, whatever the name holds"
    assert "&#124;" in row and "&#96;" in row and "&lt;script&gt;" in row
    assert "<script>" not in comment


@pytest.mark.parametrize(
    "name",
    [
        "documents/__init__.py",
        "documents/*starred*.pdf",
        "documents/[x](https://example.com).pdf",
        "documents/![image](https://example.com/i.png)",
        "documents/~~struck~~.pdf",
        "documents/trailing\\",
    ],
)
def test_a_file_name_is_shown_as_it_is_never_as_markdown(name: str) -> None:
    comment = _mirror_comment(MirrorPlan(add=[_mirror_file(name)]))
    row = next(line for line in comment.splitlines() if "<code>documents/" in line)
    cell = row.split("<code>", 1)[1].split("</code>", 1)[0]
    for mark in "*_[]()!~\\":
        assert mark not in cell, f"{mark!r} is escaped, so no Markdown is live in a name"
    assert row.endswith("| 1 KB |"), "the code span is closed, whatever the name ends with"


def test_a_failed_plan_s_error_cannot_break_out_of_its_block() -> None:
    error = "documents/a\n```\n# a heading\n<img src=x> is a symbolic link"
    comment = _mirror_comment(None, error=error)
    assert "```" not in comment
    assert "<img" not in comment and "&lt;img src=x&gt;" in comment
    assert "<pre>" in comment and "</pre>" in comment


def test_a_failed_plan_without_a_bucket_says_nothing_about_one() -> None:
    comment = mirror_plan_comment(
        None, "", "handbook", None, MAX_BYTES, PROVENANCE, brand=JAWS, error="not onboarded"
    )
    assert "**The mirror plan failed.**" in comment and "not onboarded" in comment
    assert "**Bucket:**" not in comment


def test_a_mirror_plan_of_thousands_of_long_names_stays_within_the_limit() -> None:
    plan = MirrorPlan(
        add=[_mirror_file("documents/" + "x" * 900 + f"{n}.pdf") for n in range(5000)]
    )
    comment = _mirror_comment(plan, max_bytes=20000)
    assert len(comment.encode("utf-8")) <= 20000
    assert "Merging adds 5000 files" in comment
    assert "more_" in comment
    assert f"<b>{PRODUCT}</b>" in comment, "the footer survives the truncation"


def test_the_bucket_line_says_what_the_hub_approved() -> None:
    comment = _mirror_comment(MirrorPlan(), retention="old versions expire after 365 days")
    assert "**Bucket:** versioned · old versions expire after 365 days" in comment


def test_the_sync_summary_counts_and_lists_what_it_did() -> None:
    plan = MirrorPlan(
        add=[_mirror_file("documents/new.pdf", 10)],
        change=[_mirror_file("documents/edited.pdf", 20)],
        unchanged=[_mirror_file("documents/same.pdf")],
        remove=["documents/old.pdf"],
    )
    result = MirrorResult(added=1, changed=1, removed=1, unchanged=1, bytes_uploaded=30)
    summary = mirror_sync_summary(MIRROR_BUCKET, plan, result, HUB_COMMIT)
    assert summary.startswith("## Mirror synced\n")
    assert "`s3://jaws-handbook-mirror/`" in summary
    assert "commit `0123456`" in summary
    assert "1 added, 1 changed, 1 removed, 1 unchanged (30 B uploaded)" in summary
    for key in ("documents/new.pdf", "documents/edited.pdf", "documents/old.pdf"):
        assert key in summary
    assert "documents/same.pdf" not in summary


def test_a_sync_that_changed_nothing_says_so() -> None:
    result = MirrorResult(added=0, changed=0, removed=0, unchanged=3, bytes_uploaded=0)
    summary = mirror_sync_summary(MIRROR_BUCKET, MirrorPlan(), result, None)
    assert "already matched" in summary
    assert "| | File |" not in summary


# -- email plans --------------------------------------------------------------------


def _email_section() -> Any:
    section = fixture_settings(environ={}).email
    assert section is not None
    return section


def _email_plan(**over: Any) -> Any:
    values: dict[str, Any] = {
        "domain": "example.com",
        "state": verified_domain(),
        "changes": (),
        "refusals": (),
        "unmanaged": (),
        "licenses": Licenses(3, 5),
        "missing_dkim": (),
        "observed": {},
    }
    values.update(over)
    return EmailPlan(**values)


def _email_comment(plan: Any, error: str | None = None) -> str:
    return email_plan_comment(plan, PROVENANCE, ACME, error, section=_email_section())


def test_email_plan_with_no_changes_is_a_note() -> None:
    comment = _email_comment(_email_plan())
    assert (
        "> [!NOTE]\n> **No changes.** The release will change nothing at the provider." in comment
    )
    assert "<b>Email plan</b>" in comment
    assert "<code>example.com</code>" in comment
    assert "🔧 Acme Platform" in comment
    assert "| Ownership | ✅ verified |" in comment
    assert "| DKIM <code>mail1</code> | ✅ verified, default |" in comment
    assert "| DMARC | <code>p=none</code>, published from the section |" in comment
    assert "**Licenses:** 3 in use, 2 free (5 bought)" in comment
    assert "**Not managed:** 0 mailboxes" in comment
    assert "Built with <b>Jaws</b> v0.9.1" in comment
    assert "| Address |" not in comment


def test_email_plan_that_creates_renames_adds_and_enables_is_a_warning() -> None:
    changes = (
        Change("verify-dkim", "example.com", "mail1"),
        Change("create", "bot@example.com", "Example Bot"),
        Change("create", "agent@example.com", "Example Agent"),
        Change("display-name", "owner@example.com", "Example | Owner"),
        Change("move-alias", "agent@example.com", "support@example.com from owner@example.com"),
        Change("add-alias", "owner@example.com", "admin@example.com"),
        Change("enable", "bot@example.com"),
    )
    comment = _email_comment(_email_plan(changes=changes))
    assert "> [!WARNING]" in comment
    assert (
        "The release creates 2 mailboxes, renames 1 mailbox, adds 1 alias, moves 1 alias, "
        "enables 1 mailbox, takes 1 domain step." in comment
    )
    assert "| ➕ | <code>bot@example.com</code> | create the mailbox, as Example Bot |" in comment  # noqa: RUF001
    assert "set the display name to Example &#124; Owner" in comment
    assert "move alias support@example.com from owner@example.com to it" in comment
    assert "| 🌐 | <code>example.com</code> | verify DKIM selector mail1 |" in comment
    assert comment.count("\n| ") == 2 + len(changes) + 8  # the change table, then the state


def test_email_plan_that_removes_an_alias_or_disables_is_a_caution_naming_each() -> None:
    changes = (
        Change("add-alias", "owner@example.com", "admin@example.com"),
        Change("disable", "bot@example.com"),
        Change("remove-alias", "owner@example.com", "old@example.com"),
    )
    comment = _email_comment(_email_plan(changes=changes))
    assert "> [!CAUTION]" in comment
    assert "> [!WARNING]" not in comment
    assert "**2 addresses will refuse mail.**" in comment
    assert "<code>bot@example.com</code>, <code>old@example.com</code>" in comment
    assert "mail for them will be refused. It also adds 1 alias." in comment
    assert "remove alias old@example.com: mail for it will be refused" in comment


def test_email_plan_with_a_refusal_is_a_caution_with_the_reason() -> None:
    plan = _email_plan(
        changes=(Change("create", "bot@example.com", "Example Bot"),),
        refusals=("1 new mailboxes need 1 free licenses and the organization has 0",),
    )
    comment = _email_comment(plan)
    assert "> [!CAUTION]\n> **This email plan can't be applied.** The check fails" in comment
    assert "> - 1 new mailboxes need 1 free licenses and the organization has 0" in comment
    assert "<code>bot@example.com</code>" in comment, "the changes are still shown"


def test_email_plan_that_failed_is_a_caution_with_the_error() -> None:
    comment = email_plan_comment(
        None, PROVENANCE, JAWS, "Zoho answered 401 to read the domain `example.com`"
    )
    assert "> [!CAUTION]\n> **The email plan failed.**" in comment
    assert "<pre>Zoho answered 401 to read the domain &#96;example.com&#96;</pre>" in comment
    assert "<code>email</code>" in comment


def test_email_plan_prints_the_lines_to_paste_for_a_missing_selector() -> None:
    key = "v=DKIM1; k=rsa; p=MIIBIjANBgkq"
    comment = _email_comment(
        _email_plan(missing_dkim=(DkimSelector("900000002", "mail2", key, False, False),))
    )
    assert f'```yaml\n  zoho:\n    dkim:\n      "mail2": "{key}"\n```' in comment
    assert "`zoho.dkim` in `config/email.yaml`" in comment


def test_email_plan_names_no_address_outside_the_section() -> None:
    stranger = mailbox("stranger", "Someone Else", "admin", "hidden")
    plan = _email_plan(
        unmanaged=("stranger@example.com",),
        observed={"stranger@example.com": stranger},
        refusals=(
            "admin@example.com is already an alias of stranger@example.com, "
            "which jaws doesn't manage",
        ),
    )
    comment = _email_comment(plan)
    assert "stranger" not in comment.lower()
    assert "hidden@" not in comment
    assert "Someone Else" not in comment
    assert "admin@example.com is already an alias of another mailbox" in comment
    assert "**Not managed:** 1 mailbox on the domain isn't in the section" in comment


def test_email_plan_comment_fits_its_size() -> None:
    changes = tuple(
        Change("add-alias", "owner@example.com", f"a{i}@example.com") for i in range(60)
    )
    comment = email_plan_comment(
        _email_plan(changes=changes), PROVENANCE, JAWS, section=_email_section(), max_bytes=3000
    )
    assert len(comment.encode()) <= 3000
    assert "more_ | |" in comment


def test_email_apply_summary() -> None:
    done = [Change("create", "bot@example.com", "Example Bot")]
    text = email_apply_summary("example.com", done)
    assert text.startswith("## Email apply: applied\n")
    assert "- `example.com`: 1 change" in text
    assert "<code>bot@example.com</code>" in text
    assert email_apply_summary("example.com", []).startswith("## Email apply: no-changes")
    refused = email_apply_summary("example.com", [], ("a reason",))
    assert refused.startswith("## Email apply: refused") and "- a reason" in refused


def test_email_plan_says_when_the_provider_reported_no_license_counts() -> None:
    comment = _email_comment(_email_plan(licenses=None))
    assert "the provider didn't report license counts" in comment
    assert "sell seats" not in comment


def test_email_plan_scrubs_whole_addresses_only() -> None:
    plan = _email_plan(
        unmanaged=("o@example.com",),
        observed={"o@example.com": mailbox("o", "Short")},
        refusals=(
            "bot@example.com is already an alias of o@example.com, which jaws doesn't manage",
        ),
    )
    comment = _email_comment(plan)
    assert "bot@example.com is already an alias of another mailbox" in comment
    assert "o@example.com" not in comment.replace("bot@example.com", "")


def test_email_plan_quotes_a_numeric_selector_in_the_paste() -> None:
    key = "v=DKIM1; k=rsa; p=MIIBIjANBgkq"
    comment = _email_comment(
        _email_plan(missing_dkim=(DkimSelector("900000002", "20240101", key, False, False),))
    )
    assert f'      "20240101": "{key}"' in comment
