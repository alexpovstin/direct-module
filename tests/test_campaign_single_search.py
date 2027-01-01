import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import date

import httpx
import pytest
from test_campaign_live_draft import ROOT, MockYandex, mutating

from direct_module.campaign_draft import (
    DraftRejected,
    PreviewPolicy,
    load_package,
    load_single_package,
)
from direct_module.campaign_live_draft import (
    SINGLE_CONFIRM,
    SINGLE_JOURNAL,
    DraftApi,
    execute,
    plan_for,
)

PACKAGE = ROOT / "examples/campaign-single-search-synthetic.json"
SUPPLEMENT = ROOT / "examples/campaign-single-search-supplement-synthetic.json"
CAPTURE_REPORT = ROOT / "examples/campaign-single-search-capture-report-synthetic.json"
CAPTURE_RAW = ROOT / "examples/campaign-single-search-capture-raw-synthetic.json"

@pytest.fixture
def single():
    package = load_single_package(PACKAGE.read_bytes())
    policy = PreviewPolicy(900001, 900002, frozenset({172}), "example.invalid", 2200, date(2027, 1, 1))
    s = json.loads(SUPPLEMENT.read_bytes())
    return package, policy, 900005, s["image_hashes"], s["negative_phrases"], s["region_names"]


class SingleFake(MockYandex):
    def __init__(self, package):
        super().__init__()
        self.rows["campaigns"] = {r.Id: r.model_dump() for r in package.existing_campaigns}
        self.quota = 100

    def respond(self, request):
        result = super().respond(request)
        body = result.json()
        service = request.url.path.rsplit("/", 1)[1]
        if service == "dictionaries":
            body["result"]["GeoRegions"] = [{"GeoRegionId": 172, "GeoRegionName": "Уфа"}]
        if service == "clients":
            body["result"]["Clients"][0]["Restrictions"] = [
                {"Element": e, "Value": self.quota}
                for e in ("CAMPAIGNS_TOTAL_PER_CLIENT", "CAMPAIGNS_UNARCHIVED_PER_CLIENT",
                          "ADGROUPS_TOTAL_PER_CAMPAIGN", "ADS_TOTAL_PER_ADGROUP", "KEYWORDS_TOTAL_PER_ADGROUP")]
        return httpx.Response(200, json=body)


def run(single, path, fake, confirm=SINGLE_CONFIRM, plan_hash=None):
    with httpx.Client(transport=httpx.MockTransport(fake.respond)) as http:
        api = DraftApi(http, "synthetic-not-a-real-token", None, "fictional", 900005, True)
        return execute(*single, api=api, journal_path=path,
                       confirm_hash=plan_hash or plan_for(*single)["plan_sha256"], confirm=confirm,
                       capture=(CAPTURE_REPORT.read_bytes(), CAPTURE_RAW.read_bytes()))


def test_separate_contract(single):
    with pytest.raises(ValueError):
        load_package(PACKAGE.read_bytes())
    plan = plan_for(*single)
    assert plan["mode"] == "single_search_draft_review"
    assert plan["budgets"] == [{"channel":"search","gross_kopecks":120000,"net_microunits":983600000}]
    assert len(plan["operations"]) == 11
    assert plan["remote_calls"] == 0 and not plan["live_write_enabled"]
    strategy = plan["operations"][0]["body_template"]["params"]["Campaigns"][0]["UnifiedCampaign"]["BiddingStrategy"]
    assert strategy["Search"]["PlacementTypes"]["DynamicPlaces"] == "YES"
    assert strategy["Network"]["BiddingStrategyType"] == "SERVING_OFF"
    ad = plan["operations"][-1]["body_template"]["params"]["Ads"][0]["ResponsiveAd"]
    assert "AdImageHashes" not in ad
    raw = json.loads(PACKAGE.read_bytes())
    raw["campaigns"][0]["weekly_budget_gross_kopecks"] += 1
    with pytest.raises(ValueError):
        load_single_package(json.dumps(raw).encode())


def test_single_mock_exact_and_idempotent(single, tmp_path):
    fake = SingleFake(single[0])
    path = tmp_path / SINGLE_JOURNAL
    before = dict(fake.rows["campaigns"])
    assert run(single, path, fake)["status"] == "draft_verified"
    assert len(mutating(fake)) == 12
    assert all(c[0] != "adimages" for c in fake.calls)
    assert {c[1] for c in mutating(fake)} == {"add", "update"}
    assert all(fake.rows["campaigns"][k] == v for k,v in before.items())
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM ops WHERE state='verified'").fetchone() == (12,)
    assert run(single, path, fake)["status"] == "draft_verified"
    assert len(mutating(fake)) == 12


@pytest.mark.parametrize("problem", ["duplicate", "changed", "quota", "account", "vat", "approval"])
def test_preflight_block(single, tmp_path, problem):
    fake = SingleFake(single[0])
    if problem == "duplicate":
        fake.rows["campaigns"][900999] = {"Id":900999,"Name":single[0].campaigns[0].name.upper()}
    if problem == "changed":
        fake.rows["campaigns"][900010]["Status"] = "ACCEPTED"
    if problem == "quota":
        fake.quota = 1
    if problem in {"account","vat"}:
        fake.problem = problem
    with pytest.raises(DraftRejected):
        run(single, tmp_path/SINGLE_JOURNAL, fake, confirm="yes" if problem == "approval" else SINGLE_CONFIRM)
    assert not mutating(fake)


def test_timeout_reservation_no_retry(single, tmp_path):
    fake = SingleFake(single[0])
    fake.problem = "timeout"
    path = tmp_path/SINGLE_JOURNAL
    with pytest.raises(Exception):
        run(single,path,fake)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT state,remote_id FROM ops").fetchone() == ("reserved",None)
    fake.problem = None
    with pytest.raises(DraftRejected):
        run(single,path,fake)
    assert len(mutating(fake)) == 1


def test_cli_review_and_apply_guard(single):
    args = [sys.executable,"-m","direct_module.campaign_live_draft","review-single",str(PACKAGE),
            "--supplement",str(SUPPLEMENT),"--capture-report",str(CAPTURE_REPORT),"--capture-raw",str(CAPTURE_RAW),"--organization-id","900001","--account-id","900002",
            "--client-id","900005","--region-id","172","--landing-host","example.invalid","--vat-bps","2200"]
    result = subprocess.run(args,cwd=ROOT,capture_output=True,check=True)
    plan = json.loads(result.stdout)
    assert plan["mode"] == "single_search_draft_review" and plan["remote_calls"] == 0
    args[3] = "apply-single"
    assert subprocess.run(args,cwd=ROOT,capture_output=True).returncode == 2


def test_capture_binding(single):
    from direct_module.campaign_live_draft import validate_capture
    package = single[0]
    with pytest.raises(DraftRejected):
        validate_capture(package, 900005, CAPTURE_REPORT.read_bytes(), b"changed")
    with pytest.raises(DraftRejected):
        validate_capture(package, 900005, CAPTURE_REPORT.read_bytes(), CAPTURE_RAW.read_bytes(), actual=True)
    with pytest.raises(DraftRejected):
        validate_capture(package, 999999, CAPTURE_REPORT.read_bytes(), CAPTURE_RAW.read_bytes())

def test_capture_fixture_preserves_exact_bytes(single):
    from direct_module.campaign_live_draft import validate_capture

    package = single[0]
    report = CAPTURE_REPORT.read_bytes()
    raw = CAPTURE_RAW.read_bytes()
    assert b"\r\n" not in report and b"\r\n" not in raw
    assert validate_capture(package, 900005, report, raw) == "synthetic"
    with pytest.raises(DraftRejected, match="capture review hash mismatch"):
        validate_capture(package, 900005, report.replace(b"\n", b"\r\n"), raw)
    with pytest.raises(DraftRejected, match="raw capture hash mismatch"):
        validate_capture(package, 900005, report, raw.replace(b"\n", b"\r\n"))

