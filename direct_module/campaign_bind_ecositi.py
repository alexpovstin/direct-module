"""Read-only account/geo discovery and local-only binding of reviewed draft inputs.

This module has no API mutation path. Target IDs stay in the local config.
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from .campaign_draft import (
    API_BASE,
    MAX_PACKAGE_BYTES,
    CampaignPackage,
    DraftRejected,
    PreviewPolicy,
    _canonical,
    _reject_duplicate_json_keys,
    load_package,
)
from .campaign_live_draft import plan_for
from .campaign_registry import FILENAME, MatrixSupplement, register
from .campaign_write import check_target, discover_account, require
from .errors import ModuleError
from .yandex_common import YandexTransport, response_json
from .yandex_v5 import headers

BINDING = "ecositi-direct-binding.json"
GEO = {"ufa": "Уфа", "nagaevo": "Нагаево", "zinino": "Зинино", "shmidtovo": "Шмидтово",
       "akberdino": "Акбердино", "akberdino_village": "Акбердино Вилладж"}
PRIMARY = {"ufa", "nagaevo", "zinino", "shmidtovo", "akberdino"}
PARENTS = {"республика башкортостан", "башкортостан", "республика башкирия", "башкирия"}
CLIENT_FIELDS = ["Login", "ClientId", "Currency", "Type", "Grants", "Representatives", "Archived",
                 "VatRate", "ForbiddenPlatform", "AvailableCampaignTypes"]
GEO_FIELDS = ["GeoRegionId", "GeoRegionName", "ParentGeoRegionNames"]
PLACEHOLDER_REGIONS = {900003, 900004}
SUBSET_CONFIRM = "OWNER APPROVED THESE EXCLUSIONS"
SETTLEMENT_TYPES = {"City", "City district", "Village", "Rural settlement"}
REGION_TYPES = {"Region", "Administrative area"}
# Actual Direct public dictionary receipt 8254589418: Ufa 172 -> Ufa urban
# district 120871 -> Republic of Bashkortostan 11111 -> Russia/Country.
# Parent type is outside the documented region enum; only this exact ancestor
# may qualify despite type mismatch, and only for City/Village targets.
VERIFIED_BASH_ANCESTOR_ID = 11111
VERIFIED_BASH_ANCESTOR_NAME = "республика башкортостан"
VERIFIED_SETTLEMENT_TYPES = {"City", "Village"}


def dictionary_exact(rows):
    """Resolve public numeric parent chains; never select a region/area as a settlement."""
    require(isinstance(rows,list) and 0 < len(rows) <= 200_000, "invalid full geo dictionary")
    index = {}
    zero_sentinel = False
    for row in rows:
        require(isinstance(row,dict), "invalid full geo row")
        rid, name, kind, parent = (row.get(k) for k in ("GeoRegionId","GeoRegionName","GeoRegionType","ParentId"))
        # 0 can denote the global/all-regions sentinel, never a settlement.
        if type(rid) is int and rid == 0:
            require(not zero_sentinel and (kind == "World" or _name(name) in {"все регионы","весь мир"}), "invalid global sentinel")
            zero_sentinel = True
            continue
        require(type(rid) is int and rid > 0 and rid not in index and isinstance(name,str) and name.isprintable()
                and isinstance(kind,str) and kind and (parent is None or type(parent) is int and parent >= 0), "invalid/duplicate geo dictionary row")
        index[rid] = (name,kind,parent)
    wanted = {_name(name) for name in GEO.values()}
    matches = []
    for rid,(name,kind,parent) in index.items():
        if _name(name) not in wanted or kind not in SETTLEMENT_TYPES:
            continue
        seen={rid}
        parents=[]
        bash=False
        country=False
        while parent not in (0,None):
            require(parent not in seen and parent in index and len(seen) <= 64, "unresolved or cyclic target geo ancestry")
            seen.add(parent)
            ancestor_id=parent
            pname,pkind,parent=index[ancestor_id]
            parents.append(pname)
            if (_name(pname) in PARENTS and pkind in REGION_TYPES) or (
                    ancestor_id == VERIFIED_BASH_ANCESTOR_ID
                    and _name(pname) == VERIFIED_BASH_ANCESTOR_NAME
                    and kind in VERIFIED_SETTLEMENT_TYPES):
                bash=True
            if bash and _name(pname)=="россия" and pkind=="Country":
                country=True
        if bash and country:
            matches.append({"GeoRegionId":rid,"GeoRegionName":name,"ParentGeoRegionNames":{"Items":parents}})
    return choose_regions(matches)



def _day():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def _name(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def _record(row):
    """Only public Direct region information, with a precise parent match."""
    if not isinstance(row, dict):
        return None
    rid, name = row.get("GeoRegionId"), row.get("GeoRegionName")
    parents = row.get("ParentGeoRegionNames") or {}
    if not isinstance(parents, dict):
        return None
    names = parents.get("Items", [])
    if (type(rid) is not int or rid <= 0 or not isinstance(name, str) or not name.isprintable() or
            not isinstance(names, list) or not all(isinstance(s, str) and s.isprintable() for s in names)
            or not any(_name(s) in PARENTS for s in names)):
        return None
    return {"id": rid, "name": name, "parents": names}


def choose_regions(exact_rows):
    result = {}
    valid = [r for row in exact_rows if (r := _record(row)) is not None]
    for key, name in GEO.items():
        matches = {r["id"]: r for r in valid if _name(r["name"]) == _name(name)}
        state = "confirmed" if len(matches) == 1 else "missing" if not matches else "ambiguous"
        result[key] = {"state": state, "selected": next(iter(matches.values())) if state == "confirmed" else None,
                       "candidates": sorted(matches.values(), key=lambda r:r["id"])}
    return result


def vat_details(value):
    """Do not guess a fraction vs percent: live executor expects exact percent."""
    if value is None or isinstance(value, bool):
        return {"vat_bps": None, "vat_status": "missing", "raw_millionths": None}
    try:
        d = Decimal(str(value))
        if not d.is_finite() or not 0 <= d <= 100:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        return {"vat_bps": None, "vat_status": "invalid", "raw_millionths": None}
    raw = int(d * 1_000_000) if d * 1_000_000 == (d * 1_000_000).to_integral_value() else None
    # 0 is unambiguous. For rates between 0 and 1 the API reference does not
    # state units; report raw value and keep the authorization blocked.
    if (0 < d <= 1) or d*100 != (d*100).to_integral_value():
        return {"vat_bps": None, "vat_status": "unit_ambiguous", "raw_millionths": raw}
    return {"vat_bps": int(d*100), "vat_status": "percent", "raw_millionths": raw}


class ReadOnlyApi:
    def __init__(self, http, token, login):
        self.http = YandexTransport(http)
        self.token, self.login = token, login

    def _read(self, service, method, params, *, principal=False):
        require((service == "clients" and method == "get") or
                (service == "dictionaries" and method == "getGeoRegions") or
                (service == "dictionaries" and method == "get" and params == {"DictionaryNames":["GeoRegions"]}), "unsupported read")
        response = self.http.post(API_BASE + service, headers=headers(self.token, None if principal else self.login),
                                  json={"method": method, "params": params})
        data = response_json(response, required=response.is_success)
        require(response.is_success and "error" not in data and isinstance(data.get("result"), dict), "read API failed")
        return data["result"]

    def client(self, *, principal=False):
        fields = ["Login", "ClientId", "Type", "Representatives"] if principal else CLIENT_FIELDS
        rows = self._read("clients", "get", {"FieldNames": fields}, principal=principal).get("Clients")
        require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict), "ambiguous client")
        return rows[0]

    def regions(self, criteria):
        result = self._read("dictionaries", "getGeoRegions", {"SelectionCriteria": criteria,
            "FieldNames": GEO_FIELDS, "Page": {"Limit": 50}})
        # Observed real API: HTTP 200 / result:{} for ExactNames. This is an
        # empty lookup, not proof of missing geography and not a malformed list.
        if result == {}:
            return [],False
        rows = result.get("GeoRegions")
        require(isinstance(rows, list), "invalid geography response")
        return rows, "LimitedBy" in result

    def full_regions(self):
        result = self._read("dictionaries", "get", {"DictionaryNames":["GeoRegions"]})
        require("LimitedBy" not in result and isinstance(result.get("GeoRegions"),list), "invalid full geo response")
        return result["GeoRegions"]


def discover_binding(api, *, org_id, account_id, client_id, account_login, route, as_of):
    client = api.client()
    require(route in {"own", "agency"}, "unsupported route")
    check = check_target(client, client_id, account_login, own_route=route == "own")
    if route == "agency":
        principal = api.client(principal=True)
        roles = [r.get("Role") for r in principal.get("Representatives", []) if isinstance(r,dict)
                 and r.get("Login") == principal.get("Login") and r.get("Login")]
        if principal.get("Type") == "AGENCY" and len(roles) == 1 and roles[0] in {"CHIEF", "DELEGATE"}:
            check["role"] = roles[0]
    types = client.get("AvailableCampaignTypes", [])
    ready = bool(check["target_matches"] and check["edit_grant"] == "YES" and check["currency_rub"] and
                 check["not_archived"] and check["role"] in {"CHIEF", "DELEGATE"} and client.get("ForbiddenPlatform") == "NONE" and
                 client.get("Type") in {"CLIENT", "SUBCLIENT"} and
                 (types == "UNIFIED_CAMPAIGN" or (isinstance(types,list) and "UNIFIED_CAMPAIGN" in types)))
    exact, truncated = api.regions({"ExactNames": list(GEO.values())})
    exact_geo = choose_regions(exact)
    geo = exact_geo
    geo_source = "exact_names"
    # The exact endpoint can return empty/partial success. The official full
    # public dictionary is authoritative only after strict parent-chain checks.
    if truncated or any(item["state"] != "confirmed" for item in exact_geo.values()):
        geo = dictionary_exact(api.full_regions())
        geo_source = "geo_dictionary"
        for key, old in exact_geo.items():
            if old["state"] == "confirmed":
                new = geo[key]
                require(new["state"] == "confirmed" and new["selected"]["id"] == old["selected"]["id"],
                        "exact and full geo dictionary disagree")
    config = {"schema_version": 1, "project": "ecositi-uran", "observed_date": as_of.isoformat(),
              "organization_id": org_id, "account_id": account_id, "client_id": client_id, "route": route,
              "target_ready": ready, "edit_grant": check["edit_grant"], "role": check["role"],
              "currency_rub": check["currency_rub"], "not_archived": check["not_archived"], "write_verified": False,
              **vat_details(client.get("VatRate")), "geo": geo,"geo_source":geo_source}
    config["binding_sha256"] = hashlib.sha256(_canonical(config)).hexdigest()
    return config


def local_discover():
    from sqlalchemy.orm import Session

    from .catalog import require_grant, require_row
    from .config import Settings
    from .db import open_engine
    from .models import Account, Connection
    from .secrets import EncryptedSecrets

    require(sys.platform == "win32", "discover requires local Windows")
    settings = Settings.from_env()
    engine = open_engine(settings.database, read_only=True)
    try:
        with Session(engine) as session, httpx.Client(timeout=10, follow_redirects=False) as http:
            match = discover_account(session)
            require(not isinstance(match,dict), "target organization/account not unique")
            org_id, account_id, client_id = match
            require_grant(session, "local", "get_spending", account_id)
            account = require_row(session, Account, account_id)
            require(account.organization_id == org_id and account.yandex_client_id == client_id and account.route in {"own", "agency"}, "local binding mismatch")
            connection = require_row(session, Connection, account.connection_id)
            token = EncryptedSecrets(settings.master_key).decrypt(connection.token_ciphertext)
            api = ReadOnlyApi(http, token, None if account.route == "own" else account.login)
            return discover_binding(api,org_id=org_id,account_id=account_id,client_id=client_id,
                                    account_login=account.login,route=account.route,as_of=_day())
    finally:
        engine.dispose()


def public_status(config):
    # Fixed scalar fields, no private IDs or credentials. Region IDs are public.
    geo_ready = all(config["geo"][key]["state"] == "confirmed" for key in PRIMARY)
    status = ("partial" if not config["target_ready"] or config["vat_bps"] is None else
              "bound_readonly" if geo_ready else "geo_unresolved")
    result = {"status": status, "geo_ready": geo_ready,"geo_source":config.get("geo_source","unknown"),
              "binding_sha_a": config["binding_sha256"][:32],"binding_sha_b": config["binding_sha256"][32:],
              "route": config["route"], "edit_grant": config["edit_grant"], "role": config["role"],
              "currency_rub": config["currency_rub"], "not_archived": config["not_archived"],
              "write_verified": False, "vat_bps": config["vat_bps"] if config["vat_bps"] is not None else -1,
              "vat_status": config["vat_status"], "vat_raw_micros": config["raw_millionths"] if config["raw_millionths"] is not None else -1,
              "geo_missing": sum(config["geo"][key]["state"] == "missing" for key in PRIMARY),
              "geo_ambiguous": sum(config["geo"][key]["state"] == "ambiguous" for key in PRIMARY)}
    for key, item in config["geo"].items():
        result[key+"_id"] = item["selected"]["id"] if item["state"] == "confirmed" else 0
        result[key+"_candidates"] = len(item["candidates"]) if item["state"] != "confirmed" else 0
    return result


def _write_new(path, obj):
    raw = _canonical(obj)
    require(not path.is_symlink(), "output symlink rejected")
    if path.exists():
        require(path.is_file() and path.read_bytes() == raw, "existing different output; no overwrite")
    else:
        with path.open("xb") as f:
            f.write(raw)


def bind_inputs(source_raw, matrix_raw, config, selection, image_hashes, *, as_of):
    """Only replace explicitly approved placeholders; no API or credential access."""
    require(isinstance(config,dict) and config.get("schema_version") == 1 and config.get("project") == "ecositi-uran" and
            config.get("target_ready") is True and config.get("vat_status") == "percent" and config.get("observed_date") == as_of.isoformat(), "binding not ready or stale")
    require(hashlib.sha256(_canonical({k:v for k,v in config.items() if k != "binding_sha256"})).hexdigest() == config.get("binding_sha256"), "binding content changed")
    required = {"binding_sha256","package_sha256","matrix_sha256","project_id","group_regions","landing_urls",
                "landing_host","start_date","negative_phrases"}
    require(isinstance(selection,dict) and set(selection) in (required,required|{"geo_subset"}) and selection["binding_sha256"] == config["binding_sha256"] and
            selection["package_sha256"] == hashlib.sha256(source_raw).hexdigest() and selection["matrix_sha256"] == hashlib.sha256(matrix_raw).hexdigest(), "selection/source mismatch")
    source = load_package(source_raw)
    require((source.organization_id,source.account_id) == (900001,900002), "source is not the expected placeholder package")
    json.loads(matrix_raw, object_pairs_hook=_reject_duplicate_json_keys)
    matrix = MatrixSupplement.model_validate_json(matrix_raw)
    require(matrix.project_id == selection["project_id"] == config["project"], "matrix project mismatch")
    hold = date.fromisoformat(selection["start_date"])
    require(hold >= as_of + timedelta(days=7), "hold date must be at least seven days")
    host = selection["landing_host"]
    require(isinstance(host,str) and not host.endswith((".invalid",".test",".example",".localhost")) and not host.startswith("example."), "confirmed landing host required")
    data = source.model_dump(mode="json")
    data.update(organization_id=config["organization_id"], account_id=config["account_id"], start_date=hold.isoformat())
    names = {r["selected"]["name"]:r["selected"]["id"] for r in config["geo"].values() if r["state"] == "confirmed"}
    groups = {g.group_id for c in source.campaigns for g in c.groups}
    landings = {a.landing_id for c in source.campaigns for g in c.groups for a in g.ads}
    require(isinstance(selection["group_regions"],dict) and set(selection["group_regions"]) == groups and
            isinstance(selection["landing_urls"],dict) and set(selection["landing_urls"]) == landings, "every group/landing needs explicit selection")
    chosen_groups = selection["group_regions"]
    require(all(isinstance(v,list) and all(isinstance(n,str) for n in v) for v in chosen_groups.values()), "invalid group regions")
    common = set(next(iter(chosen_groups.values())))
    subset = selection.get("geo_subset")
    if subset is None:
        require(all(config["geo"][key]["state"] == "confirmed" for key in PRIMARY), "geo_unresolved")
        required_names = {config["geo"][key]["selected"]["name"] for key in PRIMARY}
        require(required_names <= common <= set(names),"all primary geo required")
    else:
        require(isinstance(subset,dict) and set(subset)=={"selected_names","excluded_primary_names","confirm_exclusions"}
                and subset["confirm_exclusions"]==SUBSET_CONFIRM,"separate explicit geo exclusion approval required")
        chosen_names, exclusions = subset["selected_names"],subset["excluded_primary_names"]
        require(isinstance(chosen_names,list) and isinstance(exclusions,list) and
                all(isinstance(n,str) for n in chosen_names+exclusions) and len(set(chosen_names))==len(chosen_names)
                and len(set(exclusions))==len(exclusions) and bool(common) and set(chosen_names)==common <= set(names),
                "subset must exactly match confirmed chosen names")
        included_primary={GEO[key] for key in PRIMARY if config["geo"][key]["state"]=="confirmed" and
                          config["geo"][key]["selected"]["name"] in common}
        required_excluded={GEO[key] for key in PRIMARY}-included_primary
        require(bool(included_primary) and bool(required_excluded) and set(exclusions)==required_excluded,
                "explicitly approve every excluded primary geography")
    require(all(set(v)==common for v in chosen_groups.values()),"all pilot groups must use same approved geography")
    selected = {}
    for campaign in data["campaigns"]:
        for group in campaign["groups"]:
            require(set(group["region_ids"]) <= PLACEHOLDER_REGIONS, "nonplaceholder region cannot be replaced")
            chosen = selection["group_regions"][group["group_id"]]
            require(isinstance(chosen,list) and chosen and all(isinstance(n,str) and n in names for n in chosen) and
                    len(set(chosen)) == len(chosen), "unconfirmed or ambiguous region selected")
            ids = [names[n] for n in chosen]
            require(len(set(ids)) == len(ids), "duplicate region aliases")
            group["region_ids"] = ids
            for name in chosen:
                require(str(names[name]) not in selected or selected[str(names[name])] == name, "ambiguous region alias")
                selected[str(names[name])] = name
            for ad in group["ads"]:
                old, new = urlsplit(ad["landing_url"]), urlsplit(selection["landing_urls"][ad["landing_id"]])
                require(old.hostname == "example.invalid" and new.hostname == host and old.path == new.path,
                        "only approved placeholder landing host can be replaced; route must match")
                ad["landing_url"] = selection["landing_urls"][ad["landing_id"]]
    package = CampaignPackage.model_validate_json(_canonical(data))
    require(isinstance(image_hashes,dict) and all(isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_-]{10,128}",v) and
            not v.lower().startswith(("synthetic","example","placeholder")) for v in image_hashes.values()), "confirmed, nonplaceholder image hashes required")
    policy = PreviewPolicy(config["organization_id"],config["account_id"],frozenset(map(int,selected)),host,config["vat_bps"],as_of)
    supplement = {"image_hashes": image_hashes,"negative_phrases":selection["negative_phrases"],"region_names":selected}
    plan = plan_for(package,policy,config["client_id"],image_hashes,selection["negative_phrases"],selected)
    return package,matrix,policy,supplement,plan


def _read(path):
    with path.open("rb") as f:
        raw = f.read(MAX_PACKAGE_BYTES+1)
    require(len(raw)<=MAX_PACKAGE_BYTES,"local input too large")
    return raw


def _json(path):
    return json.loads(_read(path),object_pairs_hook=_reject_duplicate_json_keys)


def main(argv=None):
    p=argparse.ArgumentParser(description="Read-only target binding and offline draft preparation for Ecositi")
    sub=p.add_subparsers(dest="mode",required=True)
    discovery=sub.add_parser("discover")
    discovery.add_argument("--output",type=Path,required=True)
    report=sub.add_parser("geo-report")
    report.add_argument("--binding",type=Path,required=True)
    binding=sub.add_parser("bind")
    binding.add_argument("--binding",type=Path,required=True)
    binding.add_argument("--package",type=Path,required=True)
    binding.add_argument("--matrix",type=Path,required=True)
    binding.add_argument("--selection",type=Path,required=True)
    binding.add_argument("--image-hashes",type=Path,required=True)
    binding.add_argument("--output-dir",type=Path,required=True)
    args=p.parse_args(argv)
    try:
        if args.mode=="discover":
            require(args.output.name==BINDING and args.output.parent.is_dir(),"dedicated local output path required")
            config=local_discover()
            _write_new(args.output,config)
            print(json.dumps(public_status(config)))
            return 0
        config=_json(args.binding)
        if args.mode=="geo-report":
            require(config.get("binding_sha256") == hashlib.sha256(_canonical({k:v for k,v in config.items() if k != "binding_sha256"})).hexdigest(), "binding changed")
            def public_row(row):
                return {"id":row["id"],"name":row["name"],"parents":row["parents"]}
            report = {key: {"state": config["geo"][key]["state"],
                            "candidates": [public_row(r) for r in config["geo"][key]["candidates"]],
                            "candidate_incomplete":config["geo"][key].get("candidate_incomplete",False)} for key in GEO}
            print(json.dumps({"geo":report},ensure_ascii=False))
            return 0
        source_raw,matrix_raw=_read(args.package),_read(args.matrix)
        selection,images=_json(args.selection),_json(args.image_hashes)
        require(isinstance(images,dict) and set(images)=={"image_hashes"},"invalid image hash file")
        package,matrix,policy,supplement,plan=bind_inputs(source_raw,matrix_raw,config,selection,images["image_hashes"],as_of=_day())
        out=args.output_dir
        require(out.is_dir() and not out.is_symlink(),"dedicated existing output directory required")
        # Never overwrite reviewed files; sidecar is independent of working Direct Module database.
        _write_new(out/"bound-package.json",package.model_dump(mode="json"))
        _write_new(out/"bound-supplement.json",supplement)
        _write_new(out/"bound-plan.json",plan)
        subset=selection.get("geo_subset")
        _write_new(out/"bound-geo-scope.json", {"mode":"subset" if subset else "all_primary",
            "selected":sorted(supplement["region_names"].values()),
            "excluded_primary":subset["excluded_primary_names"] if subset else [],
            "scope_approval":subset["confirm_exclusions"] if subset else None,
            "plan_sha256":plan["plan_sha256"]})
        result=register(package,policy,matrix,project_id=matrix.project_id,client_id=config["client_id"],registry_path=out/FILENAME)
        print(json.dumps({"status":"review_ready_subset" if subset else "review_ready","plan_sha_a":plan["plan_sha256"][:32],"plan_sha_b":plan["plan_sha256"][32:],"registry_status":result["status"],
                          "entities":result["entities"],"hypotheses":result["hypotheses"],"remote_calls":0,"write_verified":False}))
        return 0
    except DraftRejected as exc:
        # Only allowlisted diagnostic code, no raw local payload.
        status = "geo_unresolved" if str(exc)=="geo_unresolved" else "blocked"
        print(json.dumps({"status":status,"write_verified":False}),file=sys.stderr)
        return 2
    except ModuleError as exc:
        print(json.dumps({"status":"blocked","reason":exc.code,"write_verified":False}),file=sys.stderr)
        return 2
    except Exception:
        print(json.dumps({"status":"blocked","write_verified":False}),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
