"""The smallest HTTP client the email adapters need, on the standard library.

A provider adapter takes a `Transport`, so its tests script the answers and nothing
reaches the network. `urllib_transport` is the real one.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass

#: Seconds a request may take before it fails.
TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: Mapping[str, str]
    body: bytes | None


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes


Transport = Callable[[Request], Response]


def urllib_transport(request: Request) -> Response:
    """Send `request`. An HTTP error status is returned as a `Response`, not raised.

    A failure to connect (no network, a timeout) raises `OSError`, as urllib does.
    """
    prepared = urllib.request.Request(
        request.url, data=request.body, headers=dict(request.headers), method=request.method
    )
    try:
        with urllib.request.urlopen(prepared, timeout=TIMEOUT_SECONDS) as answer:
            return Response(answer.status, answer.read())
    except urllib.error.HTTPError as exc:
        with exc:
            return Response(exc.code, exc.read())
