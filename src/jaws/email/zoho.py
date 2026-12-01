"""Zoho Mail's documented admin REST API, as a `jaws.email.provider.Provider`.

The calls, `mode` values and response fields are Zoho's API reference's
(https://www.zoho.com/mail/help/api/). Each response is parsed by one function,
so a field Zoho spells differently in production is one change. Every answer's
body is read: Zoho reports a failed check in a `200`.

What the adapter respects: one access token for each instance (Zoho allows 10 in
10 minutes), at least 2.1 s between requests (30 a minute), and a header of
`Authorization: Zoho-oauthtoken <token>`. Its error messages hold the HTTP status,
Zoho's `status.description` and `data.moreInfo` only, with every secret masked: never
a request body, a header or a URL's query.
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.parse
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from jaws.email.catalog import ZOHO_CAPABILITIES, ZOHO_DATACENTERS, Datacenter
from jaws.email.credentials import Credential, secret_values
from jaws.email.http import Request, Response, Transport, urllib_transport
from jaws.email.provider import AlreadyDone, DkimSelector, DomainState, Licenses, Mailbox
from jaws.errors import ConfigError, RunError
from jaws.settings import ZohoSettings

#: Seconds kept between two requests: Zoho allows 30 a minute.
REQUEST_GAP_SECONDS = 2.1
#: Seconds between two attempts at a throttled token request.
THROTTLE_WAIT_SECONDS = 60.0
#: Users asked for in one page of the listing (Zoho's default is 10).
PAGE_SIZE = 50
_MASK = "***"
_ADMIN_ROLES = frozenset({"admin", "super_admin"})
_REVOKED = "the credential may have been revoked: set it again with `jaws email credentials set`"


class ZohoError(RunError):
    """Zoho refused a request, or answered something the adapter can't read."""


class ZohoThrottled(ZohoError):  # noqa: N818 - the interface's name
    """Zoho is limiting the requests: the run is to wait or be re-run."""


def _redact(text: str, secrets: Iterable[str]) -> str:
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, _MASK)
    return text


def _json(response: Response) -> Any:
    try:
        return json.loads(response.body)
    except ValueError:
        return None


def _datacenter(name: str) -> Datacenter:
    try:
        return ZOHO_DATACENTERS[name]
    except KeyError:
        raise ConfigError(f"{name!r} is not a Zoho data center Jaws knows") from None


# --- Token responses --------------------------------------------------------------------------


def _token_throttled(error: str) -> bool:
    return "too many requests" in error.lower() or error == "Access Denied"


def _ok_status(status: int) -> bool:
    return 200 <= status < 300


#: What the transport raises when Zoho can't be reached or answers something that isn't HTTP.
_UNREACHABLE = (OSError, http.client.HTTPException)


def _token_answer(
    response: Response, action: str, secrets: Iterable[str], hint: str
) -> dict[str, Any]:
    """The token endpoint's JSON, or the error it names. Only the `error` code is quoted,
    followed by `hint`, which only an error Zoho names earns."""
    document = _json(response)
    if not isinstance(document, dict):
        raise ZohoError(f"Zoho's accounts server answered {response.status} to {action}")
    error = document.get("error")
    if isinstance(error, str) and error:
        description = str(document.get("error_description", ""))
        if _token_throttled(error) or _token_throttled(description):
            raise ZohoThrottled(
                f"Zoho is limiting token requests ({action}); wait a few minutes and re-run"
            )
        raise ZohoError(_redact(f"Zoho refused {action}: {error}; {hint}", secrets))
    if not _ok_status(response.status):
        raise ZohoError(f"Zoho's accounts server answered {response.status} to {action}")
    return document


def _scopes(document: Mapping[str, Any]) -> tuple[str, ...] | None:
    """The granted scopes, space- or comma-separated; None when the answer has none."""
    value = document.get("scope")
    if not isinstance(value, str):
        return None
    return tuple(s for s in value.replace(",", " ").split() if s)


def _form(fields: Mapping[str, str]) -> bytes:
    return urllib.parse.urlencode(fields).encode()


_FORM_HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept": "application/json",
}


def exchange_code(
    datacenter: str,
    client_id: str,
    client_secret: str,
    code: str,
    transport: Transport = urllib_transport,
) -> Credential:
    """Trade a Self Client's one-time grant code for a refresh token."""
    secrets = [client_secret, code]
    url = f"{_datacenter(datacenter).accounts}/oauth/v2/token"
    body = _form(
        {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
        }
    )
    try:
        response = transport(Request("POST", url, _FORM_HEADERS, body))
    except _UNREACHABLE as exc:
        raise ZohoError(f"could not reach Zoho's accounts server ({type(exc).__name__})") from None
    document = _token_answer(
        response, "the grant code", secrets, "generate a new code and run this again"
    )
    refresh_token = document.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        raise ZohoError(
            "Zoho's answer to the grant code held no refresh token; generate a new code and retry"
        )
    return Credential(client_id, client_secret, refresh_token, _scopes(document))


# --- API responses ----------------------------------------------------------------------------


def _flag(value: Any) -> bool:
    """A status field: a boolean, or a string (`mxstatus` is `"expired"` in the samples)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "verified"}
    return False


def _data(document: Any) -> Any:
    return document.get("data") if isinstance(document, dict) else None


def _parse_domain(name: str, document: Any) -> DomainState:
    """`GET .../domains/{domain}`."""
    data = _data(document)
    if not isinstance(data, dict) or not data:
        raise ZohoError(f"Zoho's answer for the domain {name} has no domain in it")
    code = str(data.get("CNAMEVerificationCode", ""))
    selectors = data.get("dkimDetailList") or []
    return DomainState(
        name=str(data.get("domainName") or name),
        verification=f"zoho-verification={code}.zmverify.zoho.com" if code else "",
        ownership_verified=_flag(data.get("verificationStatus")),
        hosting_enabled=_flag(data.get("mailHostingEnabled")),
        mx_verified=_flag(data.get("mxstatus")),
        spf_verified=_flag(data.get("spfstatus")),
        dkim=tuple(
            DkimSelector(
                id=str(item.get("dkimId", "")),
                selector=str(item.get("selector", "")),
                public_key=str(item.get("publicKey", "")),
                verified=_flag(item.get("isVerified")),
                default=_flag(item.get("isDefault")),
            )
            for item in selectors
            if isinstance(item, dict)
        ),
    )


def _enabled(user: Mapping[str, Any]) -> bool:
    """Zoho's sample has `enabled: true`, `status: true` and `mailboxStatus: "enabled"`.

    The first of them present decides; none present (or none readable) counts as enabled.
    """
    for key in ("enabled", "status"):
        if isinstance(user.get(key), bool):
            return bool(user[key])
    mailbox_status = user.get("mailboxStatus")
    if isinstance(mailbox_status, str) and mailbox_status:
        return mailbox_status.strip().lower() == "enabled"
    return True


def _parse_user(user: Mapping[str, Any]) -> Mailbox:
    """One user of the listing, or the one `POST .../accounts` returns."""
    address = str(user.get("primaryEmailAddress", ""))
    aliases = frozenset(
        str(entry["mailId"])
        for entry in user.get("emailAddress") or []
        if isinstance(entry, dict)
        and entry.get("mailId")
        and _flag(entry.get("isAlias"))
        and str(entry["mailId"]).lower() != address.lower()
    )
    return Mailbox(
        address=address,
        id=str(user.get("zuid", "")),
        account_id=str(user.get("accountId", "")),
        display_name=str(user.get("displayName", "")),
        aliases=aliases,
        enabled=_enabled(user),
        administrator=str(user.get("role", "")).lower() in _ADMIN_ROLES,
    )


def _parse_users(document: Any) -> list[dict[str, Any]]:
    """`GET .../accounts`: one page of users."""
    data = _data(document)
    if isinstance(data, dict):  # one user, as the reference's sample shows it
        data = [data]
    if not isinstance(data, list):
        raise ZohoError("Zoho's list of users has no data")
    return [user for user in data if isinstance(user, dict)]


#: Pairs of (used, total) count fields `.../storage` might hold. The reference's sample
#: holds none (only `userList`), so these are unconfirmed and a miss answers None.
_LICENSE_FIELDS = (
    ("usedLicense", "totalLicense"),
    ("usedLicenses", "totalLicenses"),
    ("usedUserCount", "totalUserCount"),
)


def _parse_licenses(document: Any) -> Licenses | None:
    """`GET .../storage`: the seats, when exactly one known pair of counts is there."""
    data = _data(document)
    if not isinstance(data, dict):
        return None
    found = [
        Licenses(data[used], data[total])
        for used, total in _LICENSE_FIELDS
        if type(data.get(used)) is int and type(data.get(total)) is int
    ]
    return found[0] if len(found) == 1 else None


def _parse_check(document: Any, field: str) -> bool:
    """A verify call's verdict: `data.<field>` (`mxstatus`, `spfstatus`, `dkimstatus`), else
    `data.status` (ownership). `data.status: false` is a failed check whatever else is there."""
    data = _data(document)
    if not isinstance(data, dict):
        return False
    if data.get("status") is False:
        return False
    if field in data:
        return _flag(data[field])
    return _flag(data.get("status"))


def _error_parts(document: Any) -> tuple[str, str]:
    """Zoho's `status.description` and `data.moreInfo`, the only parts quoted in a message."""
    if not isinstance(document, dict):
        return "", ""
    status = document.get("status")
    description = status.get("description", "") if isinstance(status, dict) else ""
    data = document.get("data")
    more = data.get("moreInfo", "") if isinstance(data, dict) else ""
    return str(description or ""), str(more or "")


def _body_code(document: Any) -> int | None:
    status = document.get("status") if isinstance(document, dict) else None
    code = status.get("code") if isinstance(status, dict) else None
    return code if type(code) is int else None


def _body_failed(document: Any, data_status: bool = True) -> bool:
    """A failure Zoho reports inside a 2xx: `status.code` of 400 or more, or, unless
    `data_status` is False, `data.status: false`. A created user's `data` is the user,
    whose own `status` is its state, not the call's."""
    code = _body_code(document)
    if code is not None and code >= 400:
        return True
    if not data_status:
        return False
    data = _data(document)
    return isinstance(data, dict) and data.get("status") is False


def _throttled(document: Any) -> bool:
    text = " ".join(_error_parts(document)).lower()
    return "too many requests" in text or "access denied" in text


def _already_exists(document: Any) -> bool:
    return any("already exists" in part.lower() for part in _error_parts(document))


def _already_verified(document: Any) -> bool:
    """Zoho refuses to verify what it has already verified, with a 400 that says so."""
    return any("already verified" in part.lower() for part in _error_parts(document))


def _not_found(document: Any) -> bool:
    text = " ".join(_error_parts(document)).lower()
    return any(
        words in text for words in ("not exist", "not found", "invalid domain", "not associated")
    )


class Zoho:
    """Implements `Provider` for one Zoho organization."""

    capabilities = ZOHO_CAPABILITIES

    def __init__(
        self,
        settings: ZohoSettings,
        credential: Credential,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        throttle_retries: int = 0,
    ) -> None:
        self._datacenter = _datacenter(settings.datacenter)
        self._organization = settings.organization_id
        self._credential = credential
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._throttle_retries = throttle_retries
        self._token: str | None = None
        self._last: float | None = None
        #: Every value to mask: the credential's secrets, and the access token once minted.
        self.secrets: list[str] = secret_values(credential)

    # --- requests -----------------------------------------------------------------------------

    def _send(self, request: Request, action: str) -> Response:
        """Send `request` at least `REQUEST_GAP_SECONDS` after the previous one."""
        if self._last is not None:
            wait = self._last + REQUEST_GAP_SECONDS - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()
        try:
            return self._transport(request)
        except _UNREACHABLE as exc:
            raise ZohoError(f"could not reach Zoho to {action} ({type(exc).__name__})") from None

    def _access_token(self) -> str:
        if self._token is not None:
            return self._token
        body = _form(
            {
                "grant_type": "refresh_token",
                "client_id": self._credential.client_id,
                "client_secret": self._credential.client_secret,
                "refresh_token": self._credential.refresh_token,
            }
        )
        request = Request(
            "POST", f"{self._datacenter.accounts}/oauth/v2/token", _FORM_HEADERS, body
        )
        attempt = 0
        while True:
            response = self._send(request, "mint an access token")
            try:
                document = _token_answer(response, "the refresh token", self.secrets, _REVOKED)
                break
            except ZohoThrottled:
                if attempt >= self._throttle_retries:
                    raise
                attempt += 1
                self._sleep(THROTTLE_WAIT_SECONDS)
        token = document.get("access_token")
        if not isinstance(token, str) or not token:
            raise ZohoError("Zoho's answer to the refresh token held no access token")
        self._token = token
        self.secrets.append(token)
        return token

    def _call(
        self,
        method: str,
        path: str,
        action: str,
        body: Mapping[str, Any] | None = None,
        *,
        host: str | None = None,
        query: Mapping[str, str] | None = None,
    ) -> tuple[int, Any]:
        """The status and JSON of an API call; a failure other than a throttle is the caller's."""
        token = self._access_token()
        url = f"{host or self._datacenter.api}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"
        headers = {"Authorization": f"Zoho-oauthtoken {token}", "Accept": "application/json"}
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()
        response = self._send(Request(method, url, headers, payload), action)
        document = _json(response)
        failed = not _ok_status(response.status) or _body_failed(document)
        if response.status == 429 or (failed and _throttled(document)):
            raise ZohoThrottled(f"Zoho is limiting requests ({action}); wait a minute and re-run")
        return response.status, document

    def _fail(self, status: int, document: Any, action: str) -> ZohoError:
        description, more = _error_parts(document)
        code = _body_code(document)
        if _ok_status(status) and code is not None:
            status = code  # a failure reported inside a 2xx
        message = f"Zoho answered {status} to {action}"
        if description:
            message += f": {description}"
        if more:
            message += f" ({more})"
        if status == 401:
            message += f"; {_REVOKED}"
        return ZohoError(_redact(message, self.secrets))

    def _ok(
        self,
        method: str,
        path: str,
        action: str,
        body: Mapping[str, Any] | None = None,
        *,
        check_body: bool = True,
        **kw: Any,
    ) -> Any:
        """The JSON of a call that succeeded. Any status outside 2xx (a redirect included) is a
        failure, and so, unless `check_body` is False (the verify calls), is one in the body."""
        status, document = self._call(method, path, action, body, **kw)
        if not _ok_status(status) or (check_body and _body_failed(document)):
            raise self._fail(status, document, action)
        return document

    @property
    def _org(self) -> str:
        return f"/api/organization/{self._organization}"

    # --- reads --------------------------------------------------------------------------------

    def domain(self, name: str) -> DomainState | None:
        action = f"read the domain {name}"
        status, document = self._call("GET", f"{self._org}/domains/{name}", action)
        failed = not _ok_status(status) or _body_failed(document)
        if failed and (status == 404 or _body_code(document) == 404 or _not_found(document)):
            return None
        if failed:
            raise self._fail(status, document, action)
        return _parse_domain(name, document)

    def mailboxes(self, domain: str) -> list[Mailbox]:
        suffix = f"@{domain.lower()}"
        found: list[Mailbox] = []
        seen: set[str] = set()
        start = 0
        # Until an empty page, moving on by what each page held: a limit Zoho caps
        # silently below PAGE_SIZE still lists everyone.
        while True:
            document = self._ok(
                "GET",
                f"{self._org}/accounts",
                "list the users",
                query={"start": str(start), "limit": str(PAGE_SIZE)},
            )
            page = [_parse_user(user) for user in _parse_users(document)]
            if not page:
                return found
            ids = {mailbox.id for mailbox in page}
            if ids <= seen:
                raise ZohoError(f"Zoho listed the same users again from {start}; re-run the job")
            seen |= ids
            found.extend(m for m in page if m.address.lower().endswith(suffix))
            start += len(page)

    def licenses(self) -> Licenses | None:
        return _parse_licenses(self._ok("GET", f"{self._org}/storage", "read the licenses"))

    # --- mailboxes ----------------------------------------------------------------------------

    def _write(
        self,
        path: str,
        action: str,
        body: Mapping[str, Any],
        method: str = "PUT",
        data_status: bool = True,
    ) -> Any:
        status, document = self._call(method, path, action, body)
        failed = not _ok_status(status) or _body_failed(document, data_status)
        if failed and _already_exists(document):
            raise AlreadyDone(_redact(f"{action}: Zoho says it already exists", self.secrets))
        if failed:
            raise self._fail(status, document, action)
        return document

    def create_mailbox(self, address: str, display_name: str, password: str) -> Mailbox:
        body = {
            "primaryEmailAddress": address,
            "password": password,
            "displayName": display_name,
            "role": "member",
            "oneTimePassword": True,
        }
        self.secrets.append(password)
        try:
            document = self._write(
                f"{self._org}/accounts", f"create {address}", body, "POST", data_status=False
            )
        finally:
            self.secrets.remove(password)
        data = _data(document)
        if not isinstance(data, dict):
            raise ZohoError(f"Zoho's answer to create {address} has no user")
        return _parse_user(data)

    def set_display_name(self, mailbox: Mailbox, display_name: str) -> None:
        self._ok(
            "PUT",
            f"{self._org}/accounts/{mailbox.account_id}",
            f"rename {mailbox.address}",
            {"zuid": mailbox.id, "mode": "updateDisplayName", "displayName": display_name},
        )

    def add_alias(self, mailbox: Mailbox, address: str) -> None:
        self._write(
            f"{self._org}/accounts/{mailbox.id}",
            f"add the alias {address} to {mailbox.address}",
            {"zuid": mailbox.id, "mode": "addEmailAlias", "emailAlias": [address]},
        )

    def remove_alias(self, mailbox: Mailbox, address: str) -> None:
        # Zoho's own spelling of the alias, which the reconcile passes lowercased.
        spelled = next((a for a in mailbox.aliases if a.lower() == address.lower()), address)
        self._ok(
            "PUT",
            f"{self._org}/accounts/{mailbox.id}",
            f"remove the alias {spelled} from {mailbox.address}",
            {"zuid": mailbox.id, "mode": "deleteEmailAlias", "emailAlias": [spelled]},
        )

    def disable(self, mailbox: Mailbox) -> None:
        # Zoho can strip a disabled user's forwarding, groups and aliases, and enabling
        # doesn't restore them: always kept.
        self._ok(
            "PUT",
            f"{self._org}/accounts/{mailbox.account_id}",
            f"disable {mailbox.address}",
            {
                "zuid": mailbox.id,
                "mode": "disableUser",
                "blockIncoming": True,
                "removeMailforward": False,
                "removeGroupMembership": False,
                "removeAlias": False,
            },
        )

    def enable(self, mailbox: Mailbox) -> None:
        self._ok(
            "PUT",
            f"{self._org}/accounts/{mailbox.account_id}",
            f"enable {mailbox.address}",
            {"zuid": mailbox.id, "mode": "enableUser", "unblockIncoming": True},
        )

    # --- the domain ---------------------------------------------------------------------------

    def _domain_mode(self, domain: str, mode: str, action: str, **extra: str) -> Any:
        """A domain `mode` that changes something: any failure is an error."""
        return self._ok("PUT", f"{self._org}/domains/{domain}", action, {"mode": mode, **extra})

    def _verify(self, domain: str, mode: str, action: str, field: str, **extra: str) -> bool:
        """A verify `mode`: its failed check is its answer (False), and Zoho's refusal to
        verify what it already has ("already verified", a 400) is a check that passed."""
        status, document = self._call(
            "PUT", f"{self._org}/domains/{domain}", action, {"mode": mode, **extra}
        )
        if _already_verified(document):
            return True
        if not _ok_status(status):
            raise self._fail(status, document, action)
        return _parse_check(document, field)

    def verify_ownership(self, domain: str) -> bool:
        return self._verify(domain, "verifyDomainByTXT", f"verify {domain}", "verificationStatus")

    def enable_hosting(self, domain: str) -> None:
        self._domain_mode(domain, "enableMailHosting", f"enable mail hosting for {domain}")

    def verify_mx(self, domain: str) -> bool:
        return self._verify(domain, "verifyMxRecord", f"verify the MX of {domain}", "mxstatus")

    def verify_spf(self, domain: str) -> bool:
        # The reference's text says `verifySpfRecord` and its sample `VerifySpfRecord`; Zoho
        # answers the first with "Invalid mode" (2026-11-30).
        return self._verify(domain, "VerifySpfRecord", f"verify the SPF of {domain}", "spfstatus")

    def verify_dkim(self, domain: str, selector: DkimSelector) -> bool:
        return self._verify(
            domain,
            "verifyDkimKey",
            f"verify the DKIM selector {selector.selector} of {domain}",
            "dkimstatus",
            dkimId=selector.id,
        )

    def make_dkim_default(self, domain: str, selector: DkimSelector) -> None:
        self._domain_mode(
            domain,
            "makeDkimDefault",
            f"make the DKIM selector {selector.selector} of {domain} the default",
            dkimId=selector.id,
        )
