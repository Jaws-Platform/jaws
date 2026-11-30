"""What each email provider can do, and its fixed values.

Constants that ship with Jaws, from the providers' own documentation. This module
imports nothing from Jaws, so the tool configuration can import it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Capabilities:
    """What a provider supports, and the limits the configuration is checked against."""

    mailboxes: bool
    #: The most aliases one mailbox may have; None when the provider sets no limit.
    max_aliases: int | None
    #: Names the provider refuses for a mailbox or an alias.
    reserved_names: frozenset[str]
    can_disable: bool
    sells_seats: bool


@dataclass(frozen=True)
class Datacenter:
    """One of a provider's regions: its hosts and the records mail needs."""

    api: str
    accounts: str
    admin: str
    #: (priority, host) of each MX record.
    mx: tuple[tuple[int, str], ...]
    spf_include: str


ZOHO_CAPABILITIES = Capabilities(True, 29, frozenset({"abuse", "postmaster"}), True, True)

ZOHO_DATACENTERS: Mapping[str, Datacenter] = {
    "us": Datacenter(
        api="https://mail.zoho.com",
        accounts="https://accounts.zoho.com",
        admin="https://mailadmin.zoho.com",
        mx=((10, "mx.zoho.com"), (20, "mx2.zoho.com"), (50, "mx3.zoho.com")),
        spf_include="zohomail.com",
    ),
}

CAPABILITIES: Mapping[str, Capabilities] = {"zoho": ZOHO_CAPABILITIES}
