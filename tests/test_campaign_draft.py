import hashlib
import json
import socket
import subprocess
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError

from direct_module.campaign_draft import DraftRejected, PreviewPolicy, load_package, preview

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "campaign-draft-synthetic.json"
POLICY = PreviewPolicy(
    900001, 900002, frozenset({900003, 900004}), "example.invalid", 2200, date(2026, 12, 31)
)
CLI = [
    sys.executable,
    "-m",
    "direct_module.campaign_draft",
    str(SAMPLE),
    "--organization-id",
    "900001",
    "--account-id",
    "900002",
    "--region-id",
    "900003",
    "--region-id",
    "900004",
    "--landing-host",
    "example.invalid",
    "--vat-bps",
    "2200",
]


def data():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def encoded(value):
    return json.dumps(value, ensure_ascii=False).encode()


def test_preview_has_deterministic_keys_and_correct_budget_and_placements():
    package = load_package(SAMPLE.read_bytes())
    result = preview(package, POLICY)
    assert result == preview(load_package(encoded(data())), POLICY)
    payload = {key: value for key, value in result.items() if key != "plan_sha256"}
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    assert hashlib.sha256(canonical).hexdigest() == result["plan_sha256"]
    assert result["remote_calls"] == 0 and not result["executable"]
    assert len(result["operations"]) == 10
    keys = [operation["key"] for operation in result["operations"]]
    assert len(keys) == len(set(keys))
    assert all(not op["sendable"] and op["method"] == "add" for op in result["operations"])
    assert sum(budget["gross_kopecks"] for budget in result["budgets"]) == 2_000_000
    assert [b["net_microunits"] for b in result["budgets"]] == [6_557_370_000, 9_836_060_000]
    campaigns = [
        op["body_template"]["params"]["Campaigns"][0]
        for op in result["operations"]
        if op["service"] == "campaigns"
    ]
    assert (
        campaigns[0]["UnifiedCampaign"]["BiddingStrategy"]["Network"]["BiddingStrategyType"]
        == "SERVING_OFF"
    )
    assert (
        campaigns[1]["UnifiedCampaign"]["BiddingStrategy"]["Search"]["BiddingStrategyType"]
        == "SERVING_OFF"
    )
    for campaign in campaigns:
        strategy = campaign["UnifiedCampaign"]["BiddingStrategy"]
        assert strategy["Search"]["PlacementTypes"]["Maps"] == "NO"
        assert strategy["Network"]["PlacementTypes"]["Maps"] == "NO"
    ads = [
        op["body_template"]["params"]["Ads"][0]
        for op in result["operations"]
        if op["service"] == "ads"
    ]
    assert all(isinstance(a["AdGroupId"], dict) for a in ads)
    assert ads[1]["TextAd"]["AdImageHash"] == {"$unresolved": "image_asset:example-image"}
    assert parse_qs(urlsplit(ads[0]["TextAd"]["Href"]).query)["utm_campaign"] == ["search-ufa"]
    assert parse_qs(urlsplit(ads[1]["TextAd"]["Href"]).query)["utm_content"] == [
        "network-builders.network-creative-01"
    ]


def test_changed_package_and_policy_get_new_digest():
    value = data()
    original = preview(load_package(encoded(value)), POLICY)
    value["campaigns"][0]["groups"][0]["ads"][0]["title"] = "Аренда парогенератора"
    assert preview(load_package(encoded(value)), POLICY)["plan_sha256"] != original["plan_sha256"]
    alternate = PreviewPolicy(
        900001, 900002, POLICY.region_ids, POLICY.landing_host, 2000, POLICY.as_of
    )
    assert (
        preview(load_package(SAMPLE.read_bytes()), alternate)["plan_sha256"]
        != original["plan_sha256"]
    )


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(mode="launch"),
        lambda p: p.update(schema_version=True),
        lambda p: p.update(schema_version="1"),
        lambda p: p.update(account_id="900002"),
        lambda p: p.update(oauth_token="synthetic-secret"),
        lambda p: p["campaigns"][0].update(weekly_budget_gross_kopecks=800001),
        lambda p: p["campaigns"][1].update(channel="search"),
        lambda p: p["campaigns"][0]["groups"][0].update(region_ids=[0]),
        lambda p: p["campaigns"][0]["groups"][0].update(region_ids=[True]),
        lambda p: p["campaigns"][0]["groups"][0].update(keywords=[]),
        lambda p: p["campaigns"][0]["groups"][0].update(keywords=["бетон", " Бетон "]),
        lambda p: p["campaigns"][0]["groups"][0].update(keywords=["---autotargeting"]),
        lambda p: p["campaigns"][0]["groups"][0]["ads"][0].update(title="А" * 57),
        lambda p: p["campaigns"][0]["groups"][0]["ads"][0].update(title="А" * 23),
        lambda p: p["campaigns"][0]["groups"][0]["ads"][0].update(
            landing_url="https://example.invalid/ufa/?utm_source=x"
        ),
        lambda p: p["campaigns"][0]["groups"][0]["ads"][0].update(
            landing_url="https://example.invalid@other.invalid/ufa/"
        ),
        lambda p: p["campaigns"][1]["groups"][0]["ads"][0].update(landing_id="ufa-rent"),
        lambda p: p["campaigns"][1]["groups"][0]["ads"][0].update(creative_id="search-creative-01"),
        lambda p: p["campaigns"][1]["groups"][0]["ads"][0].update(image_asset_id=None),
        lambda p: p["campaigns"][1]["groups"][0]["ads"][0].update(ad_id="search-01"),
        lambda p: p["campaigns"][1]["groups"][0].update(group_id="search-intent"),
        lambda p: p["campaigns"][1].update(campaign_id="search-ufa"),
        lambda p: p["campaigns"].pop(),
    ],
)
def test_invalid_input_rejected(mutation):
    value = data()
    mutation(value)
    with pytest.raises(ValidationError):
        load_package(encoded(value))


@pytest.mark.parametrize(
    "policy",
    [
        PreviewPolicy(1, 900002, POLICY.region_ids, POLICY.landing_host, 2200, POLICY.as_of),
        PreviewPolicy(900001, 1, POLICY.region_ids, POLICY.landing_host, 2200, POLICY.as_of),
        PreviewPolicy(900001, 900002, frozenset({900003}), POLICY.landing_host, 2200, POLICY.as_of),
        PreviewPolicy(900001, 900002, POLICY.region_ids, "wrong.invalid", 2200, POLICY.as_of),
        PreviewPolicy(900001, 900002, POLICY.region_ids, POLICY.landing_host, -1, POLICY.as_of),
        PreviewPolicy(
            900001, 900002, POLICY.region_ids, POLICY.landing_host, 2200, date(2100, 1, 1)
        ),
    ],
)
def test_wrong_local_policy_rejects_all(policy):
    with pytest.raises(DraftRejected):
        preview(load_package(SAMPLE.read_bytes()), policy)


def test_duplicate_json_keys_and_invalid_json_fail():
    for raw in [b'{"schema_version":1,"schema_version":1}', b"unclosed"]:
        with pytest.raises(DraftRejected):
            load_package(raw)


def test_cli_success_and_error_are_separate_and_no_send_or_raw_token():
    result = subprocess.run(CLI, capture_output=True, check=False)
    assert result.returncode == 0 and json.loads(result.stdout)["remote_calls"] == 0
    summary = subprocess.run([*CLI, "--summary"], capture_output=True, check=False)
    assert summary.returncode == 0
    assert "ПРЕДПРОСМОТР" in summary.stdout.decode("utf-8")
    assert "Операций в плане: 10" in summary.stdout.decode("utf-8")
    mismatch = subprocess.run([*CLI, "--account-id", "42"], capture_output=True, check=False)
    assert mismatch.returncode == 2 and not mismatch.stdout
    assert json.loads(mismatch.stderr)["status"] == "rejected"


def test_preview_without_network_and_size_bound(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("network call in offline preview")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    assert preview(load_package(SAMPLE.read_bytes()), POLICY)["remote_calls"] == 0
    with pytest.raises(DraftRejected, match="size limit"):
        load_package(b"x" * 500_001)


def test_extra_field_does_not_print_secret(tmp_path):
    value = data()
    value["oauth_token"] = "sensitive-material-never-output"
    other = tmp_path / "bad.json"
    other.write_bytes(encoded(value))
    cmd = [*CLI[:3], str(other), *CLI[4:]]
    result = subprocess.run(cmd, capture_output=True, check=False)
    assert result.returncode == 2 and not result.stdout
    assert b"sensitive-material-never-output" not in result.stderr
    assert json.loads(result.stderr)["status"] == "rejected"
