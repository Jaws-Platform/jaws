from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

import boto3
import pytest
from botocore.stub import Stubber

from jaws.errors import ConfigError, PreflightError
from jaws.identity import (
    READ_ONLY_DENY_ACTIONS,
    Discovery,
    Grant,
    IdentityTerraform,
    Instance,
    backend,
    discover,
    grants,
    instance,
    render_tfvars,
    state_bucket,
)

if TYPE_CHECKING:
    from pathlib import Path

    from jaws.settings import Settings

INST = Instance(
    arn="arn:aws:sso:::instance/ssoins-0123456789abcdef", identity_store_id="d-0123456789"
)
USER_ID = "11111111-2222-3333-4444-555555555555"
USER_ARN = f"arn:aws:identitystore:::user/{USER_ID}"
ADMIN_ARN = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-aaaaaaaaaaaaaaaa"
READ_ARN = "arn:aws:sso:::permissionSet/ssoins-0123456789abcdef/ps-bbbbbbbbbbbbbbbb"
ADMIN_POLICY = "arn:aws:iam::aws:policy/AdministratorAccess"
ACCOUNTS = ("111111111111", "222222222222", "333333333333")


def _missing(stub: Stubber, operation: str) -> None:
    stub.add_client_error(operation, "ResourceNotFoundException", http_status_code=404)


def _clients() -> tuple[Any, Stubber, Any, Stubber]:
    sso = boto3.client("sso-admin", region_name="us-east-1")
    ids = boto3.client("identitystore", region_name="us-east-1")
    return sso, Stubber(sso), ids, Stubber(ids)


def _user(
    stub: Stubber, *, found: bool = True, email: str = "OWNER@example.com", name: str = "owner-one"
) -> None:
    if not found:
        _missing(stub, "get_user_id")
        return
    stub.add_response(
        "get_user_id",
        {"IdentityStoreId": INST.identity_store_id, "UserId": USER_ID, "UserArn": USER_ARN},
    )
    stub.add_response(
        "describe_user",
        {
            "IdentityStoreId": INST.identity_store_id,
            "UserId": USER_ID,
            "UserName": name,
            "UserArn": USER_ARN,
            "Revision": "1",
            "Emails": [{"Value": email, "Primary": True}],
        },
    )


def _admin_set(
    stub: Stubber,
    *,
    customer: list[dict[str, str]] | None = None,
    inline: str = "",
    scan: list[list[dict[str, Any]]] | None = None,
) -> None:
    """The calls for one adopted administrator set: its listing and four policy
    lookups; then, per account it is provisioned in, who holds it (`scan`)."""
    stub.add_response("list_permission_sets", {"PermissionSets": [ADMIN_ARN]})
    stub.add_response(
        "describe_permission_set",
        {"PermissionSet": {"Name": "AdministratorAccess", "PermissionSetArn": ADMIN_ARN}},
    )
    stub.add_response(
        "list_managed_policies_in_permission_set",
        {"AttachedManagedPolicies": [{"Name": "AdministratorAccess", "Arn": ADMIN_POLICY}]},
    )
    stub.add_response(
        "list_customer_managed_policy_references_in_permission_set",
        {"CustomerManagedPolicyReferences": customer or []},
    )
    stub.add_response(
        "get_inline_policy_for_permission_set", {"InlinePolicy": inline} if inline else {}
    )
    _missing(stub, "get_permissions_boundary_for_permission_set")


def _assignments(stub: Stubber, found: list[tuple[Any, ...]]) -> None:
    """Entries are (account, set ARN) or (account, set ARN, principal fields)."""
    stub.add_response(
        "list_account_assignments_for_principal",
        {
            "AccountAssignments": [
                {
                    "AccountId": entry[0],
                    "PermissionSetArn": entry[1],
                    **(entry[2] if len(entry) > 2 else MINE),
                }
                for entry in found
            ]
        },
    )


def _scan(stub: Stubber, per_account: dict[str, list[dict[str, str]]]) -> None:
    stub.add_response(
        "list_accounts_for_provisioned_permission_set", {"AccountIds": list(per_account)}
    )
    for account, held in per_account.items():
        stub.add_response(
            "list_account_assignments",
            {
                "AccountAssignments": [
                    {"AccountId": account, "PermissionSetArn": ADMIN_ARN, **h} for h in held
                ]
            },
        )


MINE = {"PrincipalId": USER_ID, "PrincipalType": "USER"}


def _run(settings: Settings, sso: Any, ids: Any, *stubs: Stubber) -> Discovery:
    for stub in stubs:
        stub.activate()
    found = discover(settings, INST, sso, ids)
    for stub in stubs:
        stub.assert_no_pending_responses()
    return found


def _adopting(settings: Settings, **kw: Any) -> tuple[Discovery, Stubber, Stubber]:
    sso, sso_stub, ids, ids_stub = _clients()
    _user(ids_stub)
    _admin_set(sso_stub, customer=kw.get("customer"), inline=kw.get("inline", ""))
    held = kw.get("held", [(a, ADMIN_ARN) for a in ACCOUNTS])
    _assignments(sso_stub, held)
    _scan(sso_stub, kw.get("scan", {a: [MINE] for a in ACCOUNTS}))
    return _run(settings, sso, ids, sso_stub, ids_stub), sso_stub, ids_stub


def test_state_bucket_and_backend(settings: Settings) -> None:
    assert state_bucket(settings) == f"{settings.context.name_root}-owner-access-state-111111111111"
    text = backend(settings)
    assert 'key          = "project=identity/env=prod/identity-prod.tfstate"' in text
    assert f'bucket       = "{state_bucket(settings)}"' in text
    assert f'region       = "{settings.state.region}"' in text
    assert "use_lockfile = true" in text


def test_grants_follow_the_configuration(settings: Settings) -> None:
    assert grants(settings) == [
        Grant("owner-one", kind, account)
        for account in ("111111111111", "222222222222", "333333333333")
        for kind in ("administrator", "read_only")
    ]


def test_instance_needs_exactly_one() -> None:
    sso = boto3.client("sso-admin", region_name="us-east-1")
    stub = Stubber(sso)
    stub.add_response(
        "list_instances",
        {"Instances": [{"InstanceArn": INST.arn, "IdentityStoreId": INST.identity_store_id}]},
    )
    stub.activate()
    assert instance(sso) == INST
    assert INST.portal_url == "https://d-0123456789.awsapps.com/start"
    for instances in ([], [{"InstanceArn": INST.arn}, {"InstanceArn": INST.arn + "x"}]):
        stub.add_response("list_instances", {"Instances": instances})
        with pytest.raises(PreflightError, match="IAM Identity Center"):
            instance(sso)


def test_discover_adopts_an_existing_user_and_set(settings: Settings) -> None:
    found, _, _ = _adopting(settings)
    assert found.users == {"owner-one": USER_ID}
    assert found.permission_sets == {"administrator": ADMIN_ARN}
    assert found.managed_policies == [("administrator", ADMIN_POLICY)]
    assert found.inline_policies == []
    assert found.assignments == [Grant("owner-one", "administrator", a) for a in ACCOUNTS]
    assert found.warnings == []


def test_discover_creates_what_does_not_exist(settings: Settings) -> None:
    sso, sso_stub, ids, ids_stub = _clients()
    _user(ids_stub, found=False)
    sso_stub.add_response("list_permission_sets", {"PermissionSets": []})
    found = _run(settings, sso, ids, sso_stub, ids_stub)
    assert found == Discovery(
        users={},
        permission_sets={},
        managed_policies=[],
        inline_policies=[],
        assignments=[],
        warnings=[],
    )


def test_discover_refuses_a_user_whose_email_differs(settings: Settings) -> None:
    sso, sso_stub, ids, ids_stub = _clients()
    _user(ids_stub, email="someone-else@example.com")
    ids_stub.activate()
    sso_stub.activate()
    with pytest.raises(
        ConfigError, match="owner-one exists in Identity Center with another email"
    ) as e:
        discover(settings, INST, sso, ids)
    assert "@" not in str(e.value)


def test_discover_refuses_a_user_name_differing_in_case(settings: Settings) -> None:
    sso, sso_stub, ids, ids_stub = _clients()
    _user(ids_stub, name="Owner-One")
    ids_stub.activate()
    sso_stub.activate()
    with pytest.raises(ConfigError, match="differs only in case") as e:
        discover(settings, INST, sso, ids)
    assert "Owner-One" in str(e.value) and "owner-one" in str(e.value)
    assert "@" not in str(e.value)


def test_discover_warns_on_extra_policies(settings: Settings) -> None:
    found, _, _ = _adopting(
        settings,
        customer=[{"Name": "extra", "Path": "/"}],
        inline='{"Version":"2012-10-17","Statement":[]}',
    )
    assert len(found.warnings) == 2
    assert all("permission set administrator" in w for w in found.warnings)
    assert any("customer managed policy" in w for w in found.warnings)
    assert any("inline policy" in w for w in found.warnings)
    assert found.managed_policies == [("administrator", ADMIN_POLICY)]
    assert found.inline_policies == []


def test_discover_warns_on_unlisted_assignments(settings: Settings) -> None:
    found, _, _ = _adopting(
        settings,
        # The managed administrator set in an account with no grant, and a set
        # the configuration does not name.
        held=[(a, ADMIN_ARN) for a in ACCOUNTS]
        + [("123456789012", ADMIN_ARN), ("000000000000", READ_ARN)],
        scan={
            "111111111111": [MINE],
            "222222222222": [MINE, {"PrincipalId": "g-1", "PrincipalType": "GROUP"}],
        },
    )
    assert len(found.warnings) == 3
    assert any("administrator in account 123456789012" in w for w in found.warnings)
    assert any("another permission set in account 000000000000" in w for w in found.warnings)
    assert any("group" in w and "222222222222" in w for w in found.warnings)
    assert len(found.assignments) == 3
    assert {a.account_id for a in found.assignments} == set(ACCOUNTS)


def test_discover_adopts_only_the_users_direct_assignments(settings: Settings) -> None:
    group = {"PrincipalId": "g-1", "PrincipalType": "GROUP"}
    other = {"PrincipalId": "someone-else", "PrincipalType": "USER"}
    found, _, _ = _adopting(
        settings,
        # Production is also held through a group, a duplicate of the direct grant.
        held=[
            ("111111111111", ADMIN_ARN),
            ("222222222222", ADMIN_ARN),
            ("222222222222", ADMIN_ARN, group),
            ("333333333333", ADMIN_ARN, group),
            ("333333333333", ADMIN_ARN, other),
        ],
        scan={a: [MINE] for a in ACCOUNTS},
    )
    assert found.assignments == [
        Grant("owner-one", "administrator", "111111111111"),
        Grant("owner-one", "administrator", "222222222222"),
    ]
    assert found.warnings == []


def test_render_tfvars(settings: Settings) -> None:
    found, _, _ = _adopting(settings)
    tfvars = render_tfvars(settings, INST, found)
    ps = tfvars["permission_sets"]
    assert ps["read_only"]["session_duration"] == "PT8H"
    assert ps["read_only"]["managed_policy_arns"] == ["arn:aws:iam::aws:policy/ReadOnlyAccess"]
    policy = json.loads(ps["read_only"]["inline_policy"])
    assert len(policy["Statement"]) == 1
    statement = policy["Statement"][0]
    assert statement["Effect"] == "Deny" and statement["Resource"] == "*"
    assert "Condition" not in statement
    assert tuple(statement["Action"]) == READ_ONLY_DENY_ACTIONS
    assert "inline_policy" not in ps["administrator"]
    assert ps["administrator"]["managed_policy_arns"] == [ADMIN_POLICY]
    assert all(p["description"].strip() for p in ps.values())
    assert tfvars["owners"] == ["owner-one"]
    assert tfvars["adopt"] == {
        "users": {"owner-one": USER_ID},
        "permission_sets": {"administrator": ADMIN_ARN},
        "managed_policies": [{"permission_set": "administrator", "policy_arn": ADMIN_POLICY}],
        "inline_policies": [],
        "assignments": [
            {"user": "owner-one", "permission_set": "administrator", "account_id": a}
            for a in ACCOUNTS
        ],
    }
    assert len(tfvars["assignments"]) == 6
    assert tfvars["region"] == settings.state.region
    assert tfvars["management_account_id"] == "111111111111"
    assert tfvars["state_bucket"] == state_bucket(settings)
    context = tfvars["context"]
    assert context["repository"] == settings.platform.repositories[0].repository
    assert context["managed_by"] == settings.context.managed_by
    assert context["tags"] == settings.context.tags
    assert tfvars["users"]["owner-one"]["email"] == "owner@example.com"
    del tfvars["users"]
    assert "@" not in json.dumps(tfvars)


def test_the_debug_log_holds_no_email_of_the_identity_stack(
    settings: Settings,
    logger: logging.Logger,
    fake_terraform: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Its variables and its plan name every user's email: the debug log (.jaws/jaws.log)
    says they were written and read, and holds neither."""
    stack = tmp_path / "identity"
    stack.mkdir()
    (stack / "main.tf").write_text("")
    monkeypatch.setenv("JAWS_STACK_DIR", str(stack))
    plan = {
        "resource_changes": [],
        "variables": {"users": {"value": {"owner-one": {"email": "owner@example.com"}}}},
    }
    shown = tmp_path / "plan.json"
    shown.write_text(json.dumps(plan))
    monkeypatch.setenv("FAKE_TF_SHOW", str(shown))
    caplog.set_level(logging.DEBUG)
    found, _, _ = _adopting(settings)
    terraform = IdentityTerraform(settings, logger, render_tfvars(settings, INST, found))
    workdir = terraform.prepare()
    try:
        assert "owner@example.com" in (workdir / "terraform.tfvars.json").read_text()
        assert terraform.show_json(workdir / "tfplan") == plan
    finally:
        terraform.cleanup(failed=False)
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name == logger.name)
    assert "terraform.tfvars.json written (its contents are not logged)" in logged
    assert "read the plan as JSON (its contents are not logged)" in logged
    assert "@" not in logged
