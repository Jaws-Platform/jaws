"""`jaws email`: the plan and apply the hub's workflows run as the email roles, and the
owner's `status` and `credentials`. No test calls Zoho or AWS: the provider is
`tests.email_fakes.FakeProvider`, made by the one factory the commands use, and SSM is moto's."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws
from typer.testing import CliRunner

from jaws import cli
from jaws.email.credentials import SCOPES, Credential
from jaws.email.provider import DkimSelector, Licenses
from jaws.email.zoho import ZohoError
from tests.conftest import repo_config, write_config
from tests.email_fakes import FakeProvider, mailbox, verified_domain

runner = CliRunner()
ACCOUNT = "222222222222"
PLAN_ROLE = f"arn:aws:sts::{ACCOUNT}:assumed-role/jaws-email-ci-plan/run"
APPLY_ROLE = f"arn:aws:sts::{ACCOUNT}:assumed-role/jaws-email-ci-apply/run"
OWNER = f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_AdministratorAccess_0f/owner"
READ = "/jaws/email/credentials/read"
WRITE = "/jaws/email/credentials/write"
KEY = repo_config()["email"]["zoho"]["dkim"]["mail1"]
#: Planted values: none may reach an output, a log, a comment or a summary.
SECRETS = {
    "read": ("read-secret-SENTINEL-1", "read-refresh-SENTINEL-2"),
    "write": ("write-secret-SENTINEL-3", "write-refresh-SENTINEL-4"),
}
TOKEN = "access-token-SENTINEL-5"


def _as(arn: str) -> AbstractContextManager[Any]:
    return patch("jaws.aws.caller_identity", return_value=(ACCOUNT, arn))


@pytest.fixture
def hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A hub checkout: the tool configuration with its email section, no project file."""
    root = tmp_path / "hub"
    write_config(root, repo_config(), sort_keys=False)
    monkeypatch.chdir(root)
    yield root


@pytest.fixture
def outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    output, summary = tmp_path / "gh-output", tmp_path / "gh-summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return output, summary


def _store(*kinds: str) -> None:
    ssm = boto3.client("ssm", region_name="us-east-1")
    for kind in kinds:
        secret, refresh = SECRETS[kind]
        document = {
            "client_id": f"{kind}-client",
            "client_secret": secret,
            "refresh_token": refresh,
            "scopes": list(SCOPES[kind]),
        }
        ssm.put_parameter(
            Name=f"/jaws/email/credentials/{kind}",
            Value=json.dumps(document),
            Type="SecureString",
        )


def _domain(**over: Any) -> Any:
    return verified_domain(dkim=(DkimSelector("900000001", "mail1", KEY, True, True),), **over)


def _matching(**over: Any) -> FakeProvider:
    """A provider that already matches the fixture's section."""
    values: dict[str, Any] = {
        "state": _domain(),
        "mailboxes": [
            mailbox("owner", "Example Owner", "admin", "support", administrator=True),
            mailbox("agent", "Example Agent"),
            mailbox("bot", "Example Bot"),
        ],
        "licenses": Licenses(3, 5),
    }
    values.update(over)
    return FakeProvider(**values)


class Made:
    """Stands in for `cli._email_provider`, recording what each provider was made with."""

    def __init__(self, provider: Any) -> None:
        self.provider = provider
        self.calls: list[tuple[Credential, int]] = []

    def __call__(self, settings: Any, credential: Credential, throttle_retries: int) -> Any:
        self.calls.append((credential, throttle_retries))
        return self.provider


def _making(provider: Any) -> tuple[Made, AbstractContextManager[Any]]:
    made = Made(provider)
    return made, patch.object(cli, "_email_provider", made)


def _log(root: Path) -> str:
    return (root / ".jaws" / "jaws.log").read_text()


def _comment(root: Path) -> str:
    return (root / ".jaws" / "plan-comment.md").read_text()


def _no_secret(*texts: str) -> None:
    for text in texts:
        for value in [*SECRETS["read"], *SECRETS["write"], TOKEN]:
            assert value not in text


# -- email plan ---------------------------------------------------------------------


def test_plan_refuses_without_the_section(hub: Path, outputs: tuple[Path, Path]) -> None:
    config = repo_config()
    del config["email"]
    write_config(hub, config, sort_keys=False)
    made, making = _making(_matching())
    with mock_aws(), _as(PLAN_ROLE), making:
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 2, result.output
    assert "the tool configuration has no email section (config/email.yaml)" in result.output
    assert made.calls == []
    assert outputs[0].read_text() == "result=failed\nchanges=false\n"


def test_plan_expects_the_email_plan_role(hub: Path, outputs: tuple[Path, Path]) -> None:
    made, making = _making(_matching())
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 3, result.output
    assert "must run as the jaws-email-ci-plan role" in result.output
    assert made.calls == []
    assert "> [!CAUTION]" in _comment(hub)


def test_plan_with_nothing_to_do(hub: Path, outputs: tuple[Path, Path]) -> None:
    output, summary = outputs
    provider = _matching()
    made, making = _making(provider)
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read", "write")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 0, result.output
    credential, retries = made.calls[0]
    assert (credential.client_id, credential.client_secret) == ("read-client", SECRETS["read"][0])
    assert retries == 0, "a plan fails at once when throttled"
    assert provider.writes == [], "a plan writes nothing at the provider"
    assert output.read_text() == "result=no-changes\nchanges=false\n"
    assert "## Email plan: no-changes" in summary.read_text()
    comment = _comment(hub)
    assert "> [!NOTE]" in comment
    assert "<code>example.com</code>" in comment


def test_plan_with_changes(hub: Path, outputs: tuple[Path, Path]) -> None:
    output, summary = outputs
    provider = _matching(
        mailboxes=[mailbox("owner", "Example Owner", "admin", "support"), mailbox("agent", "Old")]
    )
    _, making = _making(provider)
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 0, result.output
    assert output.read_text() == "result=changes\nchanges=true\n"
    assert "## Email plan: changes" in summary.read_text()
    comment = _comment(hub)
    assert "> [!WARNING]" in comment
    assert "creates 1 mailbox, renames 1 mailbox" in comment
    assert "<code>bot@example.com</code>" in comment


def test_plan_writes_the_comment_then_fails_on_a_refusal(
    hub: Path, outputs: tuple[Path, Path]
) -> None:
    output, _ = outputs
    provider = _matching(
        mailboxes=[mailbox("owner", "Example Owner", "admin", "support")],
        licenses=Licenses(1, 1),
    )
    _, making = _making(provider)
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 1, result.output
    assert "the email plan refuses" in result.output
    assert "2 new mailboxes need 2 free licenses" in result.output
    assert output.read_text() == "result=failed\nchanges=true\n"
    comment = _comment(hub)
    assert "> [!CAUTION]" in comment
    assert "2 new mailboxes need 2 free licenses" in comment


class _Leaky(FakeProvider):
    """A provider whose first read mints a token, then fails with it in the message."""

    def __init__(self, credential: Credential) -> None:
        super().__init__(_domain())
        self.secrets = [credential.client_secret, credential.refresh_token]

    def domain(self, name: str) -> Any:
        self.secrets.append(TOKEN)
        raise ZohoError(f"Zoho answered 401 to read the domain {name} with {TOKEN}")


def test_plan_masks_every_secret_and_comments_a_provider_error(
    hub: Path, outputs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    output, summary = outputs

    def leaky(settings: Any, credential: Credential, throttle_retries: int) -> Any:
        return _Leaky(credential)

    with mock_aws(), _as(PLAN_ROLE), patch.object(cli, "_email_provider", leaky):
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 1, result.output
    for value in (*SECRETS["read"], TOKEN):
        assert result.output.count(f"::add-mask::{value}") == 1
    stripped = "\n".join(
        line for line in result.output.splitlines() if not line.startswith("::add-mask::")
    )
    assert "Zoho answered 401 to read the domain example.com" in stripped
    comment = _comment(hub)
    assert "The email plan failed." in comment
    assert "Zoho answered 401" in comment
    assert output.read_text() == "result=failed\nchanges=false\n"
    _no_secret(stripped, _log(hub), comment, summary.read_text())


def _stranger_holds_admin() -> FakeProvider:
    return _matching(
        mailboxes=[
            mailbox("owner", "Example Owner", "support", administrator=True),
            mailbox("agent", "Example Agent"),
            mailbox("bot", "Example Bot"),
            mailbox("stranger", "Someone Else", "admin"),
        ]
    )


def test_plan_refusal_names_no_unmanaged_mailbox_anywhere(
    hub: Path, outputs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    _, making = _making(_stranger_holds_admin())
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 1, result.output
    assert "admin@example.com is already an alias of another mailbox" in result.output
    for text in (result.output, _log(hub), _comment(hub)):
        assert "stranger@example.com" not in text


def test_apply_refusal_names_no_unmanaged_mailbox_anywhere(
    hub: Path, outputs: tuple[Path, Path]
) -> None:
    _, summary = outputs
    _, making = _making(_stranger_holds_admin())
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("write")
        result = runner.invoke(cli.app, ["email", "apply"])
    assert result.exit_code == 1, result.output
    for text in (result.output, _log(hub), summary.read_text()):
        assert "stranger@example.com" not in text
    assert "already an alias of another mailbox" in result.output


class _Broken(FakeProvider):
    def domain(self, name: str) -> Any:
        raise KeyError("someone@example.com is not a thing")


def test_plan_comment_hides_the_text_of_an_unexpected_error(
    hub: Path, outputs: tuple[Path, Path]
) -> None:
    with mock_aws(), _as(PLAN_ROLE), patch.object(cli, "_email_provider", lambda *a: _Broken()):
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code != 0
    comment = _comment(hub)
    assert "unexpected error, see the run log" in comment
    assert "someone@example.com" not in comment and "KeyError" not in comment


def test_plan_masks_nothing_outside_a_runner(hub: Path, outputs: tuple[Path, Path]) -> None:
    _, making = _making(_matching())
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan"])
    assert result.exit_code == 0, result.output
    assert "::add-mask::" not in result.output


# -- email apply --------------------------------------------------------------------


def test_apply_uses_the_write_credential_and_summarizes_what_it_changed(
    hub: Path, outputs: tuple[Path, Path]
) -> None:
    output, summary = outputs
    provider = _matching(mailboxes=[mailbox("owner", "Example Owner", "admin")])
    made, making = _making(provider)
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("read", "write")
        result = runner.invoke(cli.app, ["email", "apply"])
    assert result.exit_code == 0, result.output
    credential, retries = made.calls[0]
    assert (credential.client_id, credential.refresh_token) == (
        "write-client",
        SECRETS["write"][1],
    )
    assert retries == 3
    assert provider.writes == [
        ("create_mailbox", "agent@example.com", "Example Agent"),
        ("create_mailbox", "bot@example.com", "Example Bot"),
        ("add_alias", "owner@example.com", "support@example.com"),
    ]
    assert output.read_text() == "result=applied\n"
    text = summary.read_text()
    assert "## Email apply: applied" in text
    assert "<code>bot@example.com</code>" in text
    assert "add alias support@example.com" in text
    _no_secret(result.output, _log(hub), text)
    assert all(p not in result.output + _log(hub) + text for p in provider.passwords)


def test_apply_with_nothing_to_do(hub: Path, outputs: tuple[Path, Path]) -> None:
    output, summary = outputs
    provider = _matching()
    _, making = _making(provider)
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("write")
        result = runner.invoke(cli.app, ["email", "apply"])
    assert result.exit_code == 0, result.output
    assert provider.writes == []
    assert output.read_text() == "result=no-changes\n"
    assert "## Email apply: no-changes" in summary.read_text()


def test_apply_refuses_what_the_plan_refuses(hub: Path, outputs: tuple[Path, Path]) -> None:
    output, summary = outputs
    provider = _matching(
        mailboxes=[mailbox("owner", "Example Owner", "admin", "support")],
        licenses=Licenses(1, 1),
    )
    _, making = _making(provider)
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("write")
        result = runner.invoke(cli.app, ["email", "apply"])
    assert result.exit_code == 1, result.output
    assert provider.writes == []
    assert output.read_text() == "result=failed\n"
    text = summary.read_text()
    assert "## Email apply: refused" in text
    assert "2 new mailboxes need 2 free licenses" in text


def test_apply_expects_the_email_apply_role(hub: Path, outputs: tuple[Path, Path]) -> None:
    made, making = _making(_matching())
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("write")
        result = runner.invoke(cli.app, ["email", "apply"])
    assert result.exit_code == 3, result.output
    assert "must run as the jaws-email-ci-apply role" in result.output
    assert made.calls == []


def test_apply_fails_when_the_write_credential_is_missing(
    hub: Path, outputs: tuple[Path, Path]
) -> None:
    made, making = _making(_matching())
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "apply"])
    assert result.exit_code == 3, result.output
    assert f"{WRITE} does not exist" in result.output
    assert made.calls == []


# -- email status -------------------------------------------------------------------


def test_status_names_the_mailboxes_jaws_leaves_alone(hub: Path) -> None:
    provider = _matching(
        mailboxes=[
            mailbox("owner", "Example Owner", "admin", "support", administrator=True),
            mailbox("agent", "Example Agent"),
            mailbox("stranger", "Someone Else"),
        ]
    )
    made, making = _making(provider)
    with mock_aws(), _as(OWNER), making:
        _store("read", "write")
        result = runner.invoke(cli.app, ["email", "status"])
    assert result.exit_code == 0, result.output
    assert made.calls[0][0].client_id == "read-client"
    assert provider.writes == []
    assert "not managed (Jaws leaves these alone):" in result.output
    assert "stranger@example.com" in result.output
    assert "Someone Else" in result.output
    assert "create the mailbox, as Example Bot" in result.output
    assert "licenses: 3 in use, 2 free (5 bought)" in result.output
    _no_secret(result.output, _log(hub))


def test_status_needs_the_primary_account(hub: Path) -> None:
    _, making = _making(_matching())
    with (
        mock_aws(),
        making,
        patch("jaws.aws.caller_identity", return_value=("333333333333", OWNER)),
    ):
        result = runner.invoke(cli.app, ["email", "status"])
    assert result.exit_code == 3, result.output


# -- email credentials check --------------------------------------------------------


def test_check_with_both_credentials_working(hub: Path) -> None:
    _, making = _making(_matching())
    with mock_aws(), _as(OWNER), making:
        _store("read", "write")
        result = runner.invoke(cli.app, ["email", "credentials", "check"])
    assert result.exit_code == 0, result.output
    assert f"read ({READ}): set, works" in result.output
    assert f"write ({WRITE}): set, works" in result.output
    _no_secret(result.output, _log(hub))


def test_check_exits_3_when_one_is_missing(hub: Path) -> None:
    _, making = _making(_matching())
    with mock_aws(), _as(OWNER), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "credentials", "check"])
    assert result.exit_code == 3, result.output
    assert f"read ({READ}): set, works" in result.output
    assert f"write ({WRITE}): missing" in result.output


def test_check_exits_3_when_ssm_cannot_be_asked(hub: Path) -> None:
    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "DescribeParameters")
    with (
        mock_aws(),
        _as(OWNER),
        patch("jaws.bot.secret_exists", side_effect=denied),
    ):
        result = runner.invoke(cli.app, ["email", "credentials", "check"])
    assert result.exit_code == 3, result.output
    assert "AccessDeniedException" in result.output
    assert "Traceback" not in result.output


class _Revoked(FakeProvider):
    def __init__(self, credential: Credential) -> None:
        super().__init__(_domain())
        self.secrets = [credential.client_secret, credential.refresh_token]

    def licenses(self) -> Licenses | None:
        raise ZohoError(
            f"Zoho refused the refresh token: invalid_code ({self.secrets[1]}); "
            "the credential may have been revoked"
        )


def test_check_exits_3_when_a_refresh_fails(hub: Path) -> None:
    def make(settings: Any, credential: Credential, throttle_retries: int) -> Any:
        if credential.client_id == "write-client":
            return _Revoked(credential)
        return _matching()

    with mock_aws(), _as(OWNER), patch.object(cli, "_email_provider", make):
        _store("read", "write")
        result = runner.invoke(cli.app, ["email", "credentials", "check"])
    assert result.exit_code == 3, result.output
    assert f"read ({READ}): set, works" in result.output
    assert (
        f"write ({WRITE}): set, refresh failed (Zoho refused the refresh token: invalid_code"
        in result.output
    )
    _no_secret(result.output, _log(hub))


# -- email credentials set ----------------------------------------------------------


def _exchange(scopes: tuple[str, ...] | None) -> tuple[list[tuple[str, ...]], Callable[..., Any]]:
    calls: list[tuple[str, ...]] = []

    def exchange(datacenter: str, client_id: str, client_secret: str, code: str) -> Credential:
        calls.append((datacenter, client_id, client_secret, code))
        return Credential(client_id, client_secret, "refresh-SENTINEL-6", scopes)

    return calls, exchange


def _stored(name: str) -> dict[str, Any]:
    ssm = boto3.client("ssm", region_name="us-east-1")
    parameter = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]
    assert parameter["Type"] == "SecureString"
    document: dict[str, Any] = json.loads(parameter["Value"])
    return document


def test_set_write_prompts_exchanges_and_stores(hub: Path) -> None:
    calls, exchange = _exchange(SCOPES["write"])
    with mock_aws(), _as(OWNER), patch("jaws.email.zoho.exchange_code", exchange):
        result = runner.invoke(
            cli.app,
            ["email", "credentials", "set", "write"],
            input="client-1\nsecret-SENTINEL-7\ncode-SENTINEL-8\n",
        )
        assert result.exit_code == 0, result.output
        stored = _stored(WRITE)
    assert calls == [("us", "client-1", "secret-SENTINEL-7", "code-SENTINEL-8")]
    assert stored == {
        "client_id": "client-1",
        "client_secret": "secret-SENTINEL-7",
        "refresh_token": "refresh-SENTINEL-6",
        "scopes": list(SCOPES["write"]),
    }
    assert ",".join(SCOPES["write"]) in result.output
    assert result.output.index("ZohoMail.organization.domains.UPDATE") < result.output.index(
        "Client ID"
    ), "the scopes come before the prompts"
    assert "client-1" in result.output, "the client ID is prompted with echo"
    for value in ("secret-SENTINEL-7", "code-SENTINEL-8", "refresh-SENTINEL-6"):
        assert value not in result.output
        assert value not in _log(hub)
    assert WRITE in result.output


def test_set_hides_the_secret_and_the_code(hub: Path) -> None:
    prompts: list[tuple[str, bool]] = []
    answers = iter(["client-1", "secret-1", "code-1"])

    def prompt(text: str, hide_input: bool = False, **kwargs: Any) -> str:
        prompts.append((text, hide_input))
        return next(answers)

    _, exchange = _exchange(SCOPES["read"])
    with (
        mock_aws(),
        _as(OWNER),
        patch("jaws.email.zoho.exchange_code", exchange),
        patch("typer.prompt", prompt),
    ):
        result = runner.invoke(cli.app, ["email", "credentials", "set", "read"])
        assert result.exit_code == 0, result.output
        assert _stored(READ)["client_id"] == "client-1"
    assert prompts == [("Client ID", False), ("Client secret", True), ("Grant code", True)]


def test_set_refuses_a_delete_scope_before_storing(hub: Path) -> None:
    granted = (*SCOPES["write"], "ZohoMail.organization.accounts.DELETE")
    _, exchange = _exchange(granted)
    with mock_aws(), _as(OWNER), patch("jaws.email.zoho.exchange_code", exchange):
        result = runner.invoke(
            cli.app, ["email", "credentials", "set", "write"], input="client-1\nsecret-9\ncode-9\n"
        )
        assert result.exit_code == 3, result.output
        ssm = boto3.client("ssm", region_name="us-east-1")
        assert ssm.describe_parameters()["Parameters"] == []
    assert "ZohoMail.organization.accounts.DELETE can delete" in result.output
    assert "it was not stored" in result.output


def test_set_warns_when_zoho_lists_no_scopes(hub: Path) -> None:
    _, exchange = _exchange(None)
    with mock_aws(), _as(OWNER), patch("jaws.email.zoho.exchange_code", exchange):
        result = runner.invoke(
            cli.app, ["email", "credentials", "set", "read"], input="client-1\nsecret-9\ncode-9\n"
        )
        assert result.exit_code == 0, result.output
        assert _stored(READ)["scopes"] is None
    assert "Zoho didn't say which scopes it granted" in result.output


def test_set_refuses_an_empty_answer(hub: Path) -> None:
    calls, exchange = _exchange(SCOPES["read"])
    with mock_aws(), _as(OWNER), patch("jaws.email.zoho.exchange_code", exchange):
        result = runner.invoke(
            cli.app, ["email", "credentials", "set", "read"], input="client-1\n \nc\n"
        )
    assert result.exit_code == 3, result.output
    assert "the client secret must not be empty" in result.output
    assert calls == []


def test_set_refuses_an_unknown_kind(hub: Path) -> None:
    result = runner.invoke(cli.app, ["email", "credentials", "set", "admin"])
    assert result.exit_code == 2, result.output
    assert "'admin' is not an email credential: one of read, write" in result.output


# -- config env --email -------------------------------------------------------------


def test_config_env_prints_the_email_gate(hub: Path) -> None:
    result = runner.invoke(cli.app, ["config", "env", "--email"])
    assert result.exit_code == 0, result.output
    assert "email=configured" in result.output.splitlines()
    config = repo_config()
    del config["email"]
    write_config(hub, config, sort_keys=False)
    result = runner.invoke(cli.app, ["config", "env", "--email"])
    assert "email=absent" in result.output.splitlines()
    assert "email=" not in runner.invoke(cli.app, ["config", "env"]).output


# -- a release's email plan before its approval, and the apply that checks it ----------------


def _fingerprint(output: Path) -> str:
    [line] = [o for o in output.read_text().splitlines() if o.startswith("fingerprint=")]
    return line.removeprefix("fingerprint=")


def test_a_release_plan_runs_as_the_plan_role_and_shows_the_whole_plan(
    hub: Path, outputs: tuple[Path, Path]
) -> None:
    output, summary = outputs
    provider = _matching(mailboxes=[mailbox("owner", "Example Owner", "admin")])
    made, making = _making(provider)
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read")
        result = runner.invoke(cli.app, ["email", "plan", "--release"])
    assert result.exit_code == 0, result.output
    assert made.calls[0][0].client_id == "read-client", "the read credential, as on a PR"
    assert provider.writes == [], "a plan writes nothing at the provider"
    assert len(_fingerprint(output)) == 64
    comment = _comment(hub)
    assert "Planned before the release's approval" in comment
    assert comment.strip() in summary.read_text()
    _no_secret(result.output, _log(hub), summary.read_text())


def test_the_email_apply_checks_the_approved_plan(hub: Path, outputs: tuple[Path, Path]) -> None:
    output, _ = outputs
    _, making = _making(_matching(mailboxes=[mailbox("owner", "Example Owner", "admin")]))
    with mock_aws(), _as(PLAN_ROLE), making:
        _store("read")
        assert runner.invoke(cli.app, ["email", "plan", "--release"]).exit_code == 0
    approved = _fingerprint(output)
    # The provider moved on since the approval: one more mailbox to rename.
    provider = _matching(
        mailboxes=[mailbox("owner", "Example Owner", "admin"), mailbox("agent", "Old")]
    )
    _, making = _making(provider)
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("write")
        result = runner.invoke(cli.app, ["email", "apply", "--expect-fingerprint", approved])
    assert result.exit_code == 3, result.output
    assert "the plan of the email of example.com changed since it was approved" in result.output
    assert provider.writes == []
    # The provider as it was approved: applied.
    provider = _matching(mailboxes=[mailbox("owner", "Example Owner", "admin")])
    _, making = _making(provider)
    with mock_aws(), _as(APPLY_ROLE), making:
        _store("write")
        result = runner.invoke(cli.app, ["email", "apply", "--expect-fingerprint", approved])
    assert result.exit_code == 0, result.output
    assert provider.writes
