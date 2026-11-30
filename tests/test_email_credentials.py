"""The email credentials: one SSM SecureString of JSON for each kind."""

from __future__ import annotations

import json

import boto3
import pytest
from moto import mock_aws

from jaws.email.credentials import (
    KINDS,
    SCOPES,
    Credential,
    check_scopes,
    load,
    parameter,
    secret_values,
    store,
)
from jaws.errors import PreflightError

PARAMETER = "/example/email/credentials/write"
CLIENT_SECRET = "client-secret-sentinel"
REFRESH_TOKEN = "refresh-token-sentinel"
CREDENTIAL = Credential("1000.CLIENTID", CLIENT_SECRET, REFRESH_TOKEN, SCOPES["write"])


def test_kinds_and_parameters() -> None:
    assert KINDS == ("read", "write")
    assert parameter("example", "read") == "/example/email/credentials/read"
    assert parameter("example", "write") == PARAMETER
    with pytest.raises(ValueError, match="kind"):
        parameter("example", "admin")


def test_the_scopes() -> None:
    assert SCOPES["read"] == (
        "ZohoMail.organization.accounts.READ",
        "ZohoMail.organization.domains.READ",
        "ZohoMail.organization.subscriptions.READ",
    )
    assert SCOPES["write"] == (
        *SCOPES["read"],
        "ZohoMail.organization.accounts.CREATE",
        "ZohoMail.organization.accounts.UPDATE",
        "ZohoMail.organization.domains.UPDATE",
    )


@mock_aws
def test_store_and_load_round_trip() -> None:
    ssm = boto3.client("ssm", region_name="us-east-1")
    store(ssm, PARAMETER, CREDENTIAL)
    stored = ssm.get_parameter(Name=PARAMETER, WithDecryption=True)["Parameter"]
    assert stored["Type"] == "SecureString"
    assert "\n" not in stored["Value"]
    assert json.loads(stored["Value"])["scopes"] == list(SCOPES["write"])
    assert load(ssm, PARAMETER) == CREDENTIAL
    store(ssm, PARAMETER, Credential("id", "secret", "token", None))
    assert load(ssm, PARAMETER).scopes is None


@mock_aws
def test_a_missing_credential_is_preflight() -> None:
    ssm = boto3.client("ssm", region_name="us-east-1")
    with pytest.raises(PreflightError, match="does not exist") as caught:
        load(ssm, PARAMETER)
    assert PARAMETER in str(caught.value)


@pytest.mark.parametrize(
    ("value", "words"),
    [
        (" ", "empty"),
        ('{"client_id": "id",\n"client_secret": "' + CLIENT_SECRET + '"}', "several lines"),
        ("not json " + CLIENT_SECRET, "isn't JSON"),
        (json.dumps([CLIENT_SECRET]), "isn't a JSON object"),
        (
            json.dumps({"client_id": "id", "client_secret": CLIENT_SECRET, "scopes": None}),
            "has no refresh_token",
        ),
        (
            json.dumps(
                {
                    "client_id": "id",
                    "client_secret": CLIENT_SECRET,
                    "refresh_token": REFRESH_TOKEN,
                }
            ),
            "has no scopes",
        ),
        (
            json.dumps(
                {
                    "client_id": "id",
                    "client_secret": "",
                    "refresh_token": REFRESH_TOKEN,
                    "scopes": None,
                }
            ),
            "client_secret",
        ),
        (
            json.dumps(
                {
                    "client_id": "id",
                    "client_secret": CLIENT_SECRET,
                    "refresh_token": REFRESH_TOKEN,
                    "scopes": "ZohoMail.organization.accounts.READ",
                }
            ),
            "scopes",
        ),
    ],
)
@mock_aws
def test_a_bad_credential_is_preflight_without_a_value(value: str, words: str) -> None:
    ssm = boto3.client("ssm", region_name="us-east-1")
    ssm.put_parameter(Name=PARAMETER, Value=value, Type="SecureString")
    with pytest.raises(PreflightError, match=words) as caught:
        load(ssm, PARAMETER)
    message = str(caught.value)
    assert CLIENT_SECRET not in message and REFRESH_TOKEN not in message
    assert PARAMETER in message


@mock_aws
def test_one_trailing_line_break_is_dropped() -> None:
    ssm = boto3.client("ssm", region_name="us-east-1")
    store(ssm, PARAMETER, CREDENTIAL)
    value = ssm.get_parameter(Name=PARAMETER, WithDecryption=True)["Parameter"]["Value"]
    ssm.put_parameter(Name=PARAMETER, Value=value + "\n", Type="SecureString", Overwrite=True)
    assert load(ssm, PARAMETER) == CREDENTIAL


def test_repr_hides_the_secrets() -> None:
    text = repr(CREDENTIAL)
    assert "1000.CLIENTID" in text
    assert CLIENT_SECRET not in text and REFRESH_TOKEN not in text
    assert str(CREDENTIAL) == text


def test_secret_values() -> None:
    assert secret_values(CREDENTIAL) == [CLIENT_SECRET, REFRESH_TOKEN]


def test_the_exact_scopes_pass() -> None:
    assert check_scopes("read", SCOPES["read"]) == []
    assert check_scopes("write", SCOPES["write"]) == []
    assert check_scopes("write", None) == []


@pytest.mark.parametrize(
    ("extra", "words"),
    [
        ("ZohoMail.organization.accounts.DELETE", "can delete"),
        ("ZohoMail.organization.domains.ALL", "every verb"),
        ("ZohoMail.messages.READ", "isn't one the write credential needs"),
    ],
)
def test_write_refuses_more_than_it_needs(extra: str, words: str) -> None:
    problems = check_scopes("write", (*SCOPES["write"], extra))
    assert len(problems) == 1
    assert extra in problems[0] and words in problems[0]


def test_read_refuses_a_write_scope_and_a_missing_one() -> None:
    granted = (*SCOPES["read"][:2], "ZohoMail.organization.accounts.UPDATE")
    problems = check_scopes("read", granted)
    assert any("accounts.UPDATE isn't one" in p for p in problems)
    assert any("subscriptions.READ is missing" in p for p in problems)
    assert len(problems) == 2
