"""What a release's reviewer approved, as a hash the apply can check.

A hub's release plans each stack before its prod approval, and its apply plans again after
it. The two plans are compared by fingerprint: the SHA-256 of each planned change's
address, actions and resulting values, sorted. A sensitive value is blanked before it is
hashed, so the fingerprint, a job output anyone who can read the repository can see,
carries no secret. No planfile passes between the jobs: a planfile holds the state's
sensitive values in clear.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

from .errors import PreflightError

#: What stands in for a value Terraform marks sensitive.
SENSITIVE = "(sensitive)"
#: Actions that change nothing, so no fingerprint holds them.
_UNCHANGED = (["no-op"], ["read"])


def _blank(value: Any, sensitive: Any) -> Any:
    """`value` with every part that `sensitive` (Terraform's `after_sensitive` shape: true,
    or a map or list of the same shape) marks replaced by SENSITIVE."""
    if sensitive is True:
        return SENSITIVE
    if isinstance(value, Mapping) and isinstance(sensitive, Mapping):
        return {key: _blank(item, sensitive.get(key)) for key, item in value.items()}
    if isinstance(value, list) and isinstance(sensitive, list):
        return [
            _blank(item, sensitive[index] if index < len(sensitive) else None)
            for index, item in enumerate(value)
        ]
    return value


def _digest(entries: Iterable[Mapping[str, Any]]) -> str:
    text = json.dumps(sorted(entries, key=lambda e: json.dumps(e, sort_keys=True)), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def terraform_plan(plan_json: Mapping[str, Any]) -> str:
    """The fingerprint of `terraform show -json`'s plan: each resource and output that
    changes, by address, its actions and the values it would have, sensitive ones blanked.
    A plan without changes has the fingerprint of no entries."""
    entries: list[dict[str, Any]] = []
    for change_set in ("resource_changes", "output_changes"):
        raw = plan_json.get(change_set) or []
        items = raw.items() if isinstance(raw, Mapping) else ((r.get("address"), r) for r in raw)
        for address, item in items:
            change = item.get("change", item)
            actions = list(change.get("actions") or [])
            if actions in _UNCHANGED:
                continue
            entries.append(
                {
                    "kind": change_set,
                    "address": address,
                    "actions": actions,
                    "after": _blank(change.get("after"), change.get("after_sensitive")),
                    "after_unknown": change.get("after_unknown"),
                }
            )
    return _digest(entries)


def changes(items: Iterable[Mapping[str, Any]]) -> str:
    """The fingerprint of a plan that is a list of changes, such as `jaws email plan`'s:
    each a mapping of plain values, none secret."""
    return _digest(dict(item) for item in items)


def check(expected: str | None, actual: str, subject: str) -> None:
    """Refuse to apply `subject` when its plan isn't the one approved: when `expected`,
    the approved plan's fingerprint, is given and differs from `actual`, this one's."""
    if not expected or expected == actual:
        return
    raise PreflightError(
        f"the plan of {subject} changed since it was approved (approved {expected[:12]}, "
        f"now {actual[:12]}), so nothing was applied; re-run the release's plan job to plan "
        "again and approve the new plan"
    )
