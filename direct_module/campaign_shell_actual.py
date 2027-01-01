"""One explicitly reviewed shell; exact local binding, fail closed, no follow-up writes."""
import argparse
import json
import re
import sys
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT

from .campaign_shell_review import (
    FIELDS,
    MOSCOW,
    ShellRejected,
    day,
    decode,
    encode,
    existing_rows,
    hex_value,
    name_key,
    need,
    observed_shell,
    pairs,
    positive,
    review,
    sha,
)
from .capture_private_files import make_private_dir, write_private

BASE = "https://api.direct.yandex.com/json/v501/"
REVIEW_REV = "c53a3de656cd91879649462020d54f6ef98ec098"
CONFIRM = "CREATE ONE SEARCH SHELL ONLY"
CLIENT_FIELDS = "ClientId Login Archived Currency Grants VatRate ForbiddenPlatform AvailableCampaignTypes Type Restrictions Representatives".split()
STATES = {"ARCHIVED", "CONVERTED", "ENDED", "OFF", "ON", "SUSPENDED"}
CAT_FIELDS = ["Id", "Name", "State"]
OLD_FIELDS = sorted(FIELDS)
PLACEMENTS = ["SearchResults", "ProductGallery", "DynamicPlaces", "Maps", "SearchOrganizationList"]
MAX_RAW = 1_000_000
MAX_CALLS = 10
BASE_LOCAL = Path(r"F:\projects\_test-runs")


def selection(ids, fields):
    return {"SelectionCriteria": {"Ids": ids}, "FieldNames": fields}


def only(result, field):
    need(isinstance(result, dict) and set(result) == {field}
         and isinstance(result[field], list), "result_shape")
    return result[field]


def unique_field(rows, field, value, result):
    need(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), "field_shape")
    selected = [row.get(result) for row in rows if row.get(field) == value]
    need(len(selected) == 1, "field_unverified")
    return selected[0]


def check_client(result, plan, login):
    rows = only(result, "Clients")
    need(len(rows) == 1 and isinstance(rows[0], dict), "client_scope")
    row = rows[0]
    need(row.get("ClientId") == plan["target"]["client_id"]
         and isinstance(row.get("Login"), str) and row["Login"].casefold() == login.casefold()
         and row.get("Type") in {"CLIENT", "SUBCLIENT"} and row.get("Currency") == "RUB"
         and row.get("Archived") == "NO" and row.get("VatRate") == 22
         and row.get("ForbiddenPlatform") in {"NONE", "NETWORK"}, "client_unverified")
    types = row.get("AvailableCampaignTypes")
    need(types == "UNIFIED_CAMPAIGN" or (isinstance(types, list)
         and all(isinstance(x, str) for x in types) and "UNIFIED_CAMPAIGN" in types), "epk_unverified")
    need(unique_field(row.get("Grants"), "Privilege", "EDIT_CAMPAIGNS", "Value") == "YES",
         "edit_unverified")
    reps = row.get("Representatives")
    need(isinstance(reps, list) and all(isinstance(r, dict) and isinstance(r.get("Login"), str)
         for r in reps), "role_unverified")
    roles = [r.get("Role") for r in reps if r["Login"].casefold() == login.casefold()]
    need(len(roles) == 1 and roles[0] in {"CHIEF", "DELEGATE"}, "role_unverified")
    restrictions = row.get("Restrictions")
    limits = tuple(unique_field(restrictions, "Element", k, "Value") for k in
                   ("CAMPAIGNS_TOTAL_PER_CLIENT", "CAMPAIGNS_UNARCHIVED_PER_CLIENT"))
    need(all(positive(v) for v in limits), "quota_unverified")
    return limits


def minimum(result):
    currencies = only(result, "Currencies")
    props = unique_field(currencies, "Currency", "RUB", "Properties")
    v = unique_field(props, "Name", "MinimumWeeklySpendLimit", "Value")
    need(isinstance(v, str) and re.fullmatch(r"[1-9][0-9]{0,17}", v), "minimum_unverified")
    return int(v)


def canonical_name_forms(value):
    """Comparison only: exact casefold/whitespace, canonical and compatibility forms."""
    keys = set()
    for before in (value, unicodedata.normalize("NFC", value), unicodedata.normalize("NFKC", value)):
        folded = before.casefold()
        for after in (folded, unicodedata.normalize("NFC", folded), unicodedata.normalize("NFKC", folded)):
            key = " ".join(after.split())
            if key:
                keys.add(key)
    return keys


def legacy_name_keys(value):
    """Read-only legacy catalog comparison; never used to set or approve an outgoing name."""
    need(isinstance(value, str) and 0 < len(value) <= 255, "legacy_name_shape")
    special = False
    removed = []
    spaced = []
    for ch in value:
        category = unicodedata.category(ch)
        if category == "Cf":
            # Formatting characters can visually disappear or act as a boundary.
            special = True
            spaced.append(" ")
            continue
        if category == "Cc":
            need(ch in "\t\n\r\v\f\x85", "legacy_control")
        elif category == "Cs":
            raise ShellRejected("legacy_surrogate")
        elif category == "Cn":
            raise ShellRejected("legacy_unassigned")
        elif category == "Co":
            raise ShellRejected("legacy_private")
        elif not ch.isprintable():
            need(category in {"Zs", "Zl", "Zp"} and ch.isspace(), "legacy_unprintable")
        if not ch.isprintable():
            special = True
        removed.append(ch)
        spaced.append(ch)
    without = "".join(removed)
    need(bool(without.strip()), "legacy_name_empty")
    forms = canonical_name_forms(value) | canonical_name_forms(without) | canonical_name_forms("".join(spaced))
    need(bool(forms), "legacy_name_empty")
    # Compact checks on *special* input also cover arbitrary mixtures of removed and
    # space-replaced invisible marks. They deliberately overblock ambiguous visual duplicates.
    compact = {key.replace(" ", "") for key in forms} if special else set()
    return forms, compact


def legacy_name_collision(value, approved):
    name_key(approved)  # Keep the proposal's strict, existing validation unchanged.
    approved_forms = canonical_name_forms(approved)
    forms, compact = legacy_name_keys(value)
    return bool(forms & approved_forms or compact & {key.replace(" ", "") for key in approved_forms})


def catalog(api, plan):
    rows, seen, offset = [], set(), 0
    name = plan["operation"]["body"]["params"]["Campaigns"][0]["Name"]
    name_key(name)
    for _ in range(3):
        data = api.get("campaigns", {"SelectionCriteria": {}, "FieldNames": CAT_FIELDS,
                                    "Page": {"Limit": 100, "Offset": offset}})
        need(isinstance(data, dict) and set(data) <= {"Campaigns", "LimitedBy"}
             and isinstance(data.get("Campaigns"), list) and len(data["Campaigns"]) <= 100,
             "catalog_incomplete")
        page = data["Campaigns"]
        for row in page:
            need(isinstance(row, dict) and set(row) == set(CAT_FIELDS) and positive(row["Id"])
                 and row["Id"] not in seen and row["State"] in STATES, "catalog_incomplete")
            need(not legacy_name_collision(row["Name"], name), "duplicate_name")
            seen.add(row["Id"])
            rows.append(row)
        if "LimitedBy" not in data:
            break
        need(page and type(data["LimitedBy"]) is int and data["LimitedBy"] == offset+len(page),
             "catalog_incomplete")
        offset = data["LimitedBy"]
    else:
        raise ShellRejected("catalog_incomplete")
    by_id = {r["Id"]: r for r in rows}
    for old in plan["existing_campaigns"]:
        need(by_id.get(old["Id"]) == {k: old[k] for k in CAT_FIELDS}, "existing_changed")
    return rows


def preflight(api, plan, login, now):
    started = now()
    need(started.astimezone(MOSCOW).date() == day(plan["review_day"]), "review_expired")
    obj = plan["operation"]["body"]["params"]["Campaigns"][0]
    need(day(obj["StartDate"]) >= started.astimezone(MOSCOW).date()+timedelta(days=7), "hold_too_short")
    limits = check_client(api.get("clients", {"FieldNames": CLIENT_FIELDS}), plan, login)
    ids = [r["Id"] for r in plan["existing_campaigns"]]
    need(existing_rows(only(api.get("campaigns", selection(ids, OLD_FIELDS)), "Campaigns"))
         == plan["existing_campaigns"], "existing_changed")
    rows = catalog(api, plan)
    active = sum(row["State"] not in {"ARCHIVED", "CONVERTED"} for row in rows)
    need(len(rows) < limits[0] and active < limits[1], "quota_unverified")
    need(minimum(api.get("dictionaries", {"DictionaryNames": ["Currencies"]}))
         <= plan["net_microunits"], "minimum_unverified")
    finished = now()
    need(timedelta(0) <= finished-started <= timedelta(minutes=5)
         and finished.astimezone(MOSCOW).date() == day(plan["review_day"]), "review_expired")
    return seen_ids(rows), finished


def seen_ids(rows):
    return {r["Id"] for r in rows}


def readback(api, plan, item_id):
    ids = sorted([r["Id"] for r in plan["existing_campaigns"]] + [item_id])
    params = selection(ids, OLD_FIELDS+["StartDate", "Currency", "Statistics"])
    params.update(UnifiedCampaignFieldNames=["BiddingStrategy"],
                  UnifiedCampaignSearchStrategyPlacementTypesFieldNames=PLACEMENTS)
    rows = only(api.get("campaigns", params), "Campaigns")
    need(len(rows) == 4 and all(isinstance(r, dict) and positive(r.get("Id")) for r in rows)
         and seen_ids(rows) == set(ids), "readback_scope")
    new = next(r for r in rows if r["Id"] == item_id)
    old = [{key: r.get(key) for key in OLD_FIELDS} for r in rows if r["Id"] != item_id]
    groups = only(api.get("adgroups", {"SelectionCriteria": {"CampaignIds": [item_id]},
                                      "FieldNames": ["Id", "CampaignId"],
                                      "Page": {"Limit": 1, "Offset": 0}}), "AdGroups")
    observed_shell(plan, item_id, {"target": plan["target"], "campaign": new, "groups": groups,
                                  "existing_campaigns": old, "uncertain": False})


def authorized_plan(package, *, input_sha, plan_sha, confirmation):
    plan = review(package)
    need(package["capture_source"] == "actual_api_readonly_partial"
         and package["review_revision"] == REVIEW_REV and confirmation == CONFIRM
         and hex_value(input_sha, 64) and hex_value(plan_sha, 64)
         and plan["source_package_sha256"] == input_sha and plan["plan_sha256"] == plan_sha,
         "approval_mismatch")
    return plan


def package_from_report(raw, *, report_sha, manifest_sha, name, review_day, hold_start):
    need(hex_value(report_sha, 64) and sha(raw) == report_sha and hex_value(manifest_sha, 64),
         "capture_mismatch")
    data = decode(raw)
    need(data.get("schema_version") == 1 and data.get("source") == "actual_api_readonly_partial",
         "capture_mismatch")
    return {"schema_version": 1, "target": data["target"], "review_revision": REVIEW_REV,
            "source_manifest_sha256": manifest_sha, "capture_report_sha256": sha(encode(data)),
            "capture_source": data["source"], "existing_campaigns": data["campaigns"],
            "name": name, "review_day": review_day, "hold_start": hold_start,
            "gross_kopecks": 120000, "vat_bps": 2200,
            "accept_dynamic_places": True, "acknowledge_unknown_targeting": True}


def execute(plan, api, login, base, now, report):
    # Journal name stable for client+campaign, independent of job, revision or consent digest.
    obj = plan["operation"]["body"]["params"]["Campaigns"][0]
    reservation = base / ("ecositi-shell-reserve-" + sha(encode([plan["target"]["client_id"],
                                                                name_key(obj["Name"])])))
    report["stage"] = "reservation_check"
    need(not reservation.exists() and not reservation.is_symlink(), "reservation_exists")
    report["stage"] = "preflight"
    old_ids, checked = preflight(api, plan, login, now)
    report["preflight"] = True
    report["stage"] = "reserve"
    # Exclusive native creation plus flushed intent: all later unknowns stay reserved.
    make_private_dir(reservation)
    write_private(reservation / "intent.json", encode({"plan": plan, "reserved_utc": checked.isoformat()}))
    report["reserved"] = True
    latest = now()
    need(timedelta(0) <= latest-checked <= timedelta(seconds=30)
         and latest.astimezone(MOSCOW).date() == day(plan["review_day"]), "review_expired")
    report["stage"] = "add"
    report["attempted"] = True
    result = only(api.add(plan["operation"]), "AddResults")
    need(len(result) == 1 and isinstance(result[0], dict), "add_unconfirmed")
    item = result[0]
    item_id = item.get("Id")
    need(positive(item_id) and item_id not in old_ids, "add_unconfirmed")
    write_private(reservation / "created.json", encode({"id": item_id}))
    report["id_saved"] = True
    need(set(item) <= {"Id", "Errors", "Warnings"}
         and all(k not in item or item[k] == [] for k in ("Errors", "Warnings")), "add_warning_or_error")
    report["stage"] = "readback"
    readback(api, plan, item_id)
    write_private(reservation / "verified.json", encode({"id": item_id, "verified_utc": now().isoformat()}))
    report.update(stage="done", result="verified", reason="ok", inactive=True)


class NativeApi:
    """Bound Windows transport. Raw body saved private before parse; no retries/redirects."""

    def __init__(self, http, token, directory, plan):
        self.http, self.token, self.directory, self.plan = http, token, directory, plan
        self.calls, self.added = 0, False

    def get(self, service, params):
        need(service in {"clients", "campaigns", "dictionaries", "adgroups"}, "endpoint_invalid")
        return self._rpc(service, {"method": "get", "params": params})

    def add(self, operation):
        need(not self.added and operation == self.plan["operation"]
             and operation["service"] == "campaigns" and operation["body"]["method"] == "add",
             "operation_invalid")
        self.added = True
        return self._rpc(operation["service"], operation["body"])

    def _rpc(self, service, body):
        need(self.calls < MAX_CALLS, "call_cap")
        self.calls += 1
        stem = self.directory / f"{self.calls:02d}-{service}-{body['method']}"
        headers = {"Authorization": f"Bearer {self.token}", "Accept-Language": "ru",
                   "Accept-Encoding": "identity"}
        data = bytearray()
        status = 0
        complete = False
        try:
            with self.http.stream("POST", BASE+service, headers=headers, json=body) as response:
                status = response.status_code
                need(response.headers.get("Content-Encoding", "identity").lower() == "identity",
                     "encoding_unverified")
                for chunk in response.iter_raw(chunk_size=65536):
                    need(len(data)+len(chunk) <= MAX_RAW, "response_size")
                    data.extend(chunk)
                complete = True
        finally:
            write_private(stem.with_suffix(".bin"), bytes(data))
            write_private(stem.with_suffix(".json"), encode({"http": status, "complete": complete,
                                                            "sha256": sha(data), "body": body}))
        need(status == 200 and complete, "http_unconfirmed")
        payload = json.loads(bytes(data), object_pairs_hook=pairs)
        need(isinstance(payload, dict) and set(payload) == {"result"}
             and isinstance(payload["result"], dict), "api_unconfirmed")
        return payload["result"]


def checked_local(path, parent, *, directory=False):
    need(path.is_absolute() and ".." not in path.parts and path.is_relative_to(parent),
         "local_path_unverified")
    need(path.is_dir() if directory else path.is_file(), "local_path_unverified")
    for item in (path, *path.parents):
        info = item.lstat()
        need(not item.is_symlink() and not (getattr(info, "st_file_attributes", 0)
             & FILE_ATTRIBUTE_REPARSE_POINT), "local_path_unverified")


def native(args, summary):
    import httpx
    from sqlalchemy.orm import Session

    from .campaign_write import discover_account
    from .catalog import require_grant, require_row
    from .config import Settings
    from .db import open_engine
    from .models import Account, Connection
    from .secrets import EncryptedSecrets

    need(sys.platform == "win32", "windows_required")
    report_file = args.capture_report
    # A hash-bound previously verified capture, not a scan of unrelated records.
    need(report_file.name == "capture-report.json", "capture_scope")
    checked_local(report_file, BASE_LOCAL)
    with report_file.open("rb") as f:
        raw = f.read(100001)
    package = package_from_report(raw, report_sha=args.report_sha, manifest_sha=args.manifest_sha,
                                  name=args.name, review_day=args.review_day, hold_start=args.hold_start)
    plan = authorized_plan(package, input_sha=args.input_sha, plan_sha=args.plan_sha,
                           confirmation=args.confirm)
    settings = Settings.from_env()
    db = settings.database
    need(db.name == "direct-module.sqlite3" and db.parent.name == "data"
         and db.parent.parent.name.lower().replace("-", "_").replace(" ", "_") == "direct_modul"
         and db.parent.parent.parent == BASE_LOCAL.parent, "local_db_unverified")
    checked_local(db, BASE_LOCAL.parent)
    checked_local(args.out, BASE_LOCAL, directory=True)
    need(not list(args.out.iterdir()), "output_unverified")
    engine = open_engine(settings.database, read_only=True)
    try:
        with Session(engine) as session, httpx.Client(timeout=12, follow_redirects=False) as http:
            need(discover_account(session) == tuple(plan["target"][k] for k in
                 ("organization_id", "account_id", "client_id")), "local_target_mismatch")
            account_id = plan["target"]["account_id"]
            require_grant(session, "local", "get_spending", account_id)
            account = require_row(session, Account, account_id)
            need(account.route == "own" and account.organization_id == plan["target"]["organization_id"]
                 and account.yandex_client_id == plan["target"]["client_id"], "route_unverified")
            connection = require_row(session, Connection, account.connection_id)
            need(connection.token_ciphertext.startswith(b"dpapi:"), "storage_unverified")
            value = EncryptedSecrets(settings.master_key).decrypt(connection.token_ciphertext)
            log_dir = args.out / "raw"
            make_private_dir(log_dir)
            api = NativeApi(http, value, log_dir, plan)
            try:
                execute(plan, api, account.login, BASE_LOCAL, lambda: datetime.now(UTC), summary)
            finally:
                summary["calls"] = api.calls
    finally:
        engine.dispose()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture-report", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    for k in ("report-sha", "manifest-sha", "name", "review-day", "hold-start", "input-sha",
              "plan-sha", "confirm"):
        p.add_argument("--"+k, required=True)
    args = p.parse_args(argv)
    summary = {"operation": "direct_one_shell", "result": "blocked", "reason": "unconfirmed",
               "stage": "local", "calls": 0, "preflight": False, "reserved": False,
               "attempted": False, "id_saved": False, "inactive": False}
    try:
        native(args, summary)
    except ShellRejected as exc:
        v = str(exc)
        summary["reason"] = v if re.fullmatch(r"[a-z0-9_]{1,32}", v) else "unconfirmed"
    except Exception:
        summary["reason"] = "unconfirmed"
    print("REPORT "+json.dumps(summary, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
