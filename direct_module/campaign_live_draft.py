"""Explicitly approved creation of NEW inactive drafts only. Never moderates or starts.

No network at review. Production adapter is exercised with httpx.MockTransport
in tests; actual access requires a separately approved exact local apply.
"""

import argparse
import hashlib
import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from .campaign_draft import (
    API_BASE,
    MAX_PACKAGE_BYTES,
    DraftRejected,
    PreviewPolicy,
    SingleSearchPackage,
    _canonical,
    _reject_duplicate_json_keys,
    load_package,
    load_single_package,
)
from .campaign_write import CLIENT_FIELDS, FIELDS, _resolve, check_target, require, stage
from .errors import ModuleError
from .yandex_common import YandexTransport, response_json
from .yandex_v5 import headers

APP_ID = 0x444D4C44  # separate journal ID
JOURNAL = "campaign-live-draft-journal.sqlite3"
CONFIRM = "CREATE DRAFT ONLY"
SINGLE_CONFIRM = "CREATE ONE SEARCH DRAFT ONLY"
SINGLE_JOURNAL = "campaign-single-search-journal.sqlite3"
AUTO = {"Categories": {"Exact": "YES", "Narrow": "NO", "Alternative": "NO", "Accessory": "NO", "Broader": "NO"},
        "BrandOptions": {"WithoutBrands": "YES", "WithAdvertiserBrand": "YES", "WithCompetitorsBrand": "NO"}}


def plan_for(package, policy, client_id, image_hashes, negatives, region_names):
    p = stage(package, policy, client_id, image_hashes, negatives)
    require(isinstance(region_names, dict) and set(region_names) == {str(r) for r in policy.region_ids}
            and all(isinstance(n, str) and n.strip() == n and n.isprintable() and 1 <= len(n) <= 150 for n in region_names.values()),
            "confirm exact names for all selected region IDs")
    require(all(len(g.ads) <= 3 for c in package.campaigns for g in c.groups),
            "maximum three nonarchived ResponsiveAds per group")
    single = isinstance(package, SingleSearchPackage)
    require(len({c.name for c in package.campaigns}) == (1 if single else 2), "distinct campaign names required")
    if single:
        require(policy.region_ids == frozenset({172}) and policy.vat_bps == 2200
                and region_names == {"172": "Уфа"} and image_hashes == {},
                "single Search requires exact Ufa and VAT 22%, no image")
        phrases = negatives[package.campaigns[0].groups[0].group_id]
        require(len(phrases) == 10 and len({" ".join(p.casefold().split()) for p in phrases}) == 10,
                "single Search requires ten reviewed distinct negative phrases")
        p["expected_existing_campaigns"] = [c.model_dump(mode="json") for c in package.existing_campaigns]
        p["accept_dynamic_places"] = True
    groups = {g.group_id: c.channel for c in package.campaigns for g in c.groups}
    for op in p["operations"]:
        item = op["body_template"]["params"][FIELDS[op["service"]]][0]
        if single and op["service"] == "campaigns":
            item["UnifiedCampaign"]["BiddingStrategy"]["Search"]["PlacementTypes"]["DynamicPlaces"] = "YES"
        if op["service"] == "ads":
            old = item.pop("TextAd")
            responsive = {"Titles": [old["Title"]], "Texts": [old["Text"]], "Href": old["Href"]}
            if "AdImageHash" in old:
                responsive["AdImageHashes"] = [old["AdImageHash"]]
            item["ResponsiveAd"] = responsive
        if op["service"] == "adgroups":
            op["autotargeting"] = groups[op["key"].split(":", 1)[1]]
    p["mode"] = "single_search_draft_review" if single else "draft_only_review"
    p["region_names"] = region_names
    p["allowed_write_methods"] = ["campaigns.add", "adgroups.add", "keywords.add", "ads.add",
                                  "keywords.update: ONLY new group's ---autotargeting"]
    p["live_write_enabled"] = False  # review does not itself authorize anything
    p["note"] = "No moderation, start, resume, payment, bids, delete or archive requests. Existing image hashes only."
    del p["plan_sha256"]
    p["plan_sha256"] = hashlib.sha256(_canonical(p)).hexdigest()
    return p


CAPTURE_SERVICES = {"campaigns", "adgroups", "keywords", "ads", "targeting", "sitelinks", "callouts", "adimages"}
MAX_CAPTURE = 10_000_000


def validate_capture(package, client_id, report_bytes, raw_bytes, *, actual=False):
    """Tie an independently reviewed read-only snapshot and coverage report to the plan."""
    require(isinstance(report_bytes, bytes) and 0 < len(report_bytes) <= MAX_CAPTURE
            and isinstance(raw_bytes, bytes) and 0 < len(raw_bytes) <= MAX_CAPTURE,
            "capture evidence missing or too large")
    require(hashlib.sha256(report_bytes).hexdigest() == package.capture_review_sha256,
            "capture review hash mismatch")
    report = json.loads(report_bytes, object_pairs_hook=_reject_duplicate_json_keys)
    require(set(report) == {"schema_version", "source", "target", "campaigns", "services", "raw_sha256"}
            and report["schema_version"] == 1
            and report["source"] in {"synthetic", "actual_api_readonly"}
            and (not actual or report["source"] == "actual_api_readonly"),
            "capture review source invalid")
    require(report["target"] == {"organization_id": package.organization_id,
            "account_id": package.account_id, "client_id": client_id}, "capture target mismatch")
    expected = [c.model_dump(mode="json") for c in package.existing_campaigns]
    require(report["campaigns"] == expected, "capture campaign metadata mismatch")
    require(report["raw_sha256"] == hashlib.sha256(raw_bytes).hexdigest(), "raw capture hash mismatch")
    raw = json.loads(raw_bytes, object_pairs_hook=_reject_duplicate_json_keys)
    require(isinstance(raw, dict) and isinstance(raw.get("campaigns"), list)
            and all(isinstance(row, dict) for row in raw["campaigns"])
            and len(raw["campaigns"]) == len(expected), "raw campaign capture invalid")
    raw_by_id = {row.get("Id"): row for row in raw["campaigns"]}
    require(all(all(raw_by_id.get(row["Id"], {}).get(k) == v for k, v in row.items())
                for row in expected), "raw campaign metadata mismatch")
    services = report["services"]
    require(isinstance(services, dict) and set(services) == CAPTURE_SERVICES,
            "capture service coverage missing")
    for service, coverage in services.items():
        fields = {"status", "requested", "present", "null", "missing", "unsupported"}
        require(isinstance(coverage, dict) and set(coverage) == fields
                and coverage["status"] in {"complete", "not_applicable", "unsupported"},
                "capture coverage invalid")
        for field in fields - {"status"}:
            values = coverage[field]
            require(isinstance(values, list) and all(isinstance(v, str) and 0 < len(v) <= 150 for v in values),
                    "capture field coverage invalid")
        requested = set(coverage["requested"])
        observed = set(coverage["present"] + coverage["null"] + coverage["missing"] + coverage["unsupported"])
        require(requested == observed, "capture requested fields not accounted for")
        if service in {"campaigns", "adgroups", "keywords", "ads"}:
            require(coverage["status"] == "complete" and "Id" in coverage["present"],
                    "required entity capture incomplete")
    require(set(expected[0]) <= set(services["campaigns"]["present"]), "campaign metadata not reported")
    return report["source"]


class DraftApi:
    def __init__(self, http, token, login, account_login, client_id, own):
        self.transport = YandexTransport(http)
        self.token, self.login, self.account_login, self.client_id, self.own = token, login, account_login, client_id, own

    def call(self, service, method, params, *, principal=False):
        require((method == "get" and service in {*FIELDS, "clients", "dictionaries", "adimages"}) or
                (method == "add" and service in FIELDS) or
                (method == "update" and service == "keywords" and set(params) == {"Keywords"}
                 and len(params["Keywords"]) == 1 and set(params["Keywords"][0]) == {"Id", "AutotargetingSettings"}
                 and params["Keywords"][0]["AutotargetingSettings"] == AUTO), "unsupported API operation")
        require(not principal or (service == "clients" and method == "get"), "unsupported principal request")
        response = self.transport.post(API_BASE + service, headers=headers(self.token, None if principal else self.login),
                                       json={"method": method, "params": params})
        payload = response_json(response, required=response.is_success)
        require(response.is_success and "error" not in payload and isinstance(payload.get("result"), dict),
                "API rejected request or returned invalid response")
        return payload["result"]

    def rows(self, service, params, *, principal=False):
        result = self.call(service, "get", params, principal=principal)
        key = FIELDS.get(service, {"clients": "Clients", "adimages": "AdImages"}.get(service))
        rows = result.get(key)
        require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows) and "LimitedBy" not in result,
                "incomplete, invalid or paginated result")
        return rows

    @staticmethod
    def one(rows):
        require(len(rows) == 1, "expected exactly one API object")
        return rows[0]

    def check_account(self, vat_bps):
        client = self.one(self.rows("clients", {"FieldNames": CLIENT_FIELDS}))
        check = check_target(client, self.client_id, self.account_login, own_route=self.own)
        require(check["edit_grant"] == "YES" and check["currency_rub"] and check["not_archived"]
                and client.get("ForbiddenPlatform") == "NONE", "client grant/currency/platform not confirmed")
        types = client.get("AvailableCampaignTypes", [])
        require(types == "UNIFIED_CAMPAIGN" or (isinstance(types, list) and "UNIFIED_CAMPAIGN" in types),
                "unified campaigns not confirmed")
        # Fail closed if VAT's unit/format is not the expected exact percent value.
        try:
            rate = Decimal(str(client.get("VatRate")))
        except Exception as exc:
            raise DraftRejected("VAT rate missing") from exc
        require(rate.is_finite() and rate == Decimal(vat_bps) / 100, "VAT basis not confirmed")
        if self.own:
            require(check["role"] in {"CHIEF", "DELEGATE"} and client.get("Type") in {"CLIENT", "SUBCLIENT"},
                    "owner token role not confirmed")
        else:
            principal = self.one(self.rows("clients", {"FieldNames": ["Login", "ClientId", "Type", "Representatives"]}, principal=True))
            roles = [r.get("Role") for r in principal.get("Representatives", []) if isinstance(r, dict)
                     and r.get("Login") == principal.get("Login") and r.get("Login")]
            require(principal.get("Type") == "AGENCY" and len(roles) == 1 and roles[0] in {"CHIEF", "DELEGATE"},
                    "agency token role not confirmed")
    def preflight(self, plan, policy):
        self.check_account(policy.vat_bps)
        dictionaries = self.call("dictionaries", "get", {"DictionaryNames": ["Currencies", "GeoRegions", "TimeZones"]})
        currencies = [r for r in dictionaries.get("Currencies", []) if r.get("Currency") == "RUB"]
        properties = self.one(currencies).get("Properties", [])
        minimum = self.one([r for r in properties if r.get("Name") == "MinimumWeeklySpendLimit"]).get("Value")
        require(isinstance(minimum, str) and minimum.isdigit() and int(minimum) > 0 and
                all(b["net_microunits"] >= int(minimum) for b in plan["budgets"]), "minimum budget not confirmed")
        geo = {str(r["GeoRegionId"]): r["GeoRegionName"] for r in dictionaries.get("GeoRegions", [])}
        require(all(geo.get(i) == n for i, n in plan["region_names"].items()), "region name/ID mismatch")
        require(any(r.get("TimeZone") == "Asia/Yekaterinburg" for r in dictionaries.get("TimeZones", [])), "time zone missing")
        hashes = sorted(set(plan["image_hashes"].values()))
        if hashes:
            actual = self.rows("adimages", {"SelectionCriteria": {"AdImageHashes": hashes}, "FieldNames": ["AdImageHash", "Type"]})
            require({r.get("AdImageHash") for r in actual if r.get("Type") in {"REGULAR", "WIDE"}} == set(hashes)
                    and len(actual) == len(hashes), "reviewed account image hashes missing or invalid")

    def mutate(self, service, method, body):
        result = self.call(service, method, body["params"])
        row = self.one(result.get("AddResults" if method == "add" else "UpdateResults", []))
        remote_id = row.get("Id")
        return remote_id, bool(row.get("Warnings") or row.get("Errors"))

    def campaign(self, remote_id, item):
        row = self.one(self.rows("campaigns", {"SelectionCriteria": {"Ids": [remote_id]},
            "FieldNames": ["Id", "Name", "Type", "StartDate", "Status", "State", "Currency", "Statistics", "TimeZone"],
            "UnifiedCampaignFieldNames": ["BiddingStrategy"],
            "UnifiedCampaignSearchStrategyPlacementTypesFieldNames": ["SearchResults", "ProductGallery", "DynamicPlaces", "Maps", "SearchOrganizationList"]}))
        require(all(row.get(k) == v for k, v in {"Id": remote_id, "Name": item["Name"],
                "Type": "UNIFIED_CAMPAIGN", "StartDate": item["StartDate"], "Status": "DRAFT", "State": "OFF",
                "Currency": "RUB", "TimeZone": item["TimeZone"]}.items())
                and row.get("Statistics") == {"Clicks": 0, "Impressions": 0}, "campaign draft/off/zero impressions not proven")
        expected = item["UnifiedCampaign"]["BiddingStrategy"]
        actual = row.get("UnifiedCampaign", {}).get("BiddingStrategy", {})
        for channel in ("Search", "Network"):
            want, have = expected[channel], actual.get(channel, {})
            require(have.get("BiddingStrategyType") == want["BiddingStrategyType"] and
                    all(have.get("PlacementTypes", {}).get(k) == v for k, v in want["PlacementTypes"].items()), "campaign placement mismatch")
            if "WbMaximumClicks" in want:
                require(have.get("WbMaximumClicks", {}).get("WeeklySpendLimit") == want["WbMaximumClicks"]["WeeklySpendLimit"], "weekly budget mismatch")
        return row

    def group(self, remote_id, item):
        row = self.one(self.rows("adgroups", {"SelectionCriteria": {"Ids": [remote_id]},
            "FieldNames": ["Id", "Name", "CampaignId", "RegionIds", "NegativeKeywords", "Type", "Status"],
            "UnifiedAdGroupFieldNames": ["OfferRetargeting"]}))
        require(all(row.get(k) == v for k, v in {"Id": remote_id, "CampaignId": item["CampaignId"],
                "Name": item["Name"], "Type": "UNIFIED_AD_GROUP", "Status": "DRAFT"}.items()) and
                sorted(row.get("RegionIds", [])) == sorted(item["RegionIds"]) and
                sorted((row.get("NegativeKeywords") or {}).get("Items", [])) == sorted(item.get("NegativeKeywords", {}).get("Items", [])) and
                row.get("UnifiedAdGroup", {}).get("OfferRetargeting") == "NO", "group settings mismatch")
        return row

    def keywords(self, criteria):
        return self.rows("keywords", {"SelectionCriteria": criteria,
            "FieldNames": ["Id", "AdGroupId", "CampaignId", "Keyword", "State", "Status"],
            "AutotargetingSettingsCategoriesFieldNames": list(AUTO["Categories"]),
            "AutotargetingSettingsBrandOptionsFieldNames": list(AUTO["BrandOptions"])})

    def autotarget(self, group_id, campaign_id):
        row = self.one([r for r in self.keywords({"AdGroupIds": [group_id]}) if r.get("Keyword") == "---autotargeting"])
        require(row.get("AdGroupId") == group_id and row.get("CampaignId") == campaign_id and
                type(row.get("Id")) is int and row["Id"] > 0, "autotarget parent mismatch")
        return row

    def verify(self, service, remote_id, item):
        if service == "campaigns":
            self.campaign(remote_id, item)
        elif service == "adgroups":
            self.group(remote_id, item)
        elif service == "keywords":
            row = self.one(self.keywords({"Ids": [remote_id]}))
            require(row.get("Id") == remote_id and row.get("AdGroupId") == item["AdGroupId"] and
                    row.get("Keyword") == item["Keyword"] and row.get("Status") == "DRAFT" and row.get("State") == "OFF", "keyword draft mismatch")
        elif service == "ads":
            row = self.one(self.rows("ads", {"SelectionCriteria": {"Ids": [remote_id]},
                "FieldNames": ["Id", "AdGroupId", "CampaignId", "Status", "State", "Type"],
                "ResponsiveAdFieldNames": ["Titles", "Texts", "Href", "AdImages"]}))
            ad, wanted = row.get("ResponsiveAd", {}), item["ResponsiveAd"]
            require(all(row.get(k) == v for k, v in {"Id": remote_id, "AdGroupId": item["AdGroupId"],
                    "Status": "DRAFT", "State": "OFF", "Type": "RESPONSIVE_AD"}.items()) and
                    ad.get("Href") == wanted["Href"] and
                    [t.get("Title") for t in ad.get("Titles", [])] == wanted["Titles"] and
                    [t.get("Text") for t in ad.get("Texts", [])] == wanted["Texts"] and
                    [i.get("ImageHash") for i in (ad.get("AdImages") or {}).get("Items", [])] == wanted.get("AdImageHashes", []),
                    "responsive ad draft or content mismatch")


def _journal(path, *, single=False):
    require(path.name == (SINGLE_JOURNAL if single else JOURNAL) and not path.is_symlink(), "use dedicated journal")
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("PRAGMA application_id").fetchone()[0] == APP_ID and db.execute("PRAGMA user_version").fetchone()[0] == 1, "foreign journal")
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=5)
        require(db.execute("PRAGMA application_id").fetchone()[0] == APP_ID, "journal identity changed")
    else:
        with path.open("xb"):
            pass
        db = sqlite3.connect(path, timeout=5)
        db.executescript(f"""BEGIN IMMEDIATE;PRAGMA application_id={APP_ID};PRAGMA user_version=1;
            CREATE TABLE ops (client INTEGER, op TEXT, plan TEXT, state TEXT, remote_id INTEGER,
                              PRIMARY KEY(client,op));COMMIT;""")
    return db


def _check_existing_campaigns(registered, expected_campaigns):
    require(all(type(r.get("Id")) is int and isinstance(r.get("Name"), str) for r in registered)
            and len({r["Id"] for r in registered}) == len(registered), "invalid campaign catalog")
    by_id = {r["Id"]: r for r in registered}
    for expected in expected_campaigns:
        require(all(by_id.get(expected["Id"], {}).get(k) == v for k, v in expected.items()),
                "reviewed existing campaign changed; stop")


def execute(package, policy, client_id, image_hashes, negatives, region_names, *, api, journal_path, confirm_hash, confirm, capture=None):
    p = plan_for(package, policy, client_id, image_hashes, negatives, region_names)
    single = isinstance(package, SingleSearchPackage)
    require(confirm == (SINGLE_CONFIRM if single else CONFIRM) and confirm_hash == p["plan_sha256"] and api.client_id == client_id, "separate exact approval required")
    if single:
        require(isinstance(capture, tuple) and len(capture) == 2, "capture evidence required")
        validate_capture(package, client_id, *capture)
    api.preflight(p, policy)
    ids = {f"image_asset:{key}": val for key, val in image_hashes.items()}
    campaigns = {}
    objects = []
    autos = []
    with closing(_journal(journal_path, single=single)) as db:
        current = db.execute("SELECT op,plan,state,remote_id FROM ops WHERE client=?", (client_id,)).fetchall()
        require(all(row[1] == confirm_hash and row[2] == "verified" for row in current), "prior plan or uncertainty; no replay")
        existing = {r[0]: r[3] for r in current}
        # Before mutation: read only names and IDs of this target's campaigns to prevent manual/other journal duplicates.
        registered = api.rows("campaigns", {"SelectionCriteria": {},
            "FieldNames": ["Id", "Name", "Type", "Status", "State"] if single else ["Id", "Name"]})
        if single:
            _check_existing_campaigns(registered, p["expected_existing_campaigns"])
            restrictions = api.one(api.rows("clients", {"FieldNames": ["ClientId", "Restrictions"]}))
            require(restrictions.get("ClientId") == client_id, "quota account mismatch")
            limits = restrictions.get("Restrictions", [])
            for element, needed in {
                "CAMPAIGNS_TOTAL_PER_CLIENT": len(registered) + 1,
                "CAMPAIGNS_UNARCHIVED_PER_CLIENT": sum(r.get("State") != "ARCHIVED" for r in registered) + 1,
                "ADGROUPS_TOTAL_PER_CAMPAIGN": 1,
                "ADS_TOTAL_PER_ADGROUP": 1,
                "KEYWORDS_TOTAL_PER_ADGROUP": 9,
            }.items():
                quota = api.one([r for r in limits if r.get("Element") == element]).get("Value")
                require(type(quota) is int and quota >= needed, "quota not confirmed")
        for op in p["operations"]:
            if op["service"] == "campaigns":
                name = op["body_template"]["params"]["Campaigns"][0]["Name"]
                require(all((r.get("Name", "").casefold().strip() != name.casefold().strip() if single else r.get("Name") != name) or r.get("Id") == existing.get(op["key"]) for r in registered), "campaign name already exists; no duplicate add")

        def perform(key, service, method, body, verify):
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT plan,state,remote_id FROM ops WHERE client=? AND op=?", (client_id, key)).fetchone()
            if row:
                db.commit()
                require(row[0] == confirm_hash and row[1] == "verified", "journal conflict or uncertain result; stop")
                rid = row[2]
            else:
                db.execute("INSERT INTO ops VALUES(?,?,?,'reserved',NULL)", (client_id, key, confirm_hash))
                db.commit()
                rid, issue = api.mutate(service, method, body)
                require(type(rid) is int and rid > 0, "unconfirmed result; reservation preserved")
                db.execute("UPDATE ops SET state='created',remote_id=? WHERE client=? AND op=?", (rid, client_id, key))
                db.commit()
                require(not issue, "API warning/error; ID preserved, stop")
            verify(rid)
            db.execute("UPDATE ops SET state='verified' WHERE client=? AND op=?", (client_id, key))
            db.commit()
            return rid

        for op in p["operations"]:
            service, key = op["service"], op["key"]
            body = _resolve(op["body_template"], ids)
            item = body["params"][FIELDS[service]][0]
            # Recheck previously created campaigns still draft/off before every mutation.
            for rid, campaign_item in campaigns.items():
                api.campaign(rid, campaign_item)
            rid = perform(key, service, "add", body, lambda remote: api.verify(service, remote, item))
            ids[key] = rid
            objects.append((service, rid, item))
            if service == "campaigns":
                campaigns[rid] = item
            if service == "adgroups":
                api.campaign(item["CampaignId"], campaigns[item["CampaignId"]])
                auto = api.autotarget(rid, item["CampaignId"])
                autos.append((rid, item["CampaignId"], op["autotargeting"], auto["Id"]))
                if op["autotargeting"] == "network":
                    require(auto.get("State") == "SUSPENDED", "network autotarget off not proven")
                else:
                    require(auto.get("State") == "OFF", "search autotarget state not confirmed")
                    def verify_auto(remote):
                        current = api.autotarget(rid, item["CampaignId"])
                        require(current.get("Id") == remote == auto["Id"] and current.get("AutotargetingSettings") == AUTO
                                and current.get("State") == "OFF", "search autotarget settings mismatch")
                    perform(f"auto:{key}", "keywords", "update", {"params": {"Keywords": [{"Id": auto["Id"], "AutotargetingSettings": AUTO}]}}, verify_auto)
        # Re-read all objects and targeting before reporting success.
        for service, rid, item in objects:
            api.verify(service, rid, item)
        for group_id, campaign_id, channel, auto_id in autos:
            row = api.autotarget(group_id, campaign_id)
            require(row.get("Id") == auto_id and
                    (row.get("State") == "SUSPENDED" if channel == "network" else
                     row.get("State") == "OFF" and row.get("AutotargetingSettings") == AUTO),
                    "final autotarget state mismatch")
        for rid, item in campaigns.items():
            api.campaign(rid, item)
        if single:
            _check_existing_campaigns(api.rows("campaigns", {"SelectionCriteria": {},
                "FieldNames": ["Id", "Name", "Type", "Status", "State"]}), p["expected_existing_campaigns"])
    return {"status": "draft_verified", "operations": len(ids) - len(image_hashes), "moderation_calls": 0, "start_calls": 0}


@contextmanager
def local_api(organization_id, account_id, client_id, api_class=DraftApi):
    from sqlalchemy.orm import Session

    from .catalog import require_grant, require_row
    from .config import Settings
    from .db import open_engine
    from .models import Account, Connection
    from .secrets import EncryptedSecrets

    require(sys.platform == "win32", "apply only on authorized local Windows installation")
    settings = Settings.from_env()
    engine = open_engine(settings.database, read_only=True)
    try:
        with Session(engine) as session, httpx.Client(timeout=15, follow_redirects=False) as http:
            require_grant(session, "local", "get_spending", account_id)
            account = require_row(session, Account, account_id)
            require(account.organization_id == organization_id and account.yandex_client_id == client_id, "local target mismatch")
            require(account.route in {"own", "agency"}, "unsupported local account route")
            connection = require_row(session, Connection, account.connection_id)
            token = EncryptedSecrets(settings.master_key).decrypt(connection.token_ciphertext)
            api = api_class(http, token, None if account.route == "own" else account.login, account.login, client_id, account.route == "own")
            yield api, settings.database.resolve()
    finally:
        engine.dispose()


def local_apply(package, policy, args, image_hashes, negatives, region_names, capture=None):
    single = isinstance(package, SingleSearchPackage)
    require(args.confirm == (SINGLE_CONFIRM if single else CONFIRM) and args.confirm_plan_sha256 == plan_for(package, policy, args.client_id, image_hashes, negatives, region_names)["plan_sha256"], "exact review approval required")
    require(not policy.landing_host.endswith((".invalid", ".example", ".test", ".localhost")) and
            not policy.landing_host.startswith("example."), "placeholder domain forbidden")
    if single:
        require(capture is not None, "actual capture evidence required")
        validate_capture(package, args.client_id, *capture, actual=True)
    with local_api(policy.organization_id, policy.account_id, args.client_id) as (api, db_path):
        return execute(package, policy, args.client_id, image_hashes, negatives, region_names, api=api,
                       journal_path=db_path.with_name(SINGLE_JOURNAL if single else JOURNAL), confirm_hash=args.confirm_plan_sha256, confirm=args.confirm, capture=capture)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Review or separately approve inactive drafts only")
    parser.add_argument("mode", choices=["review", "apply", "review-single", "apply-single"])
    parser.add_argument("package", type=Path)
    parser.add_argument("--supplement", type=Path, required=True)
    parser.add_argument("--organization-id", required=True, type=int)
    parser.add_argument("--account-id", required=True, type=int)
    parser.add_argument("--client-id", required=True, type=int)
    parser.add_argument("--region-id", action="append", type=int, required=True)
    parser.add_argument("--landing-host", required=True)
    parser.add_argument("--vat-bps", type=int, required=True)
    parser.add_argument("--confirm-plan-sha256")
    parser.add_argument("--confirm")
    parser.add_argument("--capture-report", type=Path)
    parser.add_argument("--capture-raw", type=Path)
    args = parser.parse_args(argv)
    try:
        with args.package.open("rb") as handle:
            package = (load_single_package if args.mode.endswith("-single") else load_package)(handle.read(MAX_PACKAGE_BYTES + 1))
        with args.supplement.open("rb") as handle:
            raw = handle.read(MAX_PACKAGE_BYTES + 1)
        require(len(raw) <= MAX_PACKAGE_BYTES, "supplement exceeds size limit")
        supplement = json.loads(raw, object_pairs_hook=_reject_duplicate_json_keys)
        require(set(supplement) == {"image_hashes", "negative_phrases", "region_names"}, "invalid supplement")
        policy = PreviewPolicy(args.organization_id, args.account_id, frozenset(args.region_id), args.landing_host,
                               args.vat_bps, datetime.now(ZoneInfo("Europe/Moscow")).date())
        values = (supplement["image_hashes"], supplement["negative_phrases"], supplement["region_names"])
        capture = None
        if isinstance(package, SingleSearchPackage):
            require(args.capture_report is not None and args.capture_raw is not None, "capture evidence required")
            with args.capture_report.open("rb") as handle:
                report_data = handle.read(MAX_CAPTURE + 1)
            with args.capture_raw.open("rb") as handle:
                raw_data = handle.read(MAX_CAPTURE + 1)
            capture = (report_data, raw_data)
            validate_capture(package, args.client_id, *capture, actual=args.mode == "apply-single")
        result = plan_for(package, policy, args.client_id, *values) if args.mode.startswith("review") else local_apply(package, policy, args, *values, capture=capture)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except DraftRejected as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)[:160]}), file=sys.stderr)
        return 2
    except ModuleError as exc:
        print(json.dumps({"status": "blocked", "reason": exc.code}), file=sys.stderr)
        return 2
    except Exception:
        # No raw errors, token, account login or remote IDs in shared logs.
        print(json.dumps({"status": "blocked", "note": "inspect local journal; no automatic retry"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
