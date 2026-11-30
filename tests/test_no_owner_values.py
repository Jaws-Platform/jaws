"""No product file holds a value of a platform's owner.

That is an account ID, an email address or a brand name.
"""

from __future__ import annotations

import re
import subprocess

import pytest

from tests.conftest import REPO_ROOT

#: Spec 6.8's exception, the release history, and files that no person writes.
EXEMPT = ("release-infra/", "CHANGELOG.md", "uv.lock", "package-lock.json")
#: Where the owner's brand may stay: the split's own records, the maintainer's login
#: (`.github/CODEOWNERS`), the copyright holder (`LICENSE`, JWall Engineering LLC, the
#: owner's decision of 2026-11-30) and this file.
BRAND_ALLOWED = (
    "docs/superpowers/",
    ".github/CODEOWNERS",
    "LICENSE",
    "tests/test_no_owner_values.py",
)
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
ACCOUNT_ID = re.compile(r"(?<![0-9A-Za-z])[0-9]{12}(?![0-9A-Za-z])")
#: The examples the tests and docs use, `<account-id>`, the SDK for pandas layer's account
#: (AWS's own, in the 2026-11-21 billing-normalizer record's layer ARN, lines 39 and 508),
#: and Databricks's own AWS account (its Unity Catalog role).
NEUTRAL_ACCOUNTS = frozenset(
    {
        "000000000000",
        "111111111111",
        "222222222222",
        "333333333333",
        "123456789012",
        "111122223333",
        "336392948345",
        "414351767826",
    }
)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
#: Example domains, and GitHub's noreply domain, which a bot commits as (platform-upgrade.yml).
#: An owner's own noreply address still names their login, which the brand rule finds.
PLACEHOLDER_EMAIL = re.compile(
    r"(?i).+@(example\.(com|org|net)|[\w.-]+\.test|users\.noreply\.github\.com)"
)
CO_AUTHOR = "noreply@anthropic.com"
BRAND = re.compile("jwall", re.IGNORECASE)


def owner_value_problems(path: str, text: str) -> list[str]:
    """One `"<rule>: <count>"` entry per rule that finds anything in `text`, never the value."""
    without_uuids = UUID.sub("", text)
    counts = {
        "account IDs": sum(
            match not in NEUTRAL_ACCOUNTS for match in ACCOUNT_ID.findall(without_uuids)
        ),
        "email addresses": sum(
            match != CO_AUTHOR and not PLACEHOLDER_EMAIL.fullmatch(match)
            for match in EMAIL.findall(text)
        ),
        "brand names": 0 if path.startswith(BRAND_ALLOWED) else len(BRAND.findall(text)),
    }
    return [f"{rule}: {count}" for rule, count in counts.items() if count]


def _readable(path: str) -> bool:
    try:
        (REPO_ROOT / path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _tracked() -> list[str]:
    """The tracked files a person writes: not `EXEMPT` and not a lock file."""
    listed = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [
        path
        for path in listed
        if not path.startswith(EXEMPT)
        and not path.endswith(".terraform.lock.hcl")
        and (REPO_ROOT / path).is_file()
    ]


def _files() -> list[str]:
    """The tracked files the guard reads: those that are UTF-8."""
    return [path for path in _tracked() if _readable(path)]


def _skipped() -> list[str]:
    """The tracked files the guard can't read, because they aren't UTF-8."""
    return [path for path in _tracked() if not _readable(path)]


def test_each_rule_finds_its_kind_and_spares_the_examples() -> None:
    nines = "9" * 12
    assert owner_value_problems("README.md", f"s3://jaws-billing-{nines}") == ["account IDs: 1"]
    assert owner_value_problems("README.md", "arn:aws:iam::222222222222:role/x") == []
    assert owner_value_problems("README.md", "00000000-0000-4000-8000-000000000001") == []
    assert owner_value_problems("README.md", "a" + "@" + "corp.io") == ["email addresses: 1"]
    assert owner_value_problems("README.md", "owner@example.com, admin@corp.test") == []
    assert owner_value_problems("README.md", "site-plan.yml@v0.6.1") == []
    assert owner_value_problems("docs/x.md", "J" + "Wall Engineering") == ["brand names: 1"]
    assert owner_value_problems("docs/superpowers/plans/x.md", "J" + "Wall Engineering") == []
    assert (
        owner_value_problems(
            ".github/workflows/x.yml", 'email="$id+$login' + "@" + 'users.noreply.github.com"'
        )
        == []
    )


@pytest.mark.parametrize("path", _files())
def test_no_product_file_holds_an_owner_value(path: str) -> None:
    if problems := owner_value_problems(path, (REPO_ROOT / path).read_text(encoding="utf-8")):
        pytest.fail(f"{path} holds {', '.join(problems)}", pytrace=False)


def test_the_guard_skips_no_file_today() -> None:
    """A file that isn't UTF-8 goes unread, so one that becomes so by accident shows here."""
    if skipped := _skipped():
        pytest.fail(f"{len(skipped)} files aren't UTF-8: {', '.join(skipped)}", pytrace=False)
