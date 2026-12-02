"""Compare the hub's `email` section with what the provider has, and apply the difference.

There is no state: every run reads the provider again, so a run that stopped partway
is finished by the next one. A plan only reads; an apply plans again first (its caller
passes a fresh plan) and refuses whatever the plan refuses.
"""

from __future__ import annotations

import secrets
import string
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from logging import Logger
from typing import Literal, get_args

from jaws import fingerprints
from jaws.email.provider import (
    AlreadyDone,
    DkimSelector,
    DomainState,
    Licenses,
    Mailbox,
    Provider,
)
from jaws.errors import RunError
from jaws.settings import EmailSection

ChangeKind = Literal[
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
    "enable",
    "disable",
    "remove-alias",
]

_ORDER = {kind: index for index, kind in enumerate(get_args(ChangeKind))}
_DOMAIN_KINDS = frozenset(get_args(ChangeKind)[:6])
_DESTRUCTIVE = frozenset({"remove-alias", "disable"})

#: How long an apply waits for the domain's ownership after asking, and how often it looks.
VERIFY_TIMEOUT = 180.0
VERIFY_INTERVAL = 20.0

PASSWORD_LENGTH = 24
_SPECIALS = "!@#$%^&*"


@dataclass(frozen=True)
class Change:
    kind: ChangeKind
    #: The mailbox's address, or the domain's for a domain step.
    address: str
    #: The alias, the new display name, the selector, or for `move-alias`
    #: `"<alias> from <old mailbox>"`.
    detail: str = ""


@dataclass(frozen=True)
class EmailPlan:
    domain: str
    state: DomainState | None
    changes: tuple[Change, ...]
    refusals: tuple[str, ...]
    #: Mailboxes on the domain that the section doesn't declare; never changed.
    unmanaged: tuple[str, ...]
    licenses: Licenses | None
    #: Selectors the provider has that the section lacks.
    missing_dkim: tuple[DkimSelector, ...]
    #: Each lowercased primary address to its mailbox, as read.
    observed: Mapping[str, Mailbox]

    @property
    def has_changes(self) -> bool:
        return bool(self.changes)

    @property
    def destructive(self) -> bool:
        return any(change.kind in _DESTRUCTIVE for change in self.changes)

    @property
    def fingerprint(self) -> str:
        """What a release's reviewer approves: the changes, in order of kind and address."""
        return fingerprints.changes(asdict(change) for change in self.changes)


def _key(value: str) -> str:
    return "".join(value.split())


def _domain_steps(
    section: EmailSection, state: DomainState
) -> tuple[list[Change], list[str], list[DkimSelector]]:
    """The domain's steps, its refusals, and the provider's selectors the section lacks."""
    changes: list[Change] = []
    refusals: list[str] = []
    name = section.domain
    zoho = section.zoho
    if zoho is not None and zoho.verification != state.verification:
        refusals.append(
            f"email.zoho.verification differs from the value {section.provider} expects "
            f"for {name}: {state.verification}"
        )
    if not state.ownership_verified:
        changes.append(Change("verify-ownership", name))
    if not state.hosting_enabled:
        changes.append(Change("enable-hosting", name))
    if not state.mx_verified:
        changes.append(Change("verify-mx", name))
    if not state.spf_verified:
        changes.append(Change("verify-spf", name))
    declared = dict(zoho.dkim) if zoho is not None else {}
    at_provider = {selector.selector: selector for selector in state.dkim}
    first = True
    for selector_name, value in declared.items():
        selector = at_provider.get(selector_name)
        if selector is None:
            refusals.append(
                f"email.zoho.dkim.{selector_name}: {section.provider} has no such selector "
                f"for {name}; make it in the provider's console first"
            )
        elif _key(selector.public_key) != _key(value):
            refusals.append(
                f"email.zoho.dkim.{selector_name}: the value differs from "
                f"{section.provider}'s key for that selector"
            )
        else:
            if not selector.verified:
                changes.append(Change("verify-dkim", name, selector_name))
            if first and not selector.default:
                changes.append(Change("default-dkim", name, selector_name))
        first = False
    missing = [selector for selector in state.dkim if selector.selector not in declared]
    dkim_verified = any(
        at_provider[s].verified
        for s, v in declared.items()
        if s in at_provider and _key(at_provider[s].public_key) == _key(v)
    )
    if section.dmarc.policy != "none":
        unverified = [
            check for check, ok in (("SPF", state.spf_verified), ("DKIM", dkim_verified)) if not ok
        ]
        if unverified:
            refusals.append(
                f"email.dmarc.policy {section.dmarc.policy} needs {' and '.join(unverified)} "
                f"verified by {section.provider} first; set it to none until they are"
            )
    return changes, refusals, missing


def plan(section: EmailSection, provider: Provider) -> EmailPlan:
    """Compare the section with the provider. Makes read calls only."""
    name = section.domain
    capabilities = provider.capabilities
    refusals: list[str] = []
    if section.mailboxes and not capabilities.mailboxes:
        refusals.append(f"email.mailboxes: {section.provider} has no mailboxes")
    state = provider.domain(name)
    if state is None:
        refusals.append(f"{name} is not a domain of the {section.provider} organization")
        return EmailPlan(name, None, (), tuple(refusals), (), None, (), {})
    changes, domain_refusals, missing = _domain_steps(section, state)
    refusals.extend(domain_refusals)

    observed = {mailbox.address.lower(): mailbox for mailbox in provider.mailboxes(name)}
    licenses = provider.licenses()
    holder_of = {
        alias.lower(): address for address, mailbox in observed.items() for alias in mailbox.aliases
    }
    mailbox_addresses = {section.address(n).lower(): n for n in section.mailboxes}
    alias_targets = {
        section.address(alias).lower(): section.address(target).lower()
        for alias, target in section.aliases.items()
    }

    for address in [*mailbox_addresses, *alias_targets]:
        holder = holder_of.get(address)
        if holder is None:
            continue
        if holder not in mailbox_addresses:
            refusals.append(f"{address} is already an alias of {holder}, which jaws doesn't manage")
        elif address in mailbox_addresses:
            refusals.append(
                f"{address} is declared as a mailbox but is an alias of {holder}; "
                "remove the alias first"
            )

    creates = 0
    if capabilities.mailboxes:
        for address, mailbox_name in mailbox_addresses.items():
            declared = section.mailboxes[mailbox_name]
            existing = observed.get(address)
            if declared.disabled and not capabilities.can_disable:
                refusals.append(
                    f"email.mailboxes.{mailbox_name}: {section.provider} can't disable a mailbox"
                )
            if existing is None:
                if address not in holder_of:
                    creates += 1
                    changes.append(Change("create", address, declared.display_name))
                    if declared.disabled:
                        changes.append(Change("disable", address))
                continue
            if existing.display_name != declared.display_name:
                changes.append(Change("display-name", address, declared.display_name))
            if declared.disabled and existing.administrator:
                refusals.append(
                    f"email.mailboxes.{mailbox_name}: {address} is an administrator, "
                    "and jaws never disables one"
                )
            elif declared.disabled and existing.enabled:
                changes.append(Change("disable", address))
            elif not declared.disabled and not existing.enabled:
                changes.append(Change("enable", address))

        for alias, target in alias_targets.items():
            holder = holder_of.get(alias)
            if holder == target:
                continue
            if holder is not None:
                if holder in mailbox_addresses:
                    changes.append(Change("move-alias", target, f"{alias} from {holder}"))
                continue  # an unmanaged mailbox's alias: refused above
            if alias in observed:
                refusals.append(f"{alias} is a mailbox jaws doesn't manage, not a free address")
                continue
            changes.append(Change("add-alias", target, alias))

        suffix = "@" + name.lower()
        for address in mailbox_addresses:
            existing = observed.get(address)
            if existing is None:
                continue
            for alias in sorted(existing.aliases):
                folded = alias.lower()
                if (
                    folded.endswith(suffix)
                    and folded not in alias_targets
                    and folded not in mailbox_addresses
                ):
                    changes.append(Change("remove-alias", address, folded))

    if licenses is not None and creates > licenses.total - licenses.used:
        free = licenses.total - licenses.used
        refusals.append(
            f"{creates} new mailboxes need {creates} free licenses and the organization has "
            f"{free}; buy them in the provider's console (jaws never buys one)"
        )

    unmanaged = tuple(sorted(a for a in observed if a not in mailbox_addresses))
    changes.sort(key=lambda change: _ORDER[change.kind])
    return EmailPlan(
        domain=name,
        state=state,
        changes=tuple(changes),
        refusals=tuple(refusals),
        unmanaged=unmanaged,
        licenses=licenses,
        missing_dkim=tuple(missing),
        observed=observed,
    )


def _password() -> str:
    """A random password nobody keeps: the owner sets the real one in the console."""
    alphabet = string.ascii_letters + string.digits + _SPECIALS
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(PASSWORD_LENGTH))
        if (
            any(c.islower() for c in candidate)
            and any(c.isupper() for c in candidate)
            and any(c.isdigit() for c in candidate)
            and any(c in _SPECIALS for c in candidate)
        ):
            return candidate


def _selector(state: DomainState | None, name: str) -> DkimSelector:
    for selector in state.dkim if state is not None else ():
        if selector.selector == name:
            return selector
    raise RunError(f"DKIM selector {name} is no longer at the provider; re-run the job")


def _verify_ownership(
    domain: str, provider: Provider, logger: Logger, sleep: Callable[[float], None]
) -> None:
    """Ask the provider to verify ownership, again every 20 s, for up to 180 s."""
    waited = 0.0
    while not provider.verify_ownership(domain):
        if waited >= VERIFY_TIMEOUT:
            raise RunError(
                f"{domain} isn't verified {int(VERIFY_TIMEOUT)} s after asking; "
                "the records may still be propagating: re-run the job"
            )
        logger.info("waiting for %s to be verified (%d s so far)", domain, int(waited))
        sleep(VERIFY_INTERVAL)
        waited += VERIFY_INTERVAL


_RECORDS = {"verify-mx": "MX", "verify-spf": "SPF", "verify-dkim": "DKIM"}


def apply(
    plan: EmailPlan,
    section: EmailSection,
    provider: Provider,
    logger: Logger,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Change]:
    """Make the plan's changes in order, and return the ones made."""
    if plan.refusals:
        raise RunError(
            "the email plan has refusals, so nothing was applied:\n"
            + "\n".join(f"- {r}" for r in plan.refusals)
        )
    domain = plan.domain
    done: list[Change] = []
    unverified: set[str] = set()  # selectors that didn't verify in this apply
    for change in plan.changes:
        if change.kind not in _DOMAIN_KINDS:
            continue
        if change.kind == "default-dkim" and change.detail in unverified:
            logger.warning(
                "not making DKIM selector %s the default: it didn't verify yet; "
                "the next apply tries again",
                change.detail,
            )
            continue
        logger.info("%s %s %s", change.kind, domain, change.detail)
        result: bool | None = None
        if change.kind == "verify-ownership":
            # Nothing else runs for a domain whose ownership isn't verified.
            _verify_ownership(domain, provider, logger, sleep)
        elif change.kind == "enable-hosting":
            provider.enable_hosting(domain)
        elif change.kind == "verify-mx":
            result = provider.verify_mx(domain)
        elif change.kind == "verify-spf":
            result = provider.verify_spf(domain)
        elif change.kind == "verify-dkim":
            result = provider.verify_dkim(domain, _selector(plan.state, change.detail))
        else:
            provider.make_dkim_default(domain, _selector(plan.state, change.detail))
        if result is False:
            record = _RECORDS[change.kind]
            if change.kind == "verify-dkim":
                record = f"DKIM selector {change.detail}"
                unverified.add(change.detail)
            logger.warning(
                "%s didn't verify the %s record of %s yet (DNS may still be propagating); "
                "the next apply asks again",
                section.provider,
                record,
                domain,
            )
        done.append(change)

    mailboxes = dict(plan.observed)
    names = {section.address(n).lower(): n for n in section.mailboxes}

    def mailbox(address: str) -> Mailbox:
        found = mailboxes.get(address)
        if found is None:
            for item in provider.mailboxes(domain):
                mailboxes[item.address.lower()] = item
            found = mailboxes.get(address)
        if found is None:
            raise RunError(f"{address} isn't at the provider; re-run the job")
        return found

    def add_alias(target: Mailbox, alias: str) -> None:
        try:
            provider.add_alias(target, alias)
        except AlreadyDone:
            logger.info("alias %s is already on %s", alias, target.address)

    for change in plan.changes:
        if change.kind in _DOMAIN_KINDS:
            continue
        logger.info("%s %s %s", change.kind, change.address, change.detail)
        if change.kind == "create":
            display_name = section.mailboxes[names[change.address]].display_name
            try:
                mailboxes[change.address] = provider.create_mailbox(
                    change.address, display_name, _password()
                )
            except AlreadyDone:
                logger.info("mailbox %s already exists", change.address)
                mailboxes.pop(change.address, None)
                mailbox(change.address)
        elif change.kind == "display-name":
            provider.set_display_name(mailbox(change.address), change.detail)
        elif change.kind == "move-alias":
            alias, _, old = change.detail.partition(" from ")
            provider.remove_alias(mailbox(old), alias)
            add_alias(mailbox(change.address), alias)
        elif change.kind == "add-alias":
            add_alias(mailbox(change.address), change.detail)
        elif change.kind == "enable":
            provider.enable(mailbox(change.address))
        elif change.kind == "disable":
            provider.disable(mailbox(change.address))
        else:
            provider.remove_alias(mailbox(change.address), change.detail)
        done.append(change)
    return done
