"""The live half of an email provider: what Jaws reads and writes at its admin API.

The interface has no delete of any kind, so no adapter can implement one: a mailbox,
a domain or an organization is only ever removed by hand, in the provider's console.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from jaws.email.catalog import Capabilities
from jaws.errors import RunError


@dataclass(frozen=True)
class DkimSelector:
    id: str
    selector: str
    public_key: str
    verified: bool
    default: bool


@dataclass(frozen=True)
class DomainState:
    name: str
    #: The TXT value the provider expects for ownership.
    verification: str
    ownership_verified: bool
    hosting_enabled: bool
    mx_verified: bool
    spf_verified: bool
    dkim: tuple[DkimSelector, ...]


@dataclass(frozen=True)
class Mailbox:
    #: The primary address.
    address: str
    id: str
    account_id: str
    display_name: str
    #: The other addresses the mailbox receives, its primary excluded.
    aliases: frozenset[str]
    enabled: bool
    administrator: bool


@dataclass(frozen=True)
class Licenses:
    used: int
    total: int


class AlreadyDone(RunError):  # noqa: N818 - the interface's name
    """A write found its result already there (a mailbox or an alias that exists)."""


class Provider(Protocol):
    capabilities: Capabilities

    def domain(self, name: str) -> DomainState | None:
        """The domain's state, or None when it isn't in the organization."""
        ...

    def mailboxes(self, domain: str) -> list[Mailbox]:
        """Every user whose primary address is on the domain."""
        ...

    def licenses(self) -> Licenses | None:
        """The seats in use and bought, or None when the provider doesn't sell seats."""
        ...

    def create_mailbox(self, address: str, display_name: str, password: str) -> Mailbox: ...

    def set_display_name(self, mailbox: Mailbox, display_name: str) -> None: ...

    def add_alias(self, mailbox: Mailbox, address: str) -> None: ...

    def remove_alias(self, mailbox: Mailbox, address: str) -> None: ...

    def disable(self, mailbox: Mailbox) -> None: ...

    def enable(self, mailbox: Mailbox) -> None: ...

    def verify_ownership(self, domain: str) -> bool: ...

    def enable_hosting(self, domain: str) -> None: ...

    def verify_mx(self, domain: str) -> bool: ...

    def verify_spf(self, domain: str) -> bool: ...

    def verify_dkim(self, domain: str, selector: DkimSelector) -> bool: ...

    def make_dkim_default(self, domain: str, selector: DkimSelector) -> None: ...
