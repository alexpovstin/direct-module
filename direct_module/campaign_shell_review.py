"""One campaign shell dry-run and synthetic-only journal exercise. No API transport."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

CONFIRM = "CREATE ONE SEARCH SHELL ONLY"
JOURNAL = "single-shell-synthetic.sqlite3"
MOSCOW = timezone(timedelta(hours=3))
FIELDS = {"Id", "Name", "Type", "Status", "State"}
MAX_BYTES = 100_000


class ShellRejected(ValueError):
    """Fixed local reason codes."""


def need(valid, code):
    if not valid:
        raise ShellRejected(code)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pairs(items):
    result = {}
    for key, value in items:
        need(key not in result, "duplicate_json")
        result[key] = value
    return result


def decode(raw):
    need(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "input_size")
    def invalid(_):
        raise ShellRejected("invalid_json")
    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
    except (UnicodeError, RecursionError, json.JSONDecodeError):
        raise ShellRejected("invalid_json") from None
    need(isinstance(value, dict), "invalid_json")
    return value


def positive(value):
    return type(value) is int and 0 < value < 2**63


def hex_value(value, length):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{%d}" % length, value) is not None


def day(value):
    need(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "invalid_date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ShellRejected("invalid_date") from None


def name_key(value):
    need(isinstance(value, str) and value == value.strip() and 0 < len(value) <= 255
         and value.isprintable(), "invalid_name")
    return " ".join(value.casefold().split())


def existing_rows(rows):
    need(isinstance(rows, list) and len(rows) == 3, "existing_scope")
    keys = set()
    ids = set()
    for r in rows:
        need(isinstance(r, dict) and set(r) == FIELDS and positive(r["Id"])
             and r["Id"] not in ids and (r["Type"], r["Status"], r["State"]) ==
             ("UNIFIED_CAMPAIGN", "DRAFT", "OFF"), "existing_scope")
        key = name_key(r["Name"])
        need(key not in keys, "existing_name_ambiguous")
        ids.add(r["Id"])
        keys.add(key)
    return sorted(rows, key=lambda r: r["Id"])


def review(package):
    """Exact proposed payload, separate from owner authorization or live eligibility."""
    need(isinstance(package, dict) and set(package) == {
        "schema_version", "target", "review_revision", "source_manifest_sha256", "capture_report_sha256",
        "capture_source", "existing_campaigns", "name", "review_day", "hold_start",
        "gross_kopecks", "vat_bps", "accept_dynamic_places", "acknowledge_unknown_targeting"}
        and type(package["schema_version"]) is int and package["schema_version"] == 1, "package_shape")
    target = package["target"]
    need(isinstance(target, dict) and set(target) == {"organization_id", "account_id", "client_id"}
         and all(positive(v) for v in target.values()), "target_invalid")
    need(hex_value(package["review_revision"], 40) and hex_value(package["source_manifest_sha256"], 64)
         and hex_value(package["capture_report_sha256"], 64), "evidence_binding")
    need(package["capture_source"] in {"synthetic", "actual_api_readonly_partial"}
         and package["acknowledge_unknown_targeting"] is True, "unknown_coverage")
    old = existing_rows(package["existing_campaigns"])
    name = package["name"]
    need(name_key(name) not in {name_key(r["Name"]) for r in old}, "duplicate_name")
    reviewed = day(package["review_day"])
    hold = day(package["hold_start"])
    need(hold >= reviewed + timedelta(days=7), "hold_too_short")
    gross, vat = package["gross_kopecks"], package["vat_bps"]
    need(type(gross) is int and gross == 120_000 and type(vat) is int and vat == 2200,
         "budget_requires_new_contract")
    # Floor at kopeck precision, never exceed the approved gross ceiling.
    net = (gross * 10000 // (10000 + vat)) * 10000
    need(package["accept_dynamic_places"] is True, "placement_review_required")
    placements = {"SearchResults": "YES", "ProductGallery": "NO", "DynamicPlaces": "YES",
                  "Maps": "NO", "SearchOrganizationList": "NO"}
    obj = {"Name": name, "StartDate": hold.isoformat(), "UnifiedCampaign": {"BiddingStrategy": {
        "Search": {"BiddingStrategyType": "WB_MAXIMUM_CLICKS",
                   "WbMaximumClicks": {"WeeklySpendLimit": net}, "PlacementTypes": placements},
        "Network": {"BiddingStrategyType": "SERVING_OFF"}}}}
    plan = {"mode": "single_shell_review", "source_package_sha256": sha(encode(package)),
            "target": target, "review_revision": package["review_revision"],
            "source_manifest_sha256": package["source_manifest_sha256"],
            "capture_report_sha256": package["capture_report_sha256"],
            "capture_source": package["capture_source"], "existing_campaigns": old,
            "review_day": reviewed.isoformat(), "gross_kopecks": gross, "vat_bps": vat,
            "net_microunits": net, "unknown_targeting_acknowledged": True,
            "operation": {"service": "campaigns", "body": {"method": "add", "params": {"Campaigns": [obj]}}},
            "expected_readback": {"Type": "UNIFIED_CAMPAIGN", "Status": "DRAFT", "State": "OFF"},
            "live_write_enabled": False, "sendable": False, "remote_calls": 0}
    plan["plan_sha256"] = sha(encode(plan))
    return plan


def clock_value(value):
    need(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None,
         "clock_invalid")
    return value.astimezone(UTC)


def fresh_snapshot(plan, snapshot, now):
    """Only synthetic preflight accepted. Actual access requires a separately approved implementation."""
    need(isinstance(snapshot, dict) and set(snapshot) == {
        "source", "plan_sha256", "checked_at", "target", "client", "existing_campaigns", "name_scope",
        "name_catalog", "scope_approved", "catalog_complete", "uncertain", "minimum_weekly_net_micros"}
        and snapshot["source"] == "synthetic" and plan["capture_source"] == "synthetic"
        and snapshot["plan_sha256"] == plan["plan_sha256"] and snapshot["target"] == plan["target"]
        and snapshot["scope_approved"] is True and snapshot["catalog_complete"] is True
        and snapshot["uncertain"] is False
        and snapshot["name_scope"] == "same_client_minimal_name_catalog", "fresh_scope_invalid")
    now = clock_value(now)
    try:
        checked = clock_value(datetime.fromisoformat(snapshot["checked_at"]))
    except (ValueError, TypeError):
        raise ShellRejected("clock_invalid") from None
    need(timedelta(0) <= now-checked <= timedelta(minutes=5)
         and now.astimezone(MOSCOW).date() == day(plan["review_day"]), "fresh_scope_expired")
    need(existing_rows(snapshot["existing_campaigns"]) == plan["existing_campaigns"], "existing_changed")
    client = snapshot["client"]
    need(isinstance(client, dict) and set(client) == {
        "ClientId", "Currency", "Archived", "Role", "edit_grant", "vat_bps", "total",
        "unarchived", "max_total", "max_unarchived"}
        and client["ClientId"] == plan["target"]["client_id"] and client["Currency"] == "RUB"
        and client["Archived"] == "NO" and client["Role"] in {"CHIEF", "DELEGATE"}
        and client["edit_grant"] == "YES" and client["vat_bps"] == plan["vat_bps"], "client_unverified")
    need(all(type(client[x]) is int and client[x] >= 0 for x in
             ("total", "unarchived", "max_total", "max_unarchived"))
         and 3 <= client["unarchived"] <= client["total"]
         and client["total"] < client["max_total"] and client["unarchived"] < client["max_unarchived"],
         "quota_unverified")
    catalog = snapshot["name_catalog"]
    need(isinstance(catalog, list) and len(catalog) == client["total"], "name_catalog_incomplete")
    keys = [name_key(n) for n in catalog]
    need(all(keys.count(name_key(r["Name"])) == 1 for r in plan["existing_campaigns"]), "name_catalog_incomplete")
    obj = plan["operation"]["body"]["params"]["Campaigns"][0]
    need(name_key(obj["Name"]) not in keys, "duplicate_name")
    minimum = snapshot["minimum_weekly_net_micros"]
    need(positive(minimum) and minimum <= plan["net_microunits"], "minimum_unverified")
    need(day(obj["StartDate"]) >= now.astimezone(MOSCOW).date()+timedelta(days=7), "hold_too_short")


def observed_shell(plan, item_id, evidence):
    """Exact created ID and explicit inactive state; unknown data blocks next steps."""
    need(isinstance(evidence, dict) and set(evidence) ==
         {"target", "campaign", "groups", "existing_campaigns", "uncertain"}
         and evidence["target"] == plan["target"] and evidence["uncertain"] is False
         and evidence["groups"] == [] and existing_rows(evidence["existing_campaigns"]) == plan["existing_campaigns"],
         "readback_scope")
    row = evidence["campaign"]
    expected = plan["operation"]["body"]["params"]["Campaigns"][0]
    need(isinstance(row, dict) and row.get("Id") == item_id
         and row.get("Name") == expected["Name"] and row.get("StartDate") == expected["StartDate"]
         and row.get("Currency") == "RUB"
         and all(row.get(k) == v for k, v in plan["expected_readback"].items()), "readback_inactive")
    strategy = row.get("UnifiedCampaign", {}).get("BiddingStrategy", {})
    expect = expected["UnifiedCampaign"]["BiddingStrategy"]
    search, network = strategy.get("Search"), strategy.get("Network")
    need(isinstance(search, dict) and isinstance(network, dict)
         and search.get("BiddingStrategyType") == "WB_MAXIMUM_CLICKS"
         and isinstance(search.get("WbMaximumClicks"), dict)
         and search["WbMaximumClicks"].get("WeeklySpendLimit") == plan["net_microunits"]
         and search.get("PlacementTypes") == expect["Search"]["PlacementTypes"]
         and network.get("BiddingStrategyType") == "SERVING_OFF", "readback_strategy")
    statistics = row.get("Statistics")
    need(isinstance(statistics, dict) and statistics.get("Impressions") == 0
         and type(statistics.get("Impressions")) is int and statistics.get("Clicks") == 0
         and type(statistics.get("Clicks")) is int, "delivery_unknown")


SCHEMA = """CREATE TABLE shell_ops (
    client_id INTEGER NOT NULL, name_norm TEXT NOT NULL, plan_sha TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('reserved','created','verified')), remote_id INTEGER,
    PRIMARY KEY (client_id, name_norm))"""


def open_journal(path):
    path = Path(path)
    need(path.name == JOURNAL and not path.is_symlink() and path.parent.is_dir()
         and not path.parent.is_symlink(), "journal_path")
    existed = path.exists()
    # Existing unknown database is not migrated or written. Reserve a new synthetic file exclusively.
    if not existed:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)
    try:
        if existed:
            rows = db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'").fetchall()
            need(rows == [("shell_ops", SCHEMA)] and db.execute("PRAGMA user_version").fetchone() == (1,),
                 "journal_schema")
        else:
            with db:
                db.execute(SCHEMA)
                db.execute("PRAGMA user_version=1")
        return db
    except Exception:
        db.close()
        raise


def synthetic_apply(package, adapter, *, journal, approval_sha, confirmation, revision, now):
    """Exercised only with a synthetic adapter; no actual transport in this module."""
    plan = review(package)
    need(getattr(adapter, "synthetic", False) is True and package["capture_source"] == "synthetic"
         and confirmation == CONFIRM and approval_sha == plan["plan_sha256"]
         and revision == plan["review_revision"], "synthetic_consent_required")
    obj = plan["operation"]["body"]["params"]["Campaigns"][0]
    name = name_key(obj["Name"])
    identity = (plan["target"]["client_id"], name)
    now = clock_value(now)
    with closing(open_journal(Path(journal).absolute())) as db:
        row = db.execute("SELECT plan_sha,state,remote_id FROM shell_ops WHERE client_id=? AND name_norm=?",
                         identity).fetchone()
        if row:
            need(row[0] == approval_sha and row[1] == "verified" and positive(row[2]), "existing_reservation")
            return {"status": "historical_verified", "remote_id": row[2], "live_write_enabled": False}
        fresh_snapshot(plan, adapter.preflight(plan), now)
        with db:
            db.execute("INSERT INTO shell_ops VALUES (?, ?, ?, 'reserved', NULL)", (*identity, approval_sha))
        # One synthetic add only; exception leaves reservation. No retry.
        result = adapter.add_shell(plan["operation"])
        need(isinstance(result, dict) and set(result) == {"AddResults"}
             and isinstance(result["AddResults"], list) and len(result["AddResults"]) == 1
             and isinstance(result["AddResults"][0], dict), "add_unconfirmed")
        item = result["AddResults"][0]
        item_id = item.get("Id")
        need(positive(item_id) and item_id not in {r["Id"] for r in plan["existing_campaigns"]}, "add_unconfirmed")
        with db:
            need(db.execute("UPDATE shell_ops SET state='created', remote_id=? WHERE client_id=? AND name_norm=? "
                            "AND state='reserved' AND plan_sha=?", (item_id, *identity, approval_sha)).rowcount == 1,
                 "journal_transition")
        need(set(item) <= {"Id", "Errors", "Warnings"}
             and all(key not in item or item[key] == [] for key in ("Errors", "Warnings")),
             "add_warning_or_error")
        observed_shell(plan, item_id, adapter.read_created(item_id))
        with db:
            need(db.execute("UPDATE shell_ops SET state='verified' WHERE client_id=? AND name_norm=? "
                            "AND state='created' AND remote_id=? AND plan_sha=?",
                            (*identity, item_id, approval_sha)).rowcount == 1, "journal_transition")
        return {"status": "synthetic_shell_verified", "remote_id": item_id, "live_write_enabled": False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("package", type=Path)
    p.add_argument("--summary", action="store_true")
    args = p.parse_args(argv)
    try:
        with args.package.open("rb") as f:
            plan = review(decode(f.read(MAX_BYTES+1)))
        if args.summary:
            print(json.dumps({"result": "proposal_only", "operations": 1, "remote_calls": 0,
                              "live_write_enabled": False, "sendable": False,
                              "plan_sha256": plan["plan_sha256"]}))
        else:
            print(json.dumps(plan, ensure_ascii=False, sort_keys=True))
        return 0
    except ShellRejected as exc:
        print(json.dumps({"result": "blocked", "reason": str(exc), "remote_calls": 0}))
    except (OSError, ValueError, TypeError, KeyError):
        print('{"result":"blocked","reason":"invalid_package","remote_calls":0}')
    return 2


if __name__ == "__main__":
    sys.exit(main())
