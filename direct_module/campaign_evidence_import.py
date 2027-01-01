"""Verify an owner-approved scoped Direct evidence package, not writer authorization."""
import argparse
import base64
import hashlib
import json
import os
import re
import sys
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024
PAGES = ("campaigns", "adgroups", "keywords", "ads", "audiencetargets", "adimages")
COLLECTIONS = dict(zip(PAGES, ("Campaigns", "AdGroups", "Keywords", "Ads", "AudienceTargets", "AdImages"),
                       strict=True))
CORE = PAGES[:4]


class EvidenceRejected(ValueError):
    """Fixed diagnostic codes only; never disclose account data."""


def need(valid, reason):
    if not valid:
        raise EvidenceRejected(reason)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def encode(value):
    # Original PR19 capture canonical bytes, not the outer package ASCII encoding.
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def pairs(items):
    result = {}
    for key, value in items:
        need(key not in result, "duplicate_json")
        result[key] = value
    return result


def invalid_constant(_):
    raise EvidenceRejected("invalid_json")


def decode(value):
    need(isinstance(value, bytes) and 0 < len(value) <= MAX_BYTES, "input_size")
    try:
        result = json.loads(value, object_pairs_hook=pairs, parse_constant=invalid_constant)
    except (UnicodeError, RecursionError, json.JSONDecodeError):
        raise EvidenceRejected("invalid_json") from None
    need(isinstance(result, dict), "invalid_json")
    return result


def pos(value):
    return type(value) is int and 0 < value < 2**63


def hexsha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def exact_bytes(body, expected_size, expected_sha):
    need(type(expected_size) is int and 0 < expected_size <= MAX_BYTES and hexsha(expected_sha)
         and isinstance(body, bytes) and len(body) == expected_size and digest(body) == expected_sha,
         "package_hash")


def rowmap(rows, key="Id"):
    need(isinstance(rows, list), "invalid_rows")
    out = {}
    for row in rows:
        need(isinstance(row, dict), "invalid_row")
        value = row.get(key)
        need((pos(value) if key == "Id" else isinstance(value, str) and 0 < len(value) <= 512)
             and value not in out, "invalid_id")
        out[value] = row
    return out


def manifest_entries(manifest, actual_sha):
    need(isinstance(manifest, dict) and set(manifest) ==
         {"schema_version", "source", "result", "raw_responses", "files", "transfer_authorized"}
         and type(manifest["schema_version"]) is int and manifest["schema_version"] == 1
         and manifest["source"] == "direct_readonly_local_evidence" and manifest["result"] == "partial"
         and manifest["raw_responses"] == 7 and manifest["transfer_authorized"] is False
         and isinstance(manifest["files"], list) and len(manifest["files"]) == 17
         and digest(encode(manifest)) == actual_sha, "manifest_invalid")
    services = ("clients",) + PAGES
    allowed = {f"api-raw/{i:03d}-{service}.{ext}" for i, service in enumerate(services, 1)
               for ext in ("response.bin", "meta.json")}
    allowed |= {"capture-raw.json", "capture-report.json", "partial-index.json"}
    entries = {}
    for file in manifest["files"]:
        need(isinstance(file, dict) and set(file) == {"name", "bytes", "sha256"}
             and isinstance(file["name"], str) and file["name"] in allowed
             and file["name"] not in entries and type(file["bytes"]) is int
             and 0 <= file["bytes"] <= 10_000_000 and hexsha(file["sha256"]), "manifest_entry")
        entries[file["name"]] = file
    need(set(entries) == allowed and sum(f["bytes"] for f in entries.values()) <= 52_000_000,
         "manifest_scope")
    return entries


def original_bytes(value, entry):
    reconstructed = encode(value)
    need(len(reconstructed) == entry["bytes"] and digest(reconstructed) == entry["sha256"],
         "original_hash_mismatch")
    return reconstructed


def read_pages(package, entries, campaign_ids):
    result = {}
    pages = package["response_pages"]
    need(isinstance(pages, list) and len(pages) == len(PAGES), "page_count")
    for seq, (service, page) in enumerate(zip(PAGES, pages, strict=True), 2):
        need(isinstance(page, dict) and set(page) == {
            "service", "state", "body_b64", "body_bytes", "body_sha256", "http_status",
            "method", "sequence", "requested_at_capture_utc", "params"}
            and page["service"] == service and page["sequence"] == seq
            and page["http_status"] == 200 and page["method"] == "get"
            and page["state"] == ("not_returned" if service == "audiencetargets" else "observed")
            and isinstance(page["body_b64"], str) and isinstance(page["requested_at_capture_utc"], str),
            "page_metadata")
        name = f"api-raw/{seq:03d}-{service}.response.bin"
        entry = entries[name]
        try:
            body = base64.b64decode(page["body_b64"], validate=True)
        except (ValueError, UnicodeError):
            raise EvidenceRejected("page_encoding") from None
        need(len(body) == page["body_bytes"] == entry["bytes"]
             and digest(body) == page["body_sha256"] == entry["sha256"], "page_hash")
        meta = page["params"]
        need(isinstance(meta, dict) and meta.get("Page") == {"Limit": 100, "Offset": 0}
             and isinstance(meta.get("FieldNames"), list), "page_request")
        criteria = meta.get("SelectionCriteria")
        selection = "Ids" if service == "campaigns" else "AdImageHashes" if service == "adimages" else "CampaignIds"
        need(isinstance(criteria, dict) and set(criteria) == {selection}
             and isinstance(criteria[selection], list), "page_scope")
        if service != "adimages":
            need(all(pos(i) for i in criteria[selection]) and len(criteria[selection]) == 3
                 and set(criteria[selection]) == campaign_ids, "campaign_scope")
        obj = decode(body)
        need(set(obj) == {"result"} and isinstance(obj["result"], dict), "page_shape")
        rows = obj["result"]
        if service == "audiencetargets":
            need(rows == {}, "target_shape_changed")
            result[service] = None  # not returned, never observed-empty
        else:
            need(set(rows) == {COLLECTIONS[service]}, "page_shape")
            result[service] = rowmap(rows[COLLECTIONS[service]],
                                     "AdImageHash" if service == "adimages" else "Id")
        if service == "adimages":
            need(all(isinstance(h, str) and h for h in criteria[selection])
                 and len(set(criteria[selection])) == len(criteria[selection])
                 and set(criteria[selection]) == set(result[service]), "image_scope")
    return result


def verify_normalized(raw, report, results, expected_ids, guard, entries):
    need(set(raw) == {"campaigns", "adgroups", "keywords", "ads", "targeting", "sitelinks",
                    "callouts", "adimages", "retargetinglists", "creatives", "optional_coverage", "media_coverage"},
         "normalized_shape")
    need(set(report) == {"schema_version", "source", "target", "campaigns", "services", "raw_sha256"}
         and type(report["schema_version"]) is int and report["schema_version"] == 1 and report["source"] == "actual_api_readonly_partial"
         and report["raw_sha256"] == entries["capture-raw.json"]["sha256"], "capture_source")
    target = report["target"]
    need(isinstance(target, dict) and set(target) == {"organization_id", "account_id", "client_id"}
         and all(pos(v) for v in target.values()), "target_shape")
    need(isinstance(guard, dict) and set(guard) ==
         {"client_id", "archived", "identity_check", "body_sha256", "raw_omitted"}
         and guard["client_id"] == target["client_id"] and guard["archived"] == "NO"
         and guard["identity_check"] == "prior_exact_local_guard" and guard["raw_omitted"] == "login_identity"
         and guard["body_sha256"] == entries["api-raw/001-clients.response.bin"]["sha256"], "guard_mismatch")
    for service in CORE:
        need(rowmap(raw[service]) == results[service], "normalized_mismatch")
    c, g, k, a = (results[s] for s in CORE)
    need(set(c) == expected_ids and (len(c), len(g), len(k), len(a)) == (3, 5, 37, 5), "core_scope")
    need(all((row.get("Type"), row.get("Status"), row.get("State")) ==
             ("UNIFIED_CAMPAIGN", "DRAFT", "OFF") for row in c.values()), "state_changed")
    need(all(pos(row.get("CampaignId")) and row["CampaignId"] in c for row in g.values())
         and {r["CampaignId"] for r in g.values()} == expected_ids, "group_scope")
    for rows in (k, a):
        need(all(pos(r.get("AdGroupId")) and r["AdGroupId"] in g
                 and r.get("CampaignId") == g[r["AdGroupId"]]["CampaignId"] for r in rows.values()),
             "child_scope")
    need({r["AdGroupId"] for r in a.values()} == set(g), "ad_scope")
    rc = rowmap(report["campaigns"])
    names = ("Id", "Name", "Type", "Status", "State")
    need(set(rc) == set(c) and all(set(rc[i]) == set(names) and
         all(rc[i].get(field) == c[i].get(field) for field in names) for i in c), "report_scope")
    images = set()
    for row in a.values():
        sub = row.get("ResponsiveAd")
        need(isinstance(sub, dict) and "AdImages" in sub, "image_ref_unknown")
        refs = sub["AdImages"]
        if refs is not None:
            need(isinstance(refs, dict) and isinstance(refs.get("Items"), list), "image_ref_unknown")
            for item in refs["Items"]:
                need(isinstance(item, dict) and isinstance(item.get("ImageHash"), str)
                     and bool(item["ImageHash"]), "image_ref_unknown")
                images.add(item["ImageHash"])
    need(set(results["adimages"]) == images and len(images) == 2
         and rowmap(raw["adimages"], "AdImageHash") == results["adimages"], "image_scope")
    need(results["audiencetargets"] is None and raw["targeting"] is None
         and raw["retargetinglists"] is None, "optional_unknown")
    need(all(raw[k] == [] for k in ("sitelinks", "callouts", "creatives")), "optional_changed")
    services = report["services"]
    need(isinstance(services, dict) and set(services) ==
         {"campaigns", "adgroups", "keywords", "ads", "targeting", "sitelinks", "callouts", "adimages"},
         "coverage_shape")
    need(all(isinstance(v, dict) and set(v) == {"status", "requested", "present", "null", "missing", "unsupported"}
             for v in services.values()), "coverage_shape")
    need(all(isinstance(services[k], dict) and services[k].get("status") == "complete"
             for k in (*CORE, "adimages")), "coverage_core")
    need(services["targeting"].get("status") == "not_returned"
         and isinstance(services["targeting"].get("unsupported"), list)
         and {"NativeMapHOME", "NativeMapCoordinates", "NativeMapRadius"} <= set(services["targeting"]["unsupported"]),
         "target_coverage")
    need(all(services[k].get("status") == "not_applicable" for k in ("sitelinks", "callouts")),
         "optional_coverage")
    need(isinstance(raw["optional_coverage"], dict) and isinstance(raw["optional_coverage"].get("retargetinglists"), dict)
         and isinstance(raw["media_coverage"], dict) and isinstance(raw["media_coverage"].get("creatives"), dict),
         "optional_coverage")
    need(raw["optional_coverage"]["retargetinglists"]["status"] == "not_returned"
         and raw["media_coverage"]["creatives"]["status"] == "not_applicable", "optional_coverage")
    return c, g, k, a


def import_evidence(raw_package, report_package, *, raw_sha, report_sha, raw_size, report_size,
                    campaign_ids, capture_event, source_manifest_sha):
    # Explicit approved file bytes BEFORE parse.
    exact_bytes(raw_package, raw_size, raw_sha)
    exact_bytes(report_package, report_size, report_sha)
    need(isinstance(campaign_ids, (list, tuple)) and len(campaign_ids) == 3
         and all(pos(i) for i in campaign_ids) and len(set(campaign_ids)) == 3, "campaign_scope")
    ids = set(campaign_ids)
    need(isinstance(capture_event, str) and re.fullmatch(r"[a-f0-9]{32}", capture_event)
         and hexsha(source_manifest_sha), "event_scope")
    x, y = decode(raw_package), decode(report_package)
    need(set(x) == {"schema", "source_manifest_sha256", "capture_event", "guard", "normalized_capture",
                    "response_pages", "sendable"} and x["schema"] == "direct-scoped-evidence-v1"
         and x["sendable"] is False, "package_shape")
    need(set(y) == {"schema", "source_manifest", "source_manifest_sha256", "capture_event", "capture_report",
                    "exact_response_pages", "guard_raw_omitted", "raw_excluded_services", "redactions", "mode",
                    "unknown_is_not_empty", "transfer_authorized", "owner_review_required"}
         and y["schema"] == "direct-scoped-review-v1" and y["mode"] == "prepared_six_raw"
         and type(y["redactions"]) is int and y["redactions"] == 0 and y["raw_excluded_services"] == [] and y["exact_response_pages"] == 6
         and y["guard_raw_omitted"] is True and y["unknown_is_not_empty"] is True
         and y["transfer_authorized"] is False and y["owner_review_required"] is True, "package_partial_or_redacted")
    need(x["capture_event"] == y["capture_event"] == capture_event
         and x["source_manifest_sha256"] == y["source_manifest_sha256"] == source_manifest_sha, "event_scope")
    entries = manifest_entries(y["source_manifest"], source_manifest_sha)
    raw, report = x["normalized_capture"], y["capture_report"]
    need(isinstance(raw, dict) and isinstance(report, dict), "normalized_shape")
    # Only the unredacted, hash-identical normalized capture is eligible for the existing offline diff.
    raw_bytes = original_bytes(raw, entries["capture-raw.json"])
    report_bytes = original_bytes(report, entries["capture-report.json"])
    results = read_pages(x, entries, ids)
    c, g, k, a = verify_normalized(raw, report, results, ids, x["guard"], entries)
    private_index = {
        "kind": "observed_id_index_not_independent_manifest", "capture_event": capture_event,
        "campaigns": [{"Id": i} for i in sorted(c)],
        "adgroups": [{"Id": i, "CampaignId": g[i]["CampaignId"]} for i in sorted(g)],
        "ads": [{"Id": i, "CampaignId": a[i]["CampaignId"], "AdGroupId": a[i]["AdGroupId"]} for i in sorted(a)],
        "keyword_ids": sorted(k), "writer_eligible": False,
    }
    summary = {"result": "verified_partial", "campaigns": len(c), "groups": len(g), "phrases": len(k),
               "ads": len(a), "images": len(results["adimages"]), "raw_pages": len(PAGES),
               "targeting": "not_returned", "retargetinglists": "not_returned",
               "home_map": "unsupported", "original_bytes_verified": True,
               "independent_manifest_required": True, "writer_eligible": False, "remote_calls": 0}
    return raw_bytes, report_bytes, private_index, summary


def read(path):
    need(path.is_file() and not path.is_symlink(), "input_path")
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw-package", type=Path, required=True)
    p.add_argument("--report-package", type=Path, required=True)
    for name in ("raw-sha", "report-sha", "capture-event", "source-manifest-sha"):
        p.add_argument("--" + name, required=True)
    for name in ("raw-size", "report-size"):
        p.add_argument("--" + name, type=int, required=True)
    p.add_argument("--campaign-id", type=int, action="append", required=True)
    p.add_argument("--local-output", type=Path, help="New private local directory, must not exist (optional)")
    args = p.parse_args(argv)
    try:
        raw, report, index, summary = import_evidence(read(args.raw_package), read(args.report_package),
            raw_sha=args.raw_sha, report_sha=args.report_sha, raw_size=args.raw_size, report_size=args.report_size,
            campaign_ids=args.campaign_id, capture_event=args.capture_event, source_manifest_sha=args.source_manifest_sha)
        if args.local_output is not None:
            dest = args.local_output.absolute()
            need(not dest.exists() and dest.parent.is_dir()
                 and not any(p.is_symlink() for p in (dest, *dest.parents)), "output_path")
            if os.name == "nt":
                from .capture_private_files import make_private_dir, write_private
                make_private_dir(dest.absolute())
            else:
                os.mkdir(dest, mode=0o700)
            for name, body in (("capture-raw.json", raw), ("capture-report.json", report),
                               ("observed-id-index.json", encode(index))):
                if os.name == "nt":
                    write_private((dest / name).absolute(), body)
                else:
                    fd = os.open(dest / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, "wb") as f:
                        f.write(body)
                        f.flush()
                        os.fsync(f.fileno())
        print(json.dumps(summary, sort_keys=True))
        return 0
    except EvidenceRejected as exc:
        print(json.dumps({"result": "blocked", "reason": str(exc), "remote_calls": 0}))
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        print('{"result":"blocked","reason":"evidence_invalid","remote_calls":0}')
    return 2


if __name__ == "__main__":
    sys.exit(main())
