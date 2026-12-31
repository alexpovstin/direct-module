"""Draft-only staging engine. No moderation, launch, resume or automatic replay.

The CLI is read-only. The add engine is exercised solely with synthetic adapters;
production write remains gated by local account and API acceptance evidence.
"""

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .campaign_draft import DraftRejected, PreviewPolicy, _canonical, load_package, preview

FIELDS = {"campaigns": "Campaigns", "adgroups": "AdGroups", "keywords": "Keywords", "ads": "Ads"}
CLIENT_FIELDS = ["Login", "ClientId", "Currency", "Type", "Grants", "Representatives",
                 "Archived", "VatRate", "ForbiddenPlatform", "AvailableCampaignTypes"]


def require(condition, reason):
    if not condition:
        raise DraftRejected(reason)


def check_target(client, expected_id, expected_login, *, own_route=False):
    """Only a conservative affirmative signal; not proof of API write scope."""
    require(isinstance(client, dict), "client data missing")
    require(client.get("ClientId") == expected_id and
            str(client.get("Login", "")).casefold() == expected_login.casefold(),
            "account identity mismatch")
    grants = client.get("Grants", [])
    edits = [g.get("Value") for g in grants if isinstance(g, dict)
             and g.get("Privilege") == "EDIT_CAMPAIGNS"]
    representatives = client.get("Representatives", [])
    roles = [r.get("Role") for r in representatives if isinstance(r, dict)
             and str(r.get("Login", "")).casefold() == expected_login.casefold()]
    role = roles[0] if own_route and len(roles) == 1 and roles[0] in {
        "CHIEF", "DELEGATE", "LIMITED", "READONLY"} else "UNCONFIRMED"
    return {"target_matches": True, "role": role, "edit_grant": "YES" if edits == ["YES"] else "UNCONFIRMED",
            "currency_rub": client.get("Currency") == "RUB",
            "not_archived": client.get("Archived") == "NO",
            "write_verified": False}


def _ecositi_name(value):
    # Full-name equality, never wildcard/substrings and never aliases of other clients.
    return int(isinstance(value, str) and "".join(value.casefold().split()) in
               {"экосити", "экоситибио"})


def discover_account(session):
    from sqlalchemy import func, select

    from .catalog import require_grant
    from .models import Account, Organization

    require_grant(session, "local", "list_organizations")
    require_grant(session, "local", "list_accounts")
    # Function operates in SQLite; other clients' names never returned to Python.
    dbapi = session.connection().connection.driver_connection
    dbapi.create_function("ecositi_name", 1, _ecositi_name, deterministic=True)
    ids = session.scalars(select(Organization.id).where(func.ecositi_name(Organization.name) == 1)).all()
    if len(ids) != 1:
        return {"status": "organization_ambiguous", "matches": len(ids), "write_verified": False}
    rows = session.execute(select(Account.id, Account.yandex_client_id).where(
        Account.organization_id == ids[0])).all()
    if len(rows) != 1:
        return {"status": "account_ambiguous", "matches": len(rows), "write_verified": False}
    account_id, client_id = rows[0]
    return ids[0], account_id, client_id


def account_probe(org_id=None, account_id=None, expected_client_id=None, *, discover=False):
    """Local DB opened read-only; OAuth token stays in memory; GET only."""
    import httpx
    from sqlalchemy.orm import Session

    from .catalog import require_grant, require_row
    from .config import Settings
    from .db import open_engine
    from .models import Account, Connection
    from .secrets import EncryptedSecrets
    from .yandex_common import YandexTransport
    from .yandex_v5 import DirectV5

    settings = Settings.from_env()
    engine = open_engine(settings.database, read_only=True)
    try:
        with Session(engine) as session, httpx.Client(timeout=12, follow_redirects=False) as http:
            if discover:
                match = discover_account(session)
                if isinstance(match, dict):
                    return match
                org_id, account_id, expected_client_id = match
            require_grant(session, "local", "get_spending", account_id)
            account = require_row(session, Account, account_id)
            require(account.organization_id == org_id and account.yandex_client_id == expected_client_id,
                    "local account binding mismatch")
            connection = require_row(session, Connection, account.connection_id)
            token = EncryptedSecrets(settings.master_key).decrypt(connection.token_ciphertext)
            login = None if account.route == "own" else account.login
            client = DirectV5(YandexTransport(http))
            rows = client._get("clients", token, login, {"FieldNames": CLIENT_FIELDS}).get("Clients")
            require(isinstance(rows, list) and len(rows) == 1, "ambiguous account")
            outcome = check_target(rows[0], expected_client_id, account.login, own_route=account.route == "own")
            # Never include login, token, IDs, contacts, raw API results or DB paths in report.
            outcome["route"] = "own" if account.route == "own" else "agency"
            return outcome
    finally:
        engine.dispose()


def stage(package, policy, expected_client_id, image_hashes, negative_phrases):
    """Hash the complete plan, with a future hold date and explicit group settings."""
    require(type(expected_client_id) is int and expected_client_id > 0, "explicit remote client ID required")
    require(package.start_date >= policy.as_of + timedelta(days=7), "hold start date at least seven days")
    plan = preview(package, policy)
    required_images = {a.image_asset_id for c in package.campaigns for g in c.groups
                       for a in g.ads if a.image_asset_id}
    require(isinstance(image_hashes, dict) and set(image_hashes) == required_images and
            all(isinstance(h, str) and re.fullmatch(r"[A-Za-z0-9_-]{10,128}", h) for h in image_hashes.values()),
            "provide exactly the reviewed image hashes")
    groups = {g.group_id: c.channel for c in package.campaigns for g in c.groups}
    require(isinstance(negative_phrases, dict) and set(negative_phrases) == set(groups),
            "explicit negative phrase list required for every group")
    for group, phrases in negative_phrases.items():
        require(isinstance(phrases, list) and len(phrases) <= 100 and
                all(isinstance(p, str) and 1 <= len(p) <= 100 and p.isprintable() for p in phrases),
                "invalid negative phrases")
        require(groups[group] != "search" or bool(phrases), "search needs reviewed negatives")
    result = []
    for op in plan["operations"]:
        item = op["body_template"]["params"][FIELDS[op["service"]]][0]
        if op["service"] == "adgroups":
            group = op["key"].split(":", 1)[1]
            item["NegativeKeywords"] = {"Items": negative_phrases[group]} if negative_phrases[group] else None
            if item["NegativeKeywords"] is None:
                del item["NegativeKeywords"]
        result.append(op)
    # AdGroups.add creates autotargeting automatically. Never add duplicate keywords.
    plan["manual_autotargeting_review"] = {
        group: ({"required": True, "Categories": {"Exact": "YES", "Narrow": "NO",
                                                   "Alternative": "NO", "Accessory": "NO", "Broader": "NO"},
                 "BrandOptions": {"WithoutBrands": "YES", "WithAdvertiserBrand": "YES",
                                  "WithCompetitorsBrand": "NO"}} if channel == "search" else
                {"required": False, "must_be_disabled": True})
        for group, channel in groups.items()
    }
    plan["operations"] = result
    plan["target"]["expected_client_id"] = expected_client_id
    plan["image_hashes"] = image_hashes
    plan["mode"] = "staged_draft_only"
    plan["live_write_enabled"] = False
    del plan["plan_sha256"]
    plan["plan_sha256"] = hashlib.sha256(_canonical(plan)).hexdigest()
    return plan


def _resolve(value, ids):
    if isinstance(value, dict):
        if set(value) == {"$unresolved"}:
            require(value["$unresolved"] in ids, "unresolved dependency")
            return ids[value["$unresolved"]]
        return {k: _resolve(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(x, ids) for x in value]
    return value


def execute_synthetic(package, policy, expected_client_id, image_hashes, negative_phrases,
                      *, confirm_sha, journal_path, adapter):
    """Synthetic only. No real network adapter is provided by this module.

    adapter.add/verify are deliberately injectable. A future production adapter must
    independently bind actual client, role, region, minimum budget and image hashes.
    """
    plan = stage(package, policy, expected_client_id, image_hashes, negative_phrases)
    require(confirm_sha == plan["plan_sha256"], "review hash mismatch")
    require(adapter.synthetic is True, "live creation disabled")
    require(adapter.client_id == expected_client_id, "target account mismatch")
    ids = {f"image_asset:{key}": val for key, val in image_hashes.items()}
    with sqlite3.connect(journal_path, timeout=5) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS operations (
            client INTEGER NOT NULL, op TEXT NOT NULL, plan TEXT NOT NULL,
            state TEXT NOT NULL, remote_id INTEGER, PRIMARY KEY(client, op))""")
        db.commit()
        for op in plan["operations"]:
            service, key = op["service"], op["key"]
            require(service in FIELDS and op["method"] == "add", "invalid operation")
            body = _resolve(op["body_template"], ids)
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT plan, state, remote_id FROM operations WHERE client=? AND op=?",
                             (expected_client_id, key)).fetchone()
            if row:
                db.commit()
                require(row[0] == confirm_sha and row[1] == "verified", "journal conflict or uncertain add; no resend")
                remote_id = row[2]
            else:
                # Reservation committed before I/O, including on timeout/process loss.
                db.execute("INSERT INTO operations VALUES(?,?,?,'reserved',NULL)",
                           (expected_client_id, key, confirm_sha))
                db.commit()
                remote_id, warnings = adapter.add(service, body)
                require(type(remote_id) is int and remote_id > 0, "unexpected add response; no resend")
                db.execute("UPDATE operations SET state='created',remote_id=? WHERE client=? AND op=?",
                           (remote_id, expected_client_id, key))
                db.commit()
                require(not warnings, "add warning; saved ID, no resend")
            require(adapter.verify(service, remote_id, body), "state not verified; no further adds")
            db.execute("UPDATE operations SET state='verified' WHERE client=? AND op=?",
                       (expected_client_id, key))
            db.commit()
            ids[key] = remote_id
    return {"synthetic": True, "remote_calls": 0, "ids": {k: v for k, v in ids.items() if not k.startswith("image_asset:")}}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Staged draft review or read-only local account probe")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe-ecositi", help="Exact name, one local account only; no IDs printed")
    for command in ("review", "probe"):
        p = commands.add_parser(command)
        p.add_argument("--organization-id", required=True, type=int)
        p.add_argument("--account-id", required=True, type=int)
        p.add_argument("--client-id", required=True, type=int)
        if command == "review":
            p.add_argument("package", type=Path)
            p.add_argument("--supplement", type=Path, required=True)
            p.add_argument("--region-id", action="append", type=int, required=True)
            p.add_argument("--landing-host", required=True)
            p.add_argument("--vat-bps", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command in {"probe", "probe-ecositi"}:
            require(sys.platform == "win32", "account probe requires the user's Windows environment")
            result = (account_probe(discover=True) if args.command == "probe-ecositi" else
                      account_probe(args.organization_id, args.account_id, args.client_id))
        else:
            package = load_package(args.package.read_bytes())
            supplementary = json.loads(args.supplement.read_text(encoding="utf-8"))
            require(set(supplementary) == {"image_hashes", "negative_phrases"}, "invalid supplement")
            policy = PreviewPolicy(args.organization_id, args.account_id, frozenset(args.region_id),
                                   args.landing_host, args.vat_bps,
                                   datetime.now(ZoneInfo("Europe/Moscow")).date())
            result = stage(package, policy, args.client_id, supplementary["image_hashes"], supplementary["negative_phrases"])
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception:
        # Raw errors may include local data. Fail closed, no data leakage.
        print(json.dumps({"status": "blocked", "write_verified": False}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
