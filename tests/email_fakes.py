"""An in-memory email provider for the reconcile's tests."""

from __future__ import annotations

import dataclasses
from typing import Any

from jaws.email.catalog import ZOHO_CAPABILITIES, Capabilities
from jaws.email.provider import AlreadyDone, DkimSelector, DomainState, Licenses, Mailbox

DOMAIN = "example.com"
VERIFICATION = "zoho-verification=zb00000000.zmverify.zoho.com"
DKIM_KEY = "v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8A"

READS = frozenset({"domain", "mailboxes", "licenses"})


def verified_domain(**over: Any) -> DomainState:
    """A domain with every check passed and `mail1` the default selector."""
    values: dict[str, Any] = {
        "name": DOMAIN,
        "verification": VERIFICATION,
        "ownership_verified": True,
        "hosting_enabled": True,
        "mx_verified": True,
        "spf_verified": True,
        "dkim": (DkimSelector("900000001", "mail1", DKIM_KEY, True, True),),
    }
    values.update(over)
    return DomainState(**values)


def fresh_domain() -> DomainState:
    """A domain just added to the organization: nothing verified."""
    return verified_domain(
        ownership_verified=False,
        hosting_enabled=False,
        mx_verified=False,
        spf_verified=False,
        dkim=(DkimSelector("900000001", "mail1", DKIM_KEY, False, False),),
    )


def mailbox(name: str, display_name: str, *aliases: str, **over: Any) -> Mailbox:
    values: dict[str, Any] = {
        "address": f"{name}@{DOMAIN}",
        "id": f"id-{name}",
        "account_id": f"account-{name}",
        "display_name": display_name,
        "aliases": frozenset(f"{a}@{DOMAIN}" for a in aliases),
        "enabled": True,
        "administrator": False,
    }
    values.update(over)
    return Mailbox(**values)


class FakeProvider:
    """Implements `jaws.email.provider.Provider` in memory.

    Every call is in `calls` as a tuple, and every write also in `writes`; passwords
    given to `create_mailbox` are kept apart, in `passwords`, never in a tuple.
    A method named in `already` makes its change and then raises `AlreadyDone`, as a
    provider does when an earlier run already made it. `verify_after` is how many
    `verify_ownership` calls answer False before one answers True (None: never);
    `record_checks` is what `verify_mx`, `verify_spf` and `verify_dkim` answer.
    """

    def __init__(
        self,
        state: DomainState | None = None,
        mailboxes: list[Mailbox] | None = None,
        licenses: Licenses | None = None,
        *,
        capabilities: Capabilities = ZOHO_CAPABILITIES,
        already: frozenset[str] = frozenset(),
        verify_after: int | None = 0,
        record_checks: bool = True,
    ) -> None:
        self.capabilities = capabilities
        self.state = state
        self.users: dict[str, Mailbox] = {m.id: m for m in mailboxes or []}
        self.seats = licenses
        self.already = already
        self.verify_after = verify_after
        self.calls: list[tuple[str, ...]] = []
        self.record_checks = record_checks
        self.passwords: list[str] = []
        self._ownership_asks = 0

    @property
    def writes(self) -> list[tuple[str, ...]]:
        return [call for call in self.calls if call[0] not in READS]

    def _write(self, *call: str) -> None:
        self.calls.append(call)

    def _done(self, method: str) -> None:
        if method in self.already:
            raise AlreadyDone(f"{method}: already there")

    def _replace(self, target: Mailbox, **changes: Any) -> None:
        self.users[target.id] = dataclasses.replace(self.users[target.id], **changes)

    # Reads.
    def domain(self, name: str) -> DomainState | None:
        self.calls.append(("domain", name))
        return self.state

    def mailboxes(self, domain: str) -> list[Mailbox]:
        self.calls.append(("mailboxes", domain))
        return [m for m in self.users.values() if m.address.lower().endswith("@" + domain)]

    def licenses(self) -> Licenses | None:
        self.calls.append(("licenses",))
        return self.seats

    # Writes.
    def create_mailbox(self, address: str, display_name: str, password: str) -> Mailbox:
        self._write("create_mailbox", address, display_name)
        self.passwords.append(password)
        name = address.split("@")[0]
        created = mailbox(name, display_name)
        self.users[created.id] = created
        self._done("create_mailbox")
        return created

    def set_display_name(self, mailbox: Mailbox, display_name: str) -> None:
        self._write("set_display_name", mailbox.address, display_name)
        self._replace(mailbox, display_name=display_name)

    def add_alias(self, mailbox: Mailbox, address: str) -> None:
        self._write("add_alias", mailbox.address, address)
        current = self.users[mailbox.id]
        self._replace(mailbox, aliases=current.aliases | {address})
        self._done("add_alias")

    def remove_alias(self, mailbox: Mailbox, address: str) -> None:
        self._write("remove_alias", mailbox.address, address)
        current = self.users[mailbox.id]
        self._replace(mailbox, aliases=current.aliases - {address})

    def disable(self, mailbox: Mailbox) -> None:
        self._write("disable", mailbox.address)
        self._replace(mailbox, enabled=False)

    def enable(self, mailbox: Mailbox) -> None:
        self._write("enable", mailbox.address)
        self._replace(mailbox, enabled=True)

    def verify_ownership(self, domain: str) -> bool:
        self._write("verify_ownership", domain)
        self._ownership_asks += 1
        if self.verify_after is None or self._ownership_asks <= self.verify_after:
            return False
        if self.state is not None:
            self.state = dataclasses.replace(self.state, ownership_verified=True)
        return True

    def enable_hosting(self, domain: str) -> None:
        self._write("enable_hosting", domain)

    def verify_mx(self, domain: str) -> bool:
        self._write("verify_mx", domain)
        return self.record_checks

    def verify_spf(self, domain: str) -> bool:
        self._write("verify_spf", domain)
        return self.record_checks

    def verify_dkim(self, domain: str, selector: DkimSelector) -> bool:
        self._write("verify_dkim", domain, selector.selector)
        return self.record_checks

    def make_dkim_default(self, domain: str, selector: DkimSelector) -> None:
        self._write("make_dkim_default", domain, selector.selector)
