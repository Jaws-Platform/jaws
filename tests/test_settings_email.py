from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from jaws.email.catalog import CAPABILITIES, ZOHO_DATACENTERS
from jaws.errors import ConfigError
from jaws.settings import RESERVED_PROJECT_KEYS, Settings, load_settings
from tests.conftest import fixture_config

DKIM = "v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8A"


def _email(**over: Any) -> dict[str, Any]:
    section: dict[str, Any] = {
        "provider": "zoho",
        "domain": "example.com",
        "mailboxes": {
            "owner": {"display_name": "Example Owner"},
            "agent": {"display_name": "Example Agent"},
            "bot": {"display_name": "Example Bot"},
        },
        "aliases": {"admin": "owner", "support": "owner"},
        "dmarc": {"policy": "none"},
        "zoho": {
            "datacenter": "us",
            "organization_id": "10000001",
            "verification": "zoho-verification=zb00000000.zmverify.zoho.com",
            "dkim": {"mail1": DKIM},
        },
    }
    section.update(over)
    return section


def _load(tmp_path: Path, email: dict[str, Any] | None, **raw_over: Any) -> Settings:
    raw = fixture_config()
    raw.pop("email", None)  # the fixture's own section; None leaves the section out
    if email is not None:
        raw["email"] = copy.deepcopy(email)
    raw.update(raw_over)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    return load_settings(path, environ={})


def _zoho(tmp_path: Path, **over: Any) -> Settings:
    section = _email()
    section["zoho"] = {**section["zoho"], **over}
    return _load(tmp_path, section)


def test_the_example_section_is_accepted(tmp_path: Path) -> None:
    email = _load(tmp_path, _email()).email
    assert email is not None
    assert email.address("owner") == "owner@example.com"
    assert email.aliases == {"admin": "owner", "support": "owner"}
    assert email.zoho is not None and email.zoho.datacenter == "us"
    assert email.dmarc.policy == "none" and email.spf.include == ()


def test_no_email_section_leaves_it_off(tmp_path: Path) -> None:
    assert _load(tmp_path, None).email is None


def test_a_section_may_declare_no_mailboxes(tmp_path: Path) -> None:
    section = _email(mailboxes={}, aliases={})
    email = _load(tmp_path, section).email
    assert email is not None and email.mailboxes == {}


def test_the_catalog_holds_zoho() -> None:
    assert CAPABILITIES["zoho"].max_aliases == 29
    assert ZOHO_DATACENTERS["us"].mx[0] == (10, "mx.zoho.com")


def test_the_reserved_project_key() -> None:
    assert RESERVED_PROJECT_KEYS == ("email",)


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ({"zoho": None}, "email.zoho"),
        ({"domain": "other.example.com"}, "dns.zone"),
        ({"mailboxes": {"Owner": {"display_name": "x"}}, "aliases": {}}, "Owner"),
        ({"mailboxes": {"a b": {"display_name": "x"}}, "aliases": {}}, "a b"),
        (
            {"mailboxes": {"yes": {"display_name": "x"}}, "aliases": {}},
            "boolean",
        ),
        (
            {"mailboxes": {"owner": {"display_name": "x"}}, "aliases": {"owner": "owner"}},
            "both a mailbox and an alias",
        ),
        ({"aliases": {"admin": "support", "support": "owner"}}, "another alias"),
        ({"aliases": {"admin": "nobody"}}, "not a declared mailbox"),
        ({"aliases": {"abuse": "owner"}}, "abuse"),
        (
            {"mailboxes": {"postmaster": {"display_name": "x"}}, "aliases": {}},
            "postmaster",
        ),
        ({"aliases": {f"a{i}": "owner" for i in range(30)}}, "at most 29 aliases"),
        ({"dmarc": {"policy": "none", "reports": "nobody"}}, "dmarc.reports"),
        ({"dmarc": {"policy": "bogus"}}, "email.dmarc.policy"),
        ({"spf": {"include": ["Bad_Host"]}}, "spf.include"),
        ({"spf": {"include": ["mail.example.com", "nope"]}}, "spf.include"),
    ],
)
def test_a_refused_section(tmp_path: Path, section: dict[str, Any], message: str) -> None:
    email = _email()
    for key, value in section.items():
        if value is None:
            email.pop(key)
        else:
            email[key] = value
    with pytest.raises(ConfigError, match=message):
        _load(tmp_path, email)


@pytest.mark.parametrize("name", ["y", "n", "yes", "no", "on", "off", "true", "false"])
def test_a_name_yaml_reads_as_a_boolean_is_refused(tmp_path: Path, name: str) -> None:
    email = _email(aliases={name: "owner"})
    with pytest.raises(ConfigError, match="boolean"):
        _load(tmp_path, email)


def test_a_stricter_dmarc_policy_needs_a_dkim_selector(tmp_path: Path) -> None:
    email = _email(dmarc={"policy": "quarantine"})
    email["zoho"]["dkim"] = {}
    with pytest.raises(ConfigError, match="dkim"):
        _load(tmp_path, email)
    email["zoho"]["dkim"] = {"mail1": DKIM}
    assert _load(tmp_path, email).email is not None


def test_dmarc_reports_may_be_an_alias(tmp_path: Path) -> None:
    email = _email(dmarc={"policy": "none", "reports": "admin"})
    loaded = _load(tmp_path, email).email
    assert loaded is not None and loaded.dmarc.reports == "admin"


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"organization_id": "abc"}, "organization_id"),
        ({"organization_id": "1" * 20}, "organization_id"),
        ({"verification": "zoho-verification=ZB1.zmverify.zoho.com"}, "verification"),
        ({"verification": "zoho-verification=zb1.zmverify.zoho.eu"}, "verification"),
        ({"datacenter": "eu"}, "datacenter"),
        ({"dkim": {"Mail_1": DKIM}}, "DNS label"),
        ({"dkim": {"-a": DKIM}}, "DNS label"),
        ({"dkim": {"a" * 64: DKIM}}, "DNS label"),
        ({"dkim": {"mail1": "k=rsa; p=abc"}}, "v=DKIM1;"),
        ({"dkim": {"mail1": 'v=DKIM1; p="abc"'}}, "double quote"),
        ({"dkim": {"mail1": "v=DKIM1; p=" + "A" * 2048}}, "2048"),
    ],
)
def test_a_refused_zoho_block(tmp_path: Path, over: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        _zoho(tmp_path, **over)


def test_the_zoho_block_may_be_the_documented_minimum(tmp_path: Path) -> None:
    assert _zoho(tmp_path, dkim={}).email is not None


@pytest.mark.parametrize(
    ("records", "message"),
    [
        ({"@": ["v=spf1 include:other.example.com ~all"]}, "spf"),
        ({"_dmarc": ["v=DMARC1; p=none"]}, "_dmarc"),
        ({"mail1._domainkey": ["v=DKIM1; p=x"]}, "mail1._domainkey"),
    ],
)
def test_the_zone_s_own_txt_records_cannot_take_what_email_owns(
    tmp_path: Path, records: dict[str, list[str]], message: str
) -> None:
    raw = fixture_config()
    raw["dns"]["txt_records"] = {**raw["dns"].get("txt_records", {}), **records}
    with pytest.raises(ConfigError, match=message):
        _load(tmp_path, _email(), dns=raw["dns"])


def test_the_apex_cannot_repeat_the_zoho_verification_value(tmp_path: Path) -> None:
    raw = fixture_config()
    verification = _email()["zoho"]["verification"]
    raw["dns"]["txt_records"] = {"@": [verification]}
    with pytest.raises(ConfigError, match=r"remove it from dns\.txt_records"):
        _load(tmp_path, _email(), dns=raw["dns"])


def test_other_apex_txt_records_stay_allowed(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["dns"]["txt_records"] = {"@": ["google-site-verification=abc"]}
    assert _load(tmp_path, _email(), dns=raw["dns"]).email is not None


def test_txt_records_are_free_without_an_email_section(tmp_path: Path) -> None:
    raw = fixture_config()
    raw["dns"]["txt_records"] = {"_dmarc": ["v=DMARC1; p=none"]}
    assert _load(tmp_path, None, dns=raw["dns"]).email is None


@pytest.mark.parametrize("with_section", [True, False])
def test_a_project_keyed_email_is_refused(tmp_path: Path, with_section: bool) -> None:
    raw = fixture_config()
    group = next(iter(raw["projects"].values()))
    group["projects"]["email"] = copy.deepcopy(next(iter(group["projects"].values())))
    with pytest.raises(ConfigError, match="reserved"):
        _load(tmp_path, _email() if with_section else None, projects=raw["projects"])
