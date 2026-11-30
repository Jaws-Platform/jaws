"""Route 53 records a foundation plan would create, and the ones the zone already has.

The foundation's records never set `allow_overwrite`, so Route 53 would refuse a record
the zone already holds, but only during an apply. `jaws platform plan foundation` reads the
creates from the saved plan and compares them with the zone, so the pull request fails
instead. A record is its name and type; names are lowercased, without a trailing dot, and
`\\052` (how Route 53 spells `*`) is read as `*`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mypy_boto3_route53 import Route53Client

Record = tuple[str, str]

_OCTAL_ESCAPE = re.compile(r"\\([0-7]{3})")


def _normalize(name: str) -> str:
    unescaped = _OCTAL_ESCAPE.sub(lambda m: chr(int(m[1], 8)), name)
    return unescaped.lower().rstrip(".")


def planned_creates(plan_json: Mapping[str, Any]) -> list[Record]:
    """Each `aws_route53_record` the plan creates (and nothing else), as (name, type)."""
    found: list[Record] = []
    for change in plan_json.get("resource_changes") or []:
        if change.get("type") != "aws_route53_record":
            continue
        detail = change.get("change") or {}
        if detail.get("actions") != ["create"]:
            continue
        after = detail.get("after") or {}
        name, kind = after.get("name"), after.get("type")
        if isinstance(name, str) and isinstance(kind, str):
            found.append((_normalize(name), kind.upper()))
    return found


def existing(route53: Route53Client, zone_id: str) -> set[Record]:
    """Every record set of the zone, as (name, type)."""
    found: set[Record] = set()
    for page in route53.get_paginator("list_resource_record_sets").paginate(HostedZoneId=zone_id):
        for record in page["ResourceRecordSets"]:
            found.add((_normalize(record["Name"]), record["Type"].upper()))
    return found


def conflicts(planned: Iterable[Record], present: set[Record]) -> list[str]:
    """One message per planned record the zone already has."""
    messages: list[str] = []
    for name, kind in sorted(set(planned)):
        if (name, kind) not in present:
            continue
        message = f"{kind} record {name} already exists in the zone"
        if kind == "MX":
            message += (
                f"; mail for {name} is hosted elsewhere; Jaws doesn't move mail between providers"
            )
        if kind in ("MX", "TXT"):
            message += (
                "; if it was made by hand (the Zoho sign-up wizard offers to), delete it and re-run"
            )
        messages.append(message)
    return messages
