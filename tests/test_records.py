"""The records a foundation plan would create, against the ones its zone already has."""

from __future__ import annotations

from typing import Any

import boto3
from moto import mock_aws

from jaws import records


def _change(name: str, kind: str, actions: list[str], type_: str = "aws_route53_record") -> Any:
    return {
        "type": type_,
        "change": {"actions": actions, "after": {"name": name, "type": kind}},
    }


def test_planned_creates_are_only_record_creates() -> None:
    plan = {
        "resource_changes": [
            _change("Example.com.", "MX", ["create"]),
            _change("_dmarc.example.com", "TXT", ["update"]),
            _change("old.example.com", "TXT", ["delete", "create"]),
            _change("gone.example.com", "TXT", ["delete"]),
            _change("*.example.com", "CNAME", ["create"]),
            _change("bucket", "MX", ["create"], type_="aws_s3_bucket"),
        ]
    }
    assert records.planned_creates(plan) == [("example.com", "MX"), ("*.example.com", "CNAME")]
    assert records.planned_creates({}) == []


@mock_aws
def test_existing_reads_every_page_and_normalizes_names() -> None:
    client = boto3.client("route53", region_name="us-east-1")
    zone = client.create_hosted_zone(Name="example.com", CallerReference="x")["HostedZone"]["Id"]
    changes: list[Any] = [
        {
            "Action": "CREATE",
            "ResourceRecordSet": {
                "Name": name,
                "Type": "TXT",
                "TTL": 60,
                "ResourceRecords": [{"Value": '"v"'}],
            },
        }
        for name in [f"r{i:03d}.example.com" for i in range(120)] + ["\\052.example.com"]
    ]
    client.change_resource_record_sets(HostedZoneId=zone, ChangeBatch={"Changes": changes})
    found = records.existing(client, zone)
    assert len(found) > 100, "more than one page of records"
    assert ("*.example.com", "TXT") in found
    assert ("r119.example.com", "TXT") in found
    assert ("example.com", "NS") in found


def test_a_clash_is_one_message_and_an_mx_says_what_it_means() -> None:
    present = {("example.com", "MX"), ("_dmarc.example.com", "TXT")}
    planned = [("example.com", "MX"), ("_dmarc.example.com", "TXT"), ("new.example.com", "TXT")]
    messages = records.conflicts(planned, present)
    assert len(messages) == 2
    mx = next(m for m in messages if "MX" in m)
    assert "mail for example.com is hosted elsewhere" in mx
    assert "Jaws doesn't move mail between providers" in mx
    assert all("delete it and re-run" in m for m in messages)
    assert not any("new.example.com" in m for m in messages)
    assert records.conflicts([], present) == []
