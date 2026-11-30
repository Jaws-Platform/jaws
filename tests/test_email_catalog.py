"""The foundation's email records and the CLI's catalog hold the same provider values.

The foundation derives every mail record in HCL, from the configuration and its own
datacenter table (`local.email_datacenters` in foundation/email.tf), so it plans from the
configuration alone. `jaws.email.catalog` holds the same constants for the CLI. This test
keeps the two equal, and keeps the values in that one table of the foundation.
"""

from __future__ import annotations

import re

import pytest

from jaws.email.catalog import ZOHO_DATACENTERS
from tests.conftest import REPO_ROOT

FOUNDATION = REPO_ROOT / "foundation"
EMAIL_TF = FOUNDATION / "email.tf"


def _datacenter_table() -> str:
    text = EMAIL_TF.read_text()
    match = re.search(r"^  email_datacenters = \{\n(.*?)^  \}\n", text, re.MULTILINE | re.DOTALL)
    assert match, "foundation/email.tf has no local.email_datacenters table"
    return match.group(1)


def _datacenter(name: str) -> str:
    table = _datacenter_table()
    match = re.search(rf"^    {name} = \{{\n(.*?)^    \}}\n", table, re.MULTILINE | re.DOTALL)
    assert match, f"local.email_datacenters has no {name} entry"
    return match.group(1)


def test_the_foundation_has_every_catalog_datacenter_and_no_other() -> None:
    names = re.findall(r"^    ([a-z0-9]+) = \{", _datacenter_table(), re.MULTILINE)
    assert sorted(names) == sorted(ZOHO_DATACENTERS)


@pytest.mark.parametrize("name", sorted(ZOHO_DATACENTERS))
def test_the_foundation_s_mx_records_are_the_catalog_s(name: str) -> None:
    entry = _datacenter(name)
    found = [
        (int(priority), host)
        for priority, host in re.findall(r'\{ priority = (\d+), host = "([^"]+)" \}', entry)
    ]
    assert found == list(ZOHO_DATACENTERS[name].mx)


@pytest.mark.parametrize("name", sorted(ZOHO_DATACENTERS))
def test_the_foundation_s_spf_include_is_the_catalog_s(name: str) -> None:
    assert re.findall(r'spf_include = "([^"]+)"', _datacenter(name)) == [
        ZOHO_DATACENTERS[name].spf_include
    ]


def test_the_provider_values_live_only_in_the_datacenter_table() -> None:
    values = {host for datacenter in ZOHO_DATACENTERS.values() for _, host in datacenter.mx} | {
        datacenter.spf_include for datacenter in ZOHO_DATACENTERS.values()
    }
    table = _datacenter_table()
    for path in sorted(FOUNDATION.glob("*.tf")):
        text = path.read_text()
        if path == EMAIL_TF:
            text = text.replace(table, "")
        for value in values:
            assert f'"{value}"' not in text, (
                f"{path.relative_to(REPO_ROOT)} spells {value}: "
                "only foundation/email.tf's local.email_datacenters holds it"
            )
