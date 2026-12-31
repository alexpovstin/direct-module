import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import httpx
import pytest

from direct_module.campaign_draft import DraftRejected, PreviewPolicy, load_package
from direct_module.campaign_live_draft import AUTO, CONFIRM, JOURNAL, DraftApi, execute, plan_for
from direct_module.campaign_write import FIELDS

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "examples/campaign-draft-synthetic.json"


@pytest.fixture
def inputs():
    p = load_package(PACKAGE.read_bytes())
    policy = PreviewPolicy(900001, 900002, frozenset({900003, 900004}), "example.invalid", 2200,
                          date(2026, 12, 31))
    return p, policy, 900005, {"example-image": "synthetic_hash_01"}, {"search-intent": ["утюг"], "network-builders": []}, {"900003": "Synthetic A", "900004": "Synthetic B"}


class MockYandex:
    def __init__(self):
        self.rows = {s: {} for s in FIELDS}
        self.calls = []
        self.next_id = 100
        self.problem = None

    def allocate(self):
        self.next_id += 1
        return self.next_id

    def respond(self, request):
        assert request.url.host == "api.direct.yandex.com" and request.url.path.startswith("/json/v501/")
        assert request.headers["Authorization"] == "Bearer synthetic-not-a-real-token"
        service = request.url.path.rsplit("/", 1)[1]
        body = json.loads(request.content)
        method, params = body["method"], body["params"]
        self.calls.append((service, method, params))
        assert method in {"get", "add", "update"}
        if method == "get":
            if service == "clients":
                client = {"ClientId": 900005, "Login": "fictional", "Currency": "RUB", "Archived": "NO",
                          "Type": "CLIENT", "ForbiddenPlatform": "NONE", "AvailableCampaignTypes": ["UNIFIED_CAMPAIGN"],
                          "VatRate": 22, "Grants": [{"Privilege": "EDIT_CAMPAIGNS", "Value": "YES"}],
                          "Representatives": [{"Login": "fictional", "Role": "CHIEF"}]}
                if self.problem == "account":
                    client["ClientId"] = 99999
                if self.problem == "vat":
                    client["VatRate"] = 20
                result = {"Clients": [client]}
            elif service == "dictionaries":
                result = {"Currencies": [{"Currency": "RUB", "Properties": [{"Name": "MinimumWeeklySpendLimit", "Value": "300000000"}]}],
                          "GeoRegions": [{"GeoRegionId": 900003, "GeoRegionName": "Synthetic A"}, {"GeoRegionId": 900004, "GeoRegionName": "Synthetic B"}],
                          "TimeZones": [{"TimeZone": "Asia/Yekaterinburg"}]}
            elif service == "adimages":
                result = {"AdImages": [] if self.problem == "image" else [{"AdImageHash": "synthetic_hash_01", "Type": "REGULAR"}]}
            else:
                criteria = params["SelectionCriteria"]
                rows = list(self.rows[service].values())
                if "Ids" in criteria:
                    rows = [r for r in rows if r["Id"] in criteria["Ids"]]
                if "AdGroupIds" in criteria:
                    rows = [r for r in rows if r["AdGroupId"] in criteria["AdGroupIds"]]
                result = {FIELDS[service]: rows}
        elif method == "add":
            if self.problem == "timeout":
                raise httpx.ReadTimeout("synthetic timeout", request=request)
            item = params[FIELDS[service]][0]
            rid = self.allocate()
            row = {**item, "Id": rid, "Status": "DRAFT", "State": "OFF"}
            if service == "campaigns":
                row.update(Type="UNIFIED_CAMPAIGN", Currency="RUB", Statistics={"Clicks": 0, "Impressions": 0})
                if self.problem == "active":
                    row.update(Status="ACCEPTED", State="ON")
            elif service == "adgroups":
                row["Type"] = "UNIFIED_AD_GROUP"
                campaign = self.rows["campaigns"][item["CampaignId"]]
                search = campaign["UnifiedCampaign"]["BiddingStrategy"]["Search"]["BiddingStrategyType"] != "SERVING_OFF"
                auto = self.allocate()
                self.rows["keywords"][auto] = {"Id": auto, "AdGroupId": rid, "CampaignId": item["CampaignId"],
                    "Keyword": "---autotargeting", "State": "OFF" if search or self.problem == "network-auto" else "SUSPENDED",
                    "Status": "DRAFT", "AutotargetingSettings": {}}
            elif service == "keywords":
                row["CampaignId"] = self.rows["adgroups"][item["AdGroupId"]]["CampaignId"]
            elif service == "ads":
                assert "TextAd" not in item and "ResponsiveAd" in item
                ad = item["ResponsiveAd"]
                row["Type"] = "RESPONSIVE_AD"
                row["CampaignId"] = self.rows["adgroups"][item["AdGroupId"]]["CampaignId"]
                row["ResponsiveAd"] = {"Titles": [{"Title": t} for t in ad["Titles"]],
                    "Texts": [{"Text": t} for t in ad["Texts"]], "Href": ad["Href"],
                    "AdImages": {"Items": [{"ImageHash": h} for h in ad.get("AdImageHashes", [])]}}
                if self.problem == "ad-mod":
                    row.update(Status="MODERATION")
            self.rows[service][rid] = row
            result = {"AddResults": [{"Id": rid, "Warnings": [{"Code": 1}]} if self.problem == "warning" else {"Id": rid}]}
        else:
            assert service == "keywords" and params["Keywords"][0]["AutotargetingSettings"] == AUTO
            item = params["Keywords"][0]
            row = self.rows[service][item["Id"]]
            assert row["Keyword"] == "---autotargeting"
            row["AutotargetingSettings"] = item["AutotargetingSettings"]
            result = {"UpdateResults": [{"Id": item["Id"]}]}
        return httpx.Response(200, json={"result": result})


def run(inputs, path, fake, confirmation=CONFIRM, hash_override=None):
    with httpx.Client(transport=httpx.MockTransport(fake.respond)) as client:
        api = DraftApi(client, "synthetic-not-a-real-token", None, "fictional", 900005, True)
        return execute(*inputs, api=api, journal_path=path, confirm_hash=hash_override or plan_for(*inputs)["plan_sha256"], confirm=confirmation)


def mutating(fake):
    return [c for c in fake.calls if c[1] != "get"]


def test_exact_draft_path_and_idempotency(inputs, tmp_path):
    fake = MockYandex()
    path = tmp_path / JOURNAL
    result = run(inputs, path, fake)
    assert result["status"] == "draft_verified"
    calls = len(mutating(fake))
    assert calls == 11  # 2 campaigns, 2 groups, 4 keywords, 2 responsive ads, 1 exact auto update
    assert run(inputs, path, fake) == result
    assert len(mutating(fake)) == calls
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM ops WHERE state='verified'").fetchone() == (11,)


@pytest.mark.parametrize("problem", ["account", "vat", "image"])
def test_preflight_failure_has_zero_writes(inputs, tmp_path, problem):
    fake = MockYandex()
    fake.problem = problem
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path / JOURNAL, fake)
    assert not mutating(fake) and not (tmp_path / JOURNAL).exists()


@pytest.mark.parametrize("problem", ["timeout", "active", "warning", "ad-mod", "network-auto"])
def test_ambiguous_or_active_blocks_no_replay(inputs, tmp_path, problem):
    fake = MockYandex()
    fake.problem = problem
    with pytest.raises(Exception):
        run(inputs, tmp_path / JOURNAL, fake)
    count = len(mutating(fake))
    fake.problem = None
    # Network auto off mismatch happens after group verification; same plan may recheck
    # but must not repeat existing adds, and must fail if actual group remains uncertain.
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path / JOURNAL, fake)
    assert len(mutating(fake)) == count


def test_wrong_approval_and_nonlocal_entrypoint(inputs, tmp_path):
    fake = MockYandex()
    with pytest.raises(DraftRejected):
        run(inputs, tmp_path / JOURNAL, fake, confirmation="yes")
    assert not fake.calls
    supplement = tmp_path / "supplement.json"
    supplement.write_text(json.dumps({"image_hashes": inputs[3], "negative_phrases": inputs[4], "region_names": inputs[5]}))
    args = [sys.executable,"-m","direct_module.campaign_live_draft","review",str(PACKAGE),"--supplement",str(supplement),
            "--organization-id","900001","--account-id","900002","--client-id","900005","--region-id","900003",
            "--region-id","900004","--landing-host","example.invalid","--vat-bps","2200"]
    result = subprocess.run(args,cwd=ROOT,capture_output=True,check=True)
    plan = json.loads(result.stdout)
    assert plan["live_write_enabled"] is False and plan["remote_calls"] == 0
    args[3] = "apply"
    blocked = subprocess.run(args,cwd=ROOT,capture_output=True)
    assert blocked.returncode == 2
