"""The email provider's two credentials: one SSM SecureString for each kind.

`/<name_root>/email/credentials/read` lets the plan role read the organization;
`/<name_root>/email/credentials/write` lets the apply role also create and update.
Each holds one line of JSON, `{"client_id", "client_secret", "refresh_token", "scopes"}`,
`scopes` a list or null when the provider didn't say which it granted. No message
here carries a value.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from botocore.exceptions import BotoCoreError, ClientError

from jaws.bot import put_secret
from jaws.errors import PreflightError

if TYPE_CHECKING:
    from mypy_boto3_ssm import SSMClient

KINDS = ("read", "write")

_READ = (
    "ZohoMail.organization.accounts.READ",
    "ZohoMail.organization.domains.READ",
    "ZohoMail.organization.subscriptions.READ",
)
#: What each kind of credential is granted, and nothing more.
SCOPES: Mapping[str, tuple[str, ...]] = {
    "read": _READ,
    "write": (
        *_READ,
        "ZohoMail.organization.accounts.CREATE",
        "ZohoMail.organization.accounts.UPDATE",
        "ZohoMail.organization.domains.UPDATE",
    ),
}

_FIELDS = ("client_id", "client_secret", "refresh_token", "scopes")
_FIX = "set it again with `jaws email credentials set`"


@dataclass(frozen=True)
class Credential:
    client_id: str
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)
    scopes: tuple[str, ...] | None = field(repr=False)


def _kind(kind: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"{kind!r} is not a credential kind: one of {', '.join(KINDS)}")
    return kind


def parameter(name_root: str, kind: str) -> str:
    """The SSM parameter that holds the credential of `kind`."""
    return f"/{name_root}/email/credentials/{_kind(kind)}"


def secret_values(credential: Credential) -> list[str]:
    """The parts of `credential` to mask, one by one. The client ID isn't secret."""
    return [credential.client_secret, credential.refresh_token]


def _dumps(credential: Credential) -> str:
    """One line of compact JSON, so a runner's one-line mask covers it."""
    document = {
        "client_id": credential.client_id,
        "client_secret": credential.client_secret,
        "refresh_token": credential.refresh_token,
        "scopes": None if credential.scopes is None else list(credential.scopes),
    }
    return json.dumps(document, separators=(",", ":"))


def _parse(name: str, text: str) -> Credential:
    try:
        document: Any = json.loads(text)
    except ValueError:
        raise PreflightError(f"the email credential {name} in SSM isn't JSON; {_FIX}") from None
    if not isinstance(document, dict):
        raise PreflightError(f"the email credential {name} in SSM isn't a JSON object; {_FIX}")
    for key in _FIELDS:
        if key not in document:
            raise PreflightError(f"the email credential {name} in SSM has no {key}; {_FIX}")
    strings: dict[str, str] = {}
    for key in ("client_id", "client_secret", "refresh_token"):
        value = document[key]
        if not isinstance(value, str) or not value.strip():
            raise PreflightError(
                f"the email credential {name} in SSM has an empty or non-text {key}; {_FIX}"
            )
        strings[key] = value
    scopes = document["scopes"]
    if scopes is not None and (
        not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes)
    ):
        raise PreflightError(
            f"the email credential {name} in SSM has scopes that aren't a list of text; {_FIX}"
        )
    return Credential(
        strings["client_id"],
        strings["client_secret"],
        strings["refresh_token"],
        None if scopes is None else tuple(scopes),
    )


def load(ssm: SSMClient, parameter: str) -> Credential:
    """The credential in SSM `parameter`, decrypted.

    A missing, unreadable, empty or multi-line parameter, or one that isn't the
    credential's JSON, is a preflight failure naming the parameter (and a missing
    field by its name), never a value.
    """
    try:
        response = ssm.get_parameter(Name=parameter, WithDecryption=True)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code == "ParameterNotFound":
            raise PreflightError(
                f"the email credential is not in SSM: {parameter} does not exist; "
                "store it with `jaws email credentials set`"
            ) from None
        raise PreflightError(
            f"cannot read the email credential {parameter} from SSM ({code})"
        ) from None
    except BotoCoreError as exc:  # no credentials, no endpoint, a timeout
        raise PreflightError(
            f"cannot read the email credential {parameter} from SSM "
            f"({type(exc).__name__}); check the AWS credentials and network"
        ) from None
    value = str(response.get("Parameter", {}).get("Value", ""))
    value = value[:-2] if value.endswith("\r\n") else value.removesuffix("\n")
    if not value.strip():
        raise PreflightError(f"the email credential {parameter} in SSM is empty; {_FIX}")
    if "\n" in value or "\r" in value:
        raise PreflightError(
            f"the email credential {parameter} in SSM spans several lines, and a runner "
            f"masks only one: {_FIX}"
        )
    return _parse(parameter, value)


def store(ssm: SSMClient, parameter: str, credential: Credential) -> None:
    """Write (or replace) the credential as one line of JSON in a SecureString."""
    put_secret(ssm, parameter, _dumps(credential))


def check_scopes(kind: str, granted: tuple[str, ...] | None) -> list[str]:
    """What is wrong with the scopes a credential of `kind` was granted.

    A scope that can delete, one that grants every verb (`.ALL`), one the kind
    doesn't need, and one the kind needs but wasn't granted. None (the provider
    didn't say) gives no problems: the caller warns instead.
    """
    if granted is None:
        return []
    wanted = SCOPES[_kind(kind)]
    problems: list[str] = []
    for scope in granted:
        if "DELETE" in scope.upper():
            problems.append(f"{scope} can delete, and no credential of Jaws may")
        elif scope.upper().endswith(".ALL"):
            problems.append(f"{scope} grants every verb, delete included")
        elif scope not in wanted:
            problems.append(f"{scope} isn't one the {kind} credential needs")
    problems.extend(
        f"{scope} is missing, and the {kind} credential needs it"
        for scope in wanted
        if scope not in granted
    )
    return problems
