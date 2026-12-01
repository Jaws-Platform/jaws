"""The Zoho adapter against recorded responses, through a scripted transport."""

from __future__ import annotations

import copy
import http.client
import http.server
import json
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest

from jaws.email.credentials import Credential
from jaws.email.http import Request, Response, urllib_transport
from jaws.email.provider import AlreadyDone, DkimSelector, Licenses, Mailbox, Provider
from jaws.email.zoho import Zoho, ZohoError, ZohoThrottled, exchange_code
from jaws.settings import ZohoSettings

FIXTURES = Path(__file__).parent / "fixtures" / "zoho"
ORG = "100000002"
API = f"https://mail.zoho.com/api/organization/{ORG}"
TOKEN_URL = "https://accounts.zoho.com/oauth/v2/token"
CLIENT_SECRET = "client-secret-sentinel"
REFRESH_TOKEN = "refresh-token-sentinel"
ACCESS_TOKEN = "1000.access-token-sample"
SETTINGS = ZohoSettings(
    datacenter="us",
    organization_id=ORG,
    verification="zoho-verification=zb94873515.zmverify.zoho.com",
)
CREDENTIAL = Credential("1000.CLIENTID", CLIENT_SECRET, REFRESH_TOKEN, None)


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text())


class Clock:
    """A clock that only moves when the adapter sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class Scripted:
    """Answers each request with the next scripted response and records it."""

    def __init__(self, clock: Clock, *answers: tuple[int, Any]) -> None:
        self.clock = clock
        self.answers = list(answers)
        self.requests: list[Request] = []
        self.times: list[float] = []

    def __call__(self, request: Request) -> Response:
        self.requests.append(request)
        self.times.append(self.clock.now)
        status, body = self.answers.pop(0)
        if isinstance(body, str):
            body = fixture(body)
        return Response(status, json.dumps(body).encode())

    def json(self, index: int) -> Any:
        body = self.requests[index].body
        assert body is not None
        return json.loads(body)

    def form(self, index: int) -> dict[str, str]:
        body = self.requests[index].body
        assert body is not None
        return dict(urllib.parse.parse_qsl(body.decode()))


TOKEN = (200, "token")


def zoho(*answers: tuple[int, Any], retries: int = 0) -> tuple[Zoho, Scripted, Clock]:
    clock = Clock()
    transport = Scripted(clock, TOKEN, *answers)
    adapter = Zoho(SETTINGS, CREDENTIAL, transport, clock.sleep, clock, throttle_retries=retries)
    return adapter, transport, clock


def mailbox(**over: Any) -> Mailbox:
    values: dict[str, Any] = {
        "address": "agent@example.com",
        "id": "100000012",
        "account_id": "100000022",
        "display_name": "Example Agent",
        "aliases": frozenset({"Hello@Example.com"}),
        "enabled": True,
        "administrator": False,
    }
    values.update(over)
    return Mailbox(**values)


def test_zoho_is_a_provider() -> None:
    adapter: Provider = zoho()[0]
    assert adapter.capabilities.max_aliases == 29


# --- the token -----------------------------------------------------------------------------


def test_one_refresh_for_every_call() -> None:
    adapter, transport, _ = zoho((200, "domain"), (200, "storage"), (200, "domain"))
    adapter.domain("example.com")
    adapter.licenses()
    adapter.domain("example.com")
    token_requests = [r for r in transport.requests if r.url == TOKEN_URL]
    assert len(token_requests) == 1
    first = transport.requests[0]
    assert first.method == "POST"
    assert transport.form(0) == {
        "grant_type": "refresh_token",
        "client_id": "1000.CLIENTID",
        "client_secret": CLIENT_SECRET,
        "refresh_token": REFRESH_TOKEN,
    }
    assert "?" not in first.url
    for request in transport.requests[1:]:
        assert request.headers["Authorization"] == f"Zoho-oauthtoken {ACCESS_TOKEN}"
    assert ACCESS_TOKEN in adapter.secrets
    assert CLIENT_SECRET in adapter.secrets and REFRESH_TOKEN in adapter.secrets


def test_a_throttled_token_says_rerun_when_not_retrying() -> None:
    clock = Clock()
    transport = Scripted(clock, (200, "token-throttled"))
    adapter = Zoho(SETTINGS, CREDENTIAL, transport, clock.sleep, clock)
    with pytest.raises(ZohoThrottled, match="re-run"):
        adapter.domain("example.com")
    assert len(transport.requests) == 1


def test_a_throttled_token_is_retried_60_seconds_apart() -> None:
    clock = Clock()
    transport = Scripted(
        clock,
        (200, "token-throttled"),
        (200, {"error": "You have made too many requests"}),
        TOKEN,
        (200, "domain"),
    )
    adapter = Zoho(SETTINGS, CREDENTIAL, transport, clock.sleep, clock, throttle_retries=3)
    assert adapter.domain("example.com") is not None
    assert clock.sleeps[:2] == [60.0, 60.0]
    assert transport.times[1] - transport.times[0] >= 60
    assert transport.times[2] - transport.times[1] >= 60


def test_retries_run_out() -> None:
    clock = Clock()
    transport = Scripted(clock, *[(200, "token-throttled")] * 4)
    adapter = Zoho(SETTINGS, CREDENTIAL, transport, clock.sleep, clock, throttle_retries=3)
    with pytest.raises(ZohoThrottled):
        adapter.domain("example.com")
    assert len(transport.requests) == 4


def test_a_refused_token_names_the_error_only() -> None:
    clock = Clock()
    transport = Scripted(clock, (200, {"error": "invalid_client"}))
    adapter = Zoho(SETTINGS, CREDENTIAL, transport, clock.sleep, clock)
    with pytest.raises(ZohoError) as caught:
        adapter.domain("example.com")
    message = str(caught.value)
    assert "invalid_client" in message and "credentials set" in message
    assert CLIENT_SECRET not in message and REFRESH_TOKEN not in message


def test_requests_are_paced() -> None:
    adapter, transport, _ = zoho((200, "domain"), (200, "storage"), (200, "verify-ok"))
    adapter.domain("example.com")
    adapter.licenses()
    adapter.verify_ownership("example.com")
    gaps = [b - a for a, b in zip(transport.times, transport.times[1:], strict=False)]
    assert len(gaps) == 3
    assert all(gap >= 2.1 - 1e-9 for gap in gaps)


def test_a_throttled_api_call_says_rerun() -> None:
    adapter, _, _ = zoho((429, {}))
    with pytest.raises(ZohoThrottled, match="re-run"):
        adapter.licenses()


def test_an_unreachable_zoho_is_a_zoho_error() -> None:
    clock = Clock()

    def refuse(request: Request) -> Response:
        raise OSError("down")

    adapter = Zoho(SETTINGS, CREDENTIAL, refuse, clock.sleep, clock)
    with pytest.raises(ZohoError, match="could not reach"):
        adapter.licenses()


# --- reads ---------------------------------------------------------------------------------


def test_domain_maps_a_verified_domain() -> None:
    adapter, transport, _ = zoho((200, "domain"))
    state = adapter.domain("example.com")
    assert transport.requests[1].method == "GET"
    assert transport.requests[1].url == f"{API}/domains/example.com"
    assert state is not None
    assert state.name == "example.com"
    assert state.verification == "zoho-verification=zb94873515.zmverify.zoho.com"
    assert state.ownership_verified and state.hosting_enabled
    assert state.mx_verified and state.spf_verified
    assert state.dkim == (
        DkimSelector(
            "900000001", "mail1", "v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8A", True, True
        ),
    )


def test_domain_reads_a_string_mxstatus() -> None:
    adapter, _, _ = zoho((200, "domain-fresh"))
    state = adapter.domain("example.com")
    assert state is not None
    assert not state.mx_verified  # "expired"
    assert not state.ownership_verified and not state.hosting_enabled
    assert not state.spf_verified
    assert state.dkim[0].verified is False and state.dkim[0].default is False


@pytest.mark.parametrize("value", ["true", "True", "verified"])
def test_a_true_mxstatus_string_is_verified(value: str) -> None:
    domain = fixture("domain-fresh")
    domain["data"]["mxstatus"] = value
    adapter, _, _ = zoho((200, domain))
    state = adapter.domain("example.com")
    assert state is not None and state.mx_verified


def test_an_unknown_domain_is_none() -> None:
    adapter, _, _ = zoho((404, "domain-unknown"))
    assert adapter.domain("example.net") is None
    adapter, _, _ = zoho((400, "domain-unknown"))
    assert adapter.domain("example.net") is None


def test_mailboxes_keep_the_domain_and_map_aliases_roles_and_state() -> None:
    adapter, transport, _ = zoho((200, "users"), (200, EMPTY))
    found = {m.address: m for m in adapter.mailboxes("example.com")}
    assert transport.requests[1].url == f"{API}/accounts?start=0&limit=50"
    assert set(found) == {"admin@example.com", "agent@example.com"}
    admin = found["admin@example.com"]
    assert admin.id == "100000011" and admin.account_id == "100000021"
    assert admin.display_name == "Example Admin"
    assert admin.aliases == frozenset({"Support@example.com"})
    assert admin.administrator and admin.enabled
    agent = found["agent@example.com"]
    # The primary address listed again with `isAlias` is no alias.
    assert agent.aliases == frozenset({"hello@example.com"})
    assert not agent.administrator and not agent.enabled


def _page(count: int, offset: int) -> dict[str, Any]:
    template = fixture("users")["data"][1]
    users = []
    for n in range(count):
        user = copy.deepcopy(template)
        local = f"user{offset + n}"
        user["primaryEmailAddress"] = f"{local}@example.com"
        user["emailAddress"] = [{"mailId": f"{local}@example.com", "isAlias": False}]
        user["zuid"] = 200000000 + offset + n
        users.append(user)
    return {"status": {"code": 200, "description": "success"}, "data": users}


EMPTY = {"status": {"code": 200, "description": "success"}, "data": []}


def test_mailboxes_page_until_an_empty_page() -> None:
    adapter, transport, _ = zoho(
        (200, _page(50, 0)), (200, _page(50, 50)), (200, _page(7, 100)), (200, EMPTY)
    )
    found = adapter.mailboxes("example.com")
    assert len(found) == 107
    urls = [r.url for r in transport.requests[1:]]
    assert urls == [
        f"{API}/accounts?start=0&limit=50",
        f"{API}/accounts?start=50&limit=50",
        f"{API}/accounts?start=100&limit=50",
        f"{API}/accounts?start=107&limit=50",
    ]


def test_a_silently_capped_limit_still_lists_everyone() -> None:
    adapter, transport, _ = zoho(
        (200, _page(10, 0)), (200, _page(10, 10)), (200, _page(3, 20)), (200, EMPTY)
    )
    assert len(adapter.mailboxes("example.com")) == 23
    starts = [urllib.parse.parse_qs(r.url.split("?")[1])["start"] for r in transport.requests[1:]]
    assert starts == [["0"], ["10"], ["20"], ["23"]]


def test_a_page_listed_again_stops_the_listing() -> None:
    adapter, _, _ = zoho((200, _page(10, 0)), (200, _page(10, 0)))
    with pytest.raises(ZohoError, match="same users"):
        adapter.mailboxes("example.com")


@pytest.mark.parametrize(
    ("fields", "enabled"),
    [
        ({}, True),
        ({"mailboxStatus": "disabled"}, False),
        ({"mailboxStatus": "enabled"}, True),
        ({"status": False}, False),
        ({"enabled": False, "status": True}, False),
    ],
)
def test_the_enabled_state(fields: dict[str, Any], enabled: bool) -> None:
    user = fixture("users")["data"][0]
    for key in ("enabled", "status", "mailboxStatus"):
        user.pop(key)
    user.update(fields)
    adapter, _, _ = zoho((200, {"status": {"code": 200}, "data": [user]}), (200, EMPTY))
    assert adapter.mailboxes("example.com")[0].enabled is enabled


def test_licenses_are_none_without_counts() -> None:
    adapter, transport, _ = zoho((200, "storage"))
    assert adapter.licenses() is None
    assert transport.requests[1].url == f"{API}/storage"


def test_licenses_read_one_pair_of_counts() -> None:
    adapter, _, _ = zoho((200, {"data": {"usedLicense": 2, "totalLicense": 3}}))
    assert adapter.licenses() == Licenses(2, 3)
    adapter, _, _ = zoho(
        (
            200,
            {"data": {"usedLicense": 2, "totalLicense": 3, "usedLicenses": 1, "totalLicenses": 5}},
        )
    )
    assert adapter.licenses() is None


# --- writes --------------------------------------------------------------------------------


def test_create_mailbox() -> None:
    adapter, transport, _ = zoho((201, "user-created"))
    created = adapter.create_mailbox("new@example.com", "New Person", "pa55-word!")
    request = transport.requests[1]
    assert (request.method, request.url) == ("POST", f"{API}/accounts")
    assert request.headers["Content-Type"] == "application/json"
    assert transport.json(1) == {
        "primaryEmailAddress": "new@example.com",
        "password": "pa55-word!",
        "displayName": "New Person",
        "role": "member",
        "oneTimePassword": True,
    }
    assert created.address == "new@example.com"
    assert created.id == "100000014" and created.account_id == "100000024"
    assert created.aliases == frozenset()
    assert "pa55-word!" not in adapter.secrets


def test_create_mailbox_that_exists_is_already_done() -> None:
    adapter, _, _ = zoho((500, "error-already-exists"))
    with pytest.raises(AlreadyDone):
        adapter.create_mailbox("new@example.com", "New Person", "pa55-word!")


def test_add_alias() -> None:
    adapter, transport, _ = zoho((200, "alias-added"))
    adapter.add_alias(mailbox(), "hello@example.com")
    request = transport.requests[1]
    assert (request.method, request.url) == ("PUT", f"{API}/accounts/100000012")
    assert transport.json(1) == {
        "zuid": "100000012",
        "mode": "addEmailAlias",
        "emailAlias": ["hello@example.com"],
    }


def test_add_alias_that_exists_is_already_done() -> None:
    adapter, _, _ = zoho((400, "error-already-exists"))
    with pytest.raises(AlreadyDone):
        adapter.add_alias(mailbox(), "hello@example.com")


def test_remove_alias_sends_zohos_spelling() -> None:
    adapter, transport, _ = zoho((200, "success"))
    adapter.remove_alias(mailbox(), "hello@example.com")
    request = transport.requests[1]
    assert (request.method, request.url) == ("PUT", f"{API}/accounts/100000012")
    assert transport.json(1) == {
        "zuid": "100000012",
        "mode": "deleteEmailAlias",
        "emailAlias": ["Hello@Example.com"],
    }


def test_set_display_name() -> None:
    adapter, transport, _ = zoho((200, "success"))
    adapter.set_display_name(mailbox(), "Agent Two")
    request = transport.requests[1]
    assert (request.method, request.url) == ("PUT", f"{API}/accounts/100000022")
    assert transport.json(1) == {
        "zuid": "100000012",
        "mode": "updateDisplayName",
        "displayName": "Agent Two",
    }


def test_disable_keeps_everything() -> None:
    adapter, transport, _ = zoho((200, "success"))
    adapter.disable(mailbox())
    request = transport.requests[1]
    assert (request.method, request.url) == ("PUT", f"{API}/accounts/100000022")
    assert transport.json(1) == {
        "zuid": "100000012",
        "mode": "disableUser",
        "blockIncoming": True,
        "removeMailforward": False,
        "removeGroupMembership": False,
        "removeAlias": False,
    }


def test_enable() -> None:
    adapter, transport, _ = zoho((200, "success"))
    adapter.enable(mailbox())
    request = transport.requests[1]
    assert (request.method, request.url) == ("PUT", f"{API}/accounts/100000022")
    assert transport.json(1) == {"zuid": "100000012", "mode": "enableUser", "unblockIncoming": True}


SELECTOR = DkimSelector("900000001", "mail1", "v=DKIM1; p=x", False, False)


@pytest.mark.parametrize(
    ("call", "answer", "body", "result"),
    [
        (
            lambda z: z.verify_ownership("example.com"),
            "verify-ok",
            {"mode": "verifyDomainByTXT"},
            True,
        ),
        (lambda z: z.enable_hosting("example.com"), "success", {"mode": "enableMailHosting"}, None),
        (lambda z: z.verify_mx("example.com"), "verify-mx", {"mode": "verifyMxRecord"}, True),
        (
            lambda z: z.verify_spf("example.com"),
            "verify-spf-failed",
            {"mode": "VerifySpfRecord"},
            False,
        ),
        (
            lambda z: z.verify_dkim("example.com", SELECTOR),
            "verify-dkim",
            {"mode": "verifyDkimKey", "dkimId": "900000001"},
            True,
        ),
        (
            lambda z: z.make_dkim_default("example.com", SELECTOR),
            "success",
            {"mode": "makeDkimDefault", "dkimId": "900000001"},
            None,
        ),
    ],
)
def test_domain_modes(call: Any, answer: str, body: dict[str, str], result: bool | None) -> None:
    adapter, transport, _ = zoho((200, answer))
    assert call(adapter) is result
    request = transport.requests[1]
    assert (request.method, request.url) == ("PUT", f"{API}/domains/example.com")
    assert transport.json(1) == body


# --- errors --------------------------------------------------------------------------------


def test_a_failed_verification_in_a_200_is_false() -> None:
    adapter, _, _ = zoho((200, "verify-failed"))
    assert adapter.verify_ownership("example.com") is False
    failed_mx = {"status": {"code": 200}, "data": {"status": False, "mxstatus": True}}
    adapter, _, _ = zoho((200, failed_mx))
    assert adapter.verify_mx("example.com") is False


def test_a_4xx_names_the_status_and_more_info() -> None:
    adapter, _, _ = zoho((400, "error-invalid"))
    with pytest.raises(ZohoError) as caught:
        adapter.verify_mx("example.com")
    message = str(caught.value)
    assert "400" in message and "Invalid Input" in message and "PLANTED" in message
    assert not isinstance(caught.value, AlreadyDone)


def test_an_echoed_secret_never_reaches_the_message() -> None:
    echoed = fixture("error-invalid")
    echoed["data"]["moreInfo"] = (
        f"bad request: Zoho-oauthtoken {ACCESS_TOKEN} client_secret={CLIENT_SECRET} "
        f"refresh_token={REFRESH_TOKEN}"
    )
    echoed["data"]["echo"] = "password=pa55-word!"
    adapter, _, _ = zoho((400, echoed))
    with pytest.raises(ZohoError) as caught:
        adapter.create_mailbox("new@example.com", "New Person", "pa55-word!")
    message = str(caught.value)
    for secret in (ACCESS_TOKEN, CLIENT_SECRET, REFRESH_TOKEN, "pa55-word!"):
        assert secret not in message
    assert "***" in message


def test_no_request_detail_in_a_message() -> None:
    adapter, _, _ = zoho((500, {"status": {"code": 500, "description": "Internal Error"}}))
    with pytest.raises(ZohoError) as caught:
        adapter.mailboxes("example.com")
    message = str(caught.value)
    assert "start=" not in message and "Authorization" not in message
    assert "500" in message


def test_a_401_says_to_set_the_credential_again() -> None:
    unauthorized = {"status": {"code": 401, "description": "Invalid OAuthToken"}}
    adapter, _, _ = zoho((401, unauthorized))
    with pytest.raises(ZohoError, match="credentials set"):
        adapter.licenses()


def test_a_body_that_isnt_json() -> None:
    clock = Clock()
    answers = iter([Response(200, json.dumps(fixture("token")).encode()), Response(502, b"<html>")])
    adapter = Zoho(SETTINGS, CREDENTIAL, lambda r: next(answers), clock.sleep, clock)
    with pytest.raises(ZohoError, match="502"):
        adapter.licenses()


# --- the code exchange ---------------------------------------------------------------------


def test_exchange_code() -> None:
    transport = Scripted(Clock(), (200, "exchange"))
    credential = exchange_code("us", "1000.CLIENTID", CLIENT_SECRET, "1000.grant-code", transport)
    request = transport.requests[0]
    assert (request.method, request.url) == ("POST", TOKEN_URL)
    assert transport.form(0) == {
        "grant_type": "authorization_code",
        "client_id": "1000.CLIENTID",
        "client_secret": CLIENT_SECRET,
        "code": "1000.grant-code",
    }
    assert credential == Credential(
        "1000.CLIENTID",
        CLIENT_SECRET,
        "1000.refresh-token-sample",
        (
            "ZohoMail.organization.accounts.READ",
            "ZohoMail.organization.domains.READ",
            "ZohoMail.organization.subscriptions.READ",
        ),
    )


def test_exchange_code_reads_comma_separated_and_absent_scopes() -> None:
    answer = fixture("exchange")
    answer["scope"] = "ZohoMail.organization.accounts.READ,ZohoMail.organization.domains.READ"
    credential = exchange_code("us", "id", CLIENT_SECRET, "code", Scripted(Clock(), (200, answer)))
    assert credential.scopes == (
        "ZohoMail.organization.accounts.READ",
        "ZohoMail.organization.domains.READ",
    )
    del answer["scope"]
    credential = exchange_code("us", "id", CLIENT_SECRET, "code", Scripted(Clock(), (200, answer)))
    assert credential.scopes is None


def test_exchange_code_errors() -> None:
    with pytest.raises(ZohoError) as caught:
        exchange_code(
            "us", "id", CLIENT_SECRET, "grant-sentinel", Scripted(Clock(), (200, "token-invalid"))
        )
    assert "invalid_code" in str(caught.value)
    assert CLIENT_SECRET not in str(caught.value)
    with pytest.raises(ZohoThrottled, match="re-run"):
        exchange_code(
            "us", "id", CLIENT_SECRET, "code", Scripted(Clock(), (200, "token-throttled"))
        )
    with pytest.raises(ZohoError, match="no refresh token"):
        exchange_code("us", "id", CLIENT_SECRET, "code", Scripted(Clock(), (200, "token")))


class _Handler(http.server.BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def _answer(self) -> None:
        type(self).seen.append(f"{self.command} {self.path}")
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b'{"status": {"code": 400}}'
        self.send_response(400)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_PUT = _answer  # noqa: N815 - the handler's names

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def local_server() -> Iterator[str]:
    """A local HTTP server: no request leaves the machine."""
    _Handler.seen.clear()
    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_urllib_transport_returns_an_error_status(local_server: str) -> None:
    answer = urllib_transport(Request("PUT", f"{local_server}/storage", {"A": "b"}, b"{}"))
    assert answer == Response(400, b'{"status": {"code": 400}}')
    assert _Handler.seen == ["PUT /storage"]


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_urllib_transport_follows_no_redirect(local_server: str, method: str) -> None:
    headers = {"Authorization": "Zoho-oauthtoken x"}
    answer = urllib_transport(Request(method, f"{local_server}/moved", headers, None))
    assert answer.status == 302
    assert _Handler.seen == [f"{method} /moved"]


def test_request_repr_hides_headers_and_body() -> None:
    text = repr(Request("PUT", f"{API}/x", {"Authorization": "Zoho-oauthtoken secret"}, b"pw"))
    assert "secret" not in text and "pw" not in text and f"{API}/x" in text


# --- fix round 1 -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call",
    [lambda z: z.licenses(), lambda z: z.enable(mailbox())],
    ids=["GET", "PUT"],
)
def test_a_redirect_is_a_failure(call: Any) -> None:
    adapter, transport, _ = zoho((302, {}))
    with pytest.raises(ZohoError, match="302"):
        call(adapter)
    assert len(transport.requests) == 2  # the token and the one call


FAILED_IN_200 = {
    "status": {"code": 400, "description": "Invalid Input"},
    "data": {"moreInfo": "Domain not verified"},
}


def test_a_failure_inside_a_200_fails_a_write() -> None:
    adapter, _, _ = zoho((200, FAILED_IN_200))
    with pytest.raises(ZohoError, match=r"400.*Invalid Input") as caught:
        adapter.enable_hosting("example.com")
    assert not isinstance(caught.value, AlreadyDone)
    adapter, _, _ = zoho((200, {"status": {"code": 200}, "data": {"status": False}}))
    with pytest.raises(ZohoError):
        adapter.add_alias(mailbox(), "hello@example.com")
    adapter, _, _ = zoho((200, FAILED_IN_200))
    with pytest.raises(ZohoError):
        adapter.make_dkim_default("example.com", SELECTOR)


def test_already_exists_inside_a_200_is_already_done() -> None:
    adapter, _, _ = zoho((200, fixture("error-already-exists")))
    with pytest.raises(AlreadyDone):
        adapter.add_alias(mailbox(), "hello@example.com")


@pytest.mark.parametrize(
    "call",
    [
        lambda z: z.verify_ownership("example.com"),
        lambda z: z.verify_mx("example.com"),
        lambda z: z.verify_spf("example.com"),
        lambda z: z.verify_dkim("example.com", SELECTOR),
    ],
)
def test_already_verified_is_verified(call: Any) -> None:
    # Zoho's live answer to verifying a domain it had already verified (2026-11-30).
    answer = {
        "status": {"code": 400, "description": "Invalid Input"},
        "data": {"moreInfo": "Domain already verified"},
    }
    adapter, _, _ = zoho((400, answer))
    assert call(adapter) is True


def test_ownership_reads_verification_status() -> None:
    answer = {
        "status": {"code": 200, "description": "success"},
        "data": {"verificationStatus": True},
    }
    adapter, _, _ = zoho((200, answer))
    assert adapter.verify_ownership("example.com") is True


def test_an_invalid_mode_is_still_an_error() -> None:
    answer = {
        "status": {"code": 400, "description": "Invalid Input"},
        "data": {"moreInfo": "Invalid mode"},
    }
    adapter, _, _ = zoho((400, answer))
    with pytest.raises(ZohoError):
        adapter.verify_spf("example.com")


def test_a_verify_keeps_answering_false_on_a_failure_inside_a_200() -> None:
    adapter, _, _ = zoho((200, {"status": {"code": 200}, "data": {"spfstatus": False}}))
    assert adapter.verify_spf("example.com") is False


@pytest.mark.parametrize(
    "answer",
    [
        (400, {"status": {"code": 400, "description": "Too Many Requests"}}),
        (403, {"status": {"code": 403}, "data": {"moreInfo": "Access Denied"}}),
        (200, {"status": {"code": 429, "description": "too many requests"}}),
    ],
)
def test_a_throttle_named_in_the_answer(answer: tuple[int, Any]) -> None:
    adapter, _, _ = zoho(answer)
    with pytest.raises(ZohoThrottled, match="re-run"):
        adapter.licenses()


def test_a_broken_token_answer_isnt_called_a_revoked_credential() -> None:
    clock = Clock()
    answers = iter([Response(502, b"<html>")])
    adapter = Zoho(SETTINGS, CREDENTIAL, lambda r: next(answers), clock.sleep, clock)
    with pytest.raises(ZohoError) as caught:
        adapter.licenses()
    assert "502" in str(caught.value) and "revoked" not in str(caught.value)


def test_a_redirected_token_request_fails() -> None:
    clock = Clock()
    transport = Scripted(clock, (302, {}))
    adapter = Zoho(SETTINGS, CREDENTIAL, transport, clock.sleep, clock)
    with pytest.raises(ZohoError, match="302"):
        adapter.licenses()
    assert len(transport.requests) == 1


def test_an_http_exception_is_a_zoho_error() -> None:
    clock = Clock()

    def broken(request: Request) -> Response:
        raise http.client.RemoteDisconnected("gone")

    adapter = Zoho(SETTINGS, CREDENTIAL, broken, clock.sleep, clock)
    with pytest.raises(ZohoError, match="could not reach"):
        adapter.licenses()
    with pytest.raises(ZohoError, match="could not reach"):
        exchange_code("us", "id", CLIENT_SECRET, "grant-sentinel", broken)


@pytest.mark.parametrize(
    "answer", [{"status": {"code": 200}}, {"status": {"code": 200}, "data": {}}, ["x"]]
)
def test_an_unexpected_domain_answer_is_an_error(answer: Any) -> None:
    adapter, _, _ = zoho((200, answer))
    with pytest.raises(ZohoError):
        adapter.domain("example.com")


# --- fix round 2 -------------------------------------------------------------------------------


@pytest.mark.parametrize("http_status", [201, 200])
def test_a_created_disabled_user_is_its_state_not_a_failure(http_status: int) -> None:
    answer = fixture("user-created")
    answer["data"]["status"] = False
    answer["data"].pop("enabled")
    answer["data"].pop("mailboxStatus")
    adapter, _, _ = zoho((http_status, answer))
    created = adapter.create_mailbox("new@example.com", "New Person", "pa55-word!")
    assert created.address == "new@example.com"
    assert created.enabled is False


def test_a_create_failure_inside_a_200_still_fails() -> None:
    adapter, _, _ = zoho((200, FAILED_IN_200))
    with pytest.raises(ZohoError, match="Invalid Input"):
        adapter.create_mailbox("new@example.com", "New Person", "pa55-word!")
    adapter, _, _ = zoho((200, fixture("error-already-exists")))
    with pytest.raises(AlreadyDone):
        adapter.create_mailbox("new@example.com", "New Person", "pa55-word!")
