from __future__ import annotations

import dataclasses
import logging
from typing import Any

import pytest

from jaws.email.catalog import ZOHO_CAPABILITIES
from jaws.email.provider import DkimSelector, Licenses, Provider
from jaws.email.reconcile import Change, EmailPlan, apply, plan
from jaws.errors import RunError
from jaws.settings import EmailSection
from tests.email_fakes import (
    DKIM_KEY,
    DOMAIN,
    VERIFICATION,
    FakeProvider,
    fresh_domain,
    mailbox,
    verified_domain,
)

LOGGER = logging.getLogger("test-email-reconcile")


def _section(**over: Any) -> EmailSection:
    raw: dict[str, Any] = {
        "provider": "zoho",
        "domain": DOMAIN,
        "mailboxes": {
            "owner": {"display_name": "Example Owner"},
            "agent": {"display_name": "Example Agent"},
        },
        "aliases": {"admin": "owner", "support": "owner"},
        "zoho": {
            "datacenter": "us",
            "organization_id": "10000001",
            "verification": VERIFICATION,
            "dkim": {"mail1": DKIM_KEY},
        },
    }
    raw.update(over)
    return EmailSection.model_validate(raw)


def _matching() -> FakeProvider:
    return FakeProvider(
        verified_domain(),
        [
            mailbox("owner", "Example Owner", "admin", "support", administrator=True),
            mailbox("agent", "Example Agent"),
        ],
        Licenses(used=2, total=2),
    )


def _plan(section: EmailSection, provider: FakeProvider) -> EmailPlan:
    before = len(provider.writes)
    result = plan(section, provider)
    assert len(provider.writes) == before, "a plan wrote at the provider"
    return result


def _apply(
    section: EmailSection, provider: FakeProvider, sleeps: list[float] | None = None
) -> list[Change]:
    planned = _plan(section, provider)
    recorded = sleeps if sleeps is not None else []
    return apply(planned, section, provider, LOGGER, sleep=recorded.append)


def test_the_fake_is_a_provider() -> None:
    provider: Provider = FakeProvider()
    assert provider.capabilities == ZOHO_CAPABILITIES


# Plans.


def test_an_empty_provider_plans_the_domain_then_creates_then_aliases() -> None:
    provider = FakeProvider(fresh_domain(), [], Licenses(used=0, total=5))
    result = _plan(_section(), provider)
    assert result.refusals == ()
    assert result.changes == (
        Change("verify-ownership", DOMAIN),
        Change("enable-hosting", DOMAIN),
        Change("verify-mx", DOMAIN),
        Change("verify-spf", DOMAIN),
        Change("verify-dkim", DOMAIN, "mail1"),
        Change("default-dkim", DOMAIN, "mail1"),
        Change("create", "owner@example.com", "Example Owner"),
        Change("create", "agent@example.com", "Example Agent"),
        Change("add-alias", "owner@example.com", "admin@example.com"),
        Change("add-alias", "owner@example.com", "support@example.com"),
    )
    assert result.has_changes and not result.destructive
    assert result.observed == {}


def test_an_organization_that_matches_plans_nothing() -> None:
    result = _plan(_section(), _matching())
    assert result.changes == () and result.refusals == ()
    assert not result.has_changes
    assert set(result.observed) == {"owner@example.com", "agent@example.com"}
    assert result.licenses == Licenses(used=2, total=2)
    assert result.missing_dkim == ()


def test_addresses_are_compared_lowercased() -> None:
    provider = FakeProvider(
        verified_domain(),
        [
            dataclasses.replace(
                mailbox("owner", "Example Owner", "admin", "support"),
                address="Owner@Example.com",
                aliases=frozenset({"ADMIN@example.com", "support@EXAMPLE.com"}),
            ),
            mailbox("agent", "Example Agent"),
        ],
    )
    assert _plan(_section(), provider).changes == ()


def test_a_declared_mailbox_that_exists_is_adopted() -> None:
    provider = FakeProvider(
        verified_domain(), [mailbox("owner", "Old Name"), mailbox("agent", "Example Agent")]
    )
    result = _plan(_section(), provider)
    assert result.changes == (
        Change("display-name", "owner@example.com", "Example Owner"),
        Change("add-alias", "owner@example.com", "admin@example.com"),
        Change("add-alias", "owner@example.com", "support@example.com"),
    )


def test_an_undeclared_alias_on_a_declared_mailbox_is_removed() -> None:
    provider = _matching()
    provider.users["id-agent"] = mailbox("agent", "Example Agent", "old")
    result = _plan(_section(), provider)
    assert result.changes == (Change("remove-alias", "agent@example.com", "old@example.com"),)
    assert result.destructive


def test_an_alias_on_another_domain_is_left_alone() -> None:
    provider = _matching()
    provider.users["id-agent"] = dataclasses.replace(
        mailbox("agent", "Example Agent"), aliases=frozenset({"agent@example.org"})
    )
    assert _plan(_section(), provider).changes == ()


def test_an_alias_on_another_declared_mailbox_is_one_move() -> None:
    section = _section(aliases={"admin": "owner", "support": "agent"})
    result = _plan(section, _matching())
    assert result.changes == (
        Change("move-alias", "agent@example.com", "support@example.com from owner@example.com"),
    )
    assert not result.destructive


def test_an_undeclared_mailbox_is_unmanaged_and_untouched() -> None:
    provider = _matching()
    provider.users["id-stray"] = mailbox("stray", "Stray", "extra", enabled=False)
    result = _plan(_section(), provider)
    assert result.unmanaged == ("stray@example.com",)
    assert result.changes == ()


def test_disabled_plans_disable_and_back_plans_enable() -> None:
    section = _section(
        mailboxes={
            "owner": {"display_name": "Example Owner"},
            "agent": {"display_name": "Example Agent", "disabled": True},
        }
    )
    provider = _matching()
    assert _plan(section, provider).changes == (Change("disable", "agent@example.com"),)
    provider.users["id-agent"] = mailbox("agent", "Example Agent", enabled=False)
    assert _plan(section, provider).changes == ()
    assert _plan(_section(), provider).changes == (Change("enable", "agent@example.com"),)


def test_missing_dkim_lists_the_providers_selectors_the_section_lacks() -> None:
    extra = DkimSelector("900000002", "mail2", "v=DKIM1; k=rsa; p=BBBB", False, False)
    provider = _matching()
    provider.state = verified_domain(dkim=(*verified_domain().dkim, extra))
    result = _plan(_section(), provider)
    assert result.missing_dkim == (extra,)
    assert result.changes == ()


def test_a_dkim_key_with_other_whitespace_matches() -> None:
    provider = _matching()
    spaced = DkimSelector(
        "900000001", "mail1", "v=DKIM1;  k=rsa;\n p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8A", True, True
    )
    provider.state = verified_domain(dkim=(spaced,))
    assert _plan(_section(), provider).refusals == ()


def test_only_the_first_declared_selector_is_made_the_default() -> None:
    second = DkimSelector("900000002", "mail2", "v=DKIM1; k=rsa; p=BBBB", True, False)
    first = DkimSelector("900000001", "mail1", DKIM_KEY, True, False)
    provider = _matching()
    provider.state = verified_domain(dkim=(second, first))
    zoho = {
        "datacenter": "us",
        "organization_id": "10000001",
        "verification": VERIFICATION,
        "dkim": {"mail1": DKIM_KEY, "mail2": "v=DKIM1; k=rsa; p=BBBB"},
    }
    assert _plan(_section(zoho=zoho), provider).changes == (
        Change("default-dkim", DOMAIN, "mail1"),
    )


# Refusals.


def _refusals(section: EmailSection, provider: FakeProvider) -> tuple[str, ...]:
    return _plan(section, provider).refusals


def test_a_domain_missing_from_the_organization_is_refused_and_plans_nothing() -> None:
    provider = FakeProvider(None, [mailbox("owner", "Example Owner")])
    result = _plan(_section(), provider)
    assert result.changes == () and result.state is None
    assert len(result.refusals) == 1
    assert "example.com is not a domain" in result.refusals[0]


def test_a_different_verification_is_refused() -> None:
    provider = _matching()
    provider.state = verified_domain(verification="zoho-verification=zb11111111.zmverify.zoho.com")
    (refusal,) = _refusals(_section(), provider)
    assert "email.zoho.verification" in refusal


def test_a_declared_selector_missing_at_the_provider_is_refused() -> None:
    provider = _matching()
    provider.state = verified_domain(dkim=())
    (refusal,) = _refusals(_section(), provider)
    assert "email.zoho.dkim.mail1" in refusal and "no such selector" in refusal


def test_a_selector_with_another_key_is_refused() -> None:
    provider = _matching()
    provider.state = verified_domain(
        dkim=(DkimSelector("900000001", "mail1", "v=DKIM1; k=rsa; p=OTHER", True, True),)
    )
    (refusal,) = _refusals(_section(), provider)
    assert "email.zoho.dkim.mail1" in refusal and "differs" in refusal


def test_a_declared_address_that_is_an_unmanaged_mailboxs_alias_is_refused() -> None:
    provider = _matching()
    provider.users["id-stray"] = mailbox("stray", "Stray", "agent2")
    section = _section(aliases={"admin": "owner", "support": "owner", "agent2": "agent"})
    (refusal,) = _refusals(section, provider)
    assert "agent2@example.com is already an alias of stray@example.com" in refusal


def test_a_declared_mailbox_that_is_an_unmanaged_mailboxs_alias_is_refused() -> None:
    provider = _matching()
    provider.users["id-stray"] = mailbox("stray", "Stray", "newbie")
    section = _section(
        mailboxes={
            "owner": {"display_name": "Example Owner"},
            "agent": {"display_name": "Example Agent"},
            "newbie": {"display_name": "Newbie"},
        }
    )
    result = _plan(section, provider)
    assert len(result.refusals) == 1 and "newbie@example.com" in result.refusals[0]
    assert all(change.kind != "create" for change in result.changes)


def test_more_creates_than_free_licenses_is_refused() -> None:
    provider = FakeProvider(verified_domain(), [], Licenses(used=3, total=4))
    (refusal,) = _refusals(_section(), provider)
    assert "2 new mailboxes" in refusal and "1" in refusal


def test_unknown_licenses_refuse_nothing() -> None:
    provider = FakeProvider(verified_domain(), [], None)
    assert _refusals(_section(), provider) == ()


@pytest.mark.parametrize(
    ("over", "unverified"),
    [
        ({"spf_verified": False}, "SPF"),
        ({"dkim": (DkimSelector("900000001", "mail1", DKIM_KEY, False, True),)}, "DKIM"),
    ],
)
def test_a_strict_dmarc_policy_needs_spf_and_dkim_verified(
    over: dict[str, Any], unverified: str
) -> None:
    provider = _matching()
    provider.state = verified_domain(**over)
    (refusal,) = _refusals(_section(dmarc={"policy": "quarantine"}), provider)
    assert "email.dmarc.policy quarantine" in refusal and unverified in refusal
    assert _refusals(_section(), provider) == ()


def test_a_disabled_administrator_is_refused_even_alone() -> None:
    section = _section(
        mailboxes={"owner": {"display_name": "Example Owner", "disabled": True}},
        aliases={},
    )
    provider = FakeProvider(
        verified_domain(), [mailbox("owner", "Example Owner", administrator=True)]
    )
    result = _plan(section, provider)
    assert len(result.refusals) == 1 and "administrator" in result.refusals[0]
    assert result.changes == ()


def test_mailboxes_on_a_provider_without_mailboxes_are_refused() -> None:
    capabilities = dataclasses.replace(ZOHO_CAPABILITIES, mailboxes=False)
    provider = FakeProvider(verified_domain(), [], capabilities=capabilities)
    result = _plan(_section(), provider)
    assert result.refusals == ("email.mailboxes: zoho has no mailboxes",)
    assert result.changes == ()


# Applies.


def test_apply_makes_the_changes_in_order_with_removals_last() -> None:
    provider = FakeProvider(
        fresh_domain(),
        [mailbox("owner", "Old Name", "support", "old", administrator=True)],
        Licenses(used=1, total=3),
    )
    section = _section(aliases={"admin": "owner", "support": "agent"})
    made = _apply(section, provider)
    assert provider.writes == [
        ("verify_ownership", DOMAIN),
        ("enable_hosting", DOMAIN),
        ("verify_mx", DOMAIN),
        ("verify_spf", DOMAIN),
        ("verify_dkim", DOMAIN, "mail1"),
        ("make_dkim_default", DOMAIN, "mail1"),
        ("create_mailbox", "agent@example.com", "Example Agent"),
        ("set_display_name", "owner@example.com", "Example Owner"),
        ("remove_alias", "owner@example.com", "support@example.com"),
        ("add_alias", "agent@example.com", "support@example.com"),
        ("add_alias", "owner@example.com", "admin@example.com"),
        ("remove_alias", "owner@example.com", "old@example.com"),
    ]
    assert [change.kind for change in made] == [
        "verify-ownership",
        "enable-hosting",
        "verify-mx",
        "verify-spf",
        "verify-dkim",
        "default-dkim",
        "create",
        "display-name",
        "move-alias",
        "add-alias",
        "remove-alias",
    ]
    # A second run finds nothing left to do.
    provider.state = verified_domain()
    assert _plan(section, provider).changes == ()


def test_apply_enables_and_disables() -> None:
    section = _section(
        mailboxes={
            "owner": {"display_name": "Example Owner"},
            "agent": {"display_name": "Example Agent", "disabled": True},
        }
    )
    provider = _matching()
    _apply(section, provider)
    assert provider.writes == [("disable", "agent@example.com")]
    _apply(_section(), provider)
    assert provider.writes[-1] == ("enable", "agent@example.com")


def test_apply_refuses_to_start_with_refusals() -> None:
    provider = FakeProvider(fresh_domain(), [], Licenses(used=0, total=0))
    planned = _plan(_section(), provider)
    with pytest.raises(RunError, match="refusals"):
        apply(planned, _section(), provider, LOGGER, sleep=lambda _: None)
    assert provider.writes == []


def test_apply_asks_again_until_the_domain_is_verified() -> None:
    provider = FakeProvider(fresh_domain(), [], None, verify_after=2)
    sleeps: list[float] = []
    _apply(_section(), provider, sleeps)
    assert sleeps == [20.0, 20.0]
    writes = provider.writes
    assert writes[:4] == [
        ("verify_ownership", DOMAIN),
        ("verify_ownership", DOMAIN),
        ("verify_ownership", DOMAIN),
        ("enable_hosting", DOMAIN),
    ]
    assert ("create_mailbox", "owner@example.com", "Example Owner") in writes


def test_apply_stops_with_rerun_when_the_domain_never_verifies() -> None:
    provider = FakeProvider(fresh_domain(), [], None, verify_after=None)
    sleeps: list[float] = []
    with pytest.raises(RunError, match="re-run"):
        _apply(_section(), provider, sleeps)
    assert sum(sleeps) == 180.0 and set(sleeps) == {20.0}
    assert {write[0] for write in provider.writes} == {"verify_ownership"}


def test_apply_on_a_verified_domain_neither_asks_nor_waits() -> None:
    provider = FakeProvider(verified_domain(hosting_enabled=False), [], None)
    sleeps: list[float] = []
    _apply(_section(), provider, sleeps)
    assert sleeps == []
    assert ("verify_ownership", DOMAIN) not in provider.writes
    assert provider.writes[0] == ("enable_hosting", DOMAIN)


def test_a_failed_record_check_warns_and_the_mailboxes_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeProvider(fresh_domain(), [], None, record_checks=False)
    with caplog.at_level(logging.WARNING):
        _apply(_section(), provider)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 4
    assert "MX record" in warnings[0] and "SPF record" in warnings[1]
    assert "DKIM selector mail1" in warnings[2]
    assert "not making DKIM selector mail1 the default" in warnings[3]
    assert ("make_dkim_default", DOMAIN, "mail1") not in provider.writes
    assert ("create_mailbox", "owner@example.com", "Example Owner") in provider.writes


def test_an_already_done_create_or_alias_add_counts_as_done() -> None:
    provider = FakeProvider(
        verified_domain(), [], None, already=frozenset({"create_mailbox", "add_alias"})
    )
    made = _apply(_section(), provider)
    assert [change.kind for change in made] == ["create", "create", "add-alias", "add-alias"]
    assert ("add_alias", "owner@example.com", "admin@example.com") in provider.writes


def test_created_mailboxes_get_a_random_password_never_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeProvider(verified_domain(), [], None)
    with caplog.at_level(logging.DEBUG):
        made = _apply(_section(), provider)
    assert len(provider.passwords) == 2
    assert len(set(provider.passwords)) == 2
    for password in provider.passwords:
        assert len(password) == 24
        assert any(c.islower() for c in password)
        assert any(c.isupper() for c in password)
        assert any(c.isdigit() for c in password)
        assert any(c in "!@#$%^&*" for c in password)
        assert password not in caplog.text
        assert all(password not in repr(change) for change in made)
        assert all(password not in str(write) for write in provider.writes)
