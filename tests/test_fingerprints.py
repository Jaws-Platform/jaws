"""A release's plan fingerprint: what its reviewer approved, which its apply checks."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from jaws import fingerprints
from jaws.errors import PreflightError

SECRET = "hunter2-SENTINEL"


def _plan(*changes: dict[str, Any], outputs: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"resource_changes": list(changes), "output_changes": outputs or {}}


def _change(address: str, actions: list[str], after: Any, **extra: Any) -> dict[str, Any]:
    return {"address": address, "change": {"actions": actions, "after": after, **extra}}


BUCKET = _change("aws_s3_bucket.a", ["create"], {"bucket": "a", "tags": {"k": "v"}})
ROLE = _change(
    "aws_iam_role.r",
    ["update"],
    {"name": "r", "password": SECRET},
    after_sensitive={"password": True},
)


def test_a_plan_without_changes_is_the_empty_fingerprint() -> None:
    unchanged = _change("aws_s3_bucket.b", ["no-op"], {"bucket": "b"})
    read = _change("data.aws_caller_identity.c", ["read"], {})
    assert fingerprints.terraform_plan(_plan(unchanged, read)) == fingerprints.terraform_plan({})


def test_the_order_of_the_changes_does_not_matter() -> None:
    assert fingerprints.terraform_plan(_plan(BUCKET, ROLE)) == fingerprints.terraform_plan(
        _plan(ROLE, BUCKET)
    )


@pytest.mark.parametrize(
    "edit",
    [
        lambda c: c["change"].update(actions=["delete", "create"]),
        lambda c: c["change"]["after"]["tags"].update(k="other"),
        lambda c: c.update(address="aws_s3_bucket.z"),
        lambda c: c["change"].update(after_unknown={"arn": True}),
    ],
    ids=["actions", "value", "address", "unknown"],
)
def test_any_change_to_what_is_applied_changes_the_fingerprint(edit: Any) -> None:
    changed = copy.deepcopy(BUCKET)
    edit(changed)
    assert fingerprints.terraform_plan(_plan(changed)) != fingerprints.terraform_plan(_plan(BUCKET))


def test_an_output_change_counts() -> None:
    output = {"url": {"actions": ["update"], "after": "https://b"}}
    assert fingerprints.terraform_plan(_plan(outputs=output)) != fingerprints.terraform_plan({})


def test_a_sensitive_value_is_blanked_before_it_is_hashed() -> None:
    other = copy.deepcopy(ROLE)
    other["change"]["after"]["password"] = "something else"
    assert fingerprints.terraform_plan(_plan(ROLE)) == fingerprints.terraform_plan(_plan(other))
    nested = _change(
        "x.y",
        ["create"],
        {"list": [{"s": SECRET}, {"s": "plain"}]},
        after_sensitive={"list": [{"s": True}]},
    )
    blanked = fingerprints._blank(nested["change"]["after"], nested["change"]["after_sensitive"])
    assert blanked == {"list": [{"s": fingerprints.SENSITIVE}, {"s": "plain"}]}


def test_changes_fingerprint_the_list_in_any_order() -> None:
    a, b = {"kind": "create-mailbox", "address": "a@x"}, {"kind": "add-alias", "address": "b@x"}
    assert fingerprints.changes([a, b]) == fingerprints.changes([b, a])
    assert fingerprints.changes([a]) != fingerprints.changes([a, b])


def test_check_passes_without_an_expectation_or_on_a_match() -> None:
    fingerprints.check(None, "abc", "jaws/foundation")
    fingerprints.check("", "abc", "jaws/foundation")
    fingerprints.check("abc", "abc", "jaws/foundation")


def test_check_refuses_a_plan_that_changed_since_its_approval() -> None:
    with pytest.raises(PreflightError) as raised:
        fingerprints.check("a" * 64, "b" * 64, "jaws/foundation")
    message = str(raised.value)
    assert "the plan of jaws/foundation changed since it was approved" in message
    assert "nothing was applied" in message and "re-run the release's plan job" in message
