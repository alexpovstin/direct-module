"""Read a local, raw-linked Audience inventory; never call an advertising API."""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

MAX_BYTES = 10_000_000
MAX_PAGES = 3
PAGE_SIZE = 100
MODES = {"last", "regular", "home", "work", "condition"}
STATES = {
    "processed": "ready",
    "few_data": "low",
    "uploaded": "pending",
    "is_processed": "pending",
    "is_updated": "pending",
    "processing_failed": "failed",
}
POLICY = {
    "search": "G AND Q AND (R1 OR R2), when segments are attached; otherwise G AND Q",
    "network": "G AND (Q OR T OR R1 OR R2)",
    "strict_intersection": "One retargeting list: ANY(geo) AND ANY(profile) AND NONE(conversions)",
    "residents_search": "HOME geography AND search intent; separate optional segment experiment",
    "professionals_search": "Approved geography AND professional search intent",
    "residents_network": "HOME geography AND one ready geo condition; no extra OR seeds",
    "professionals_network": "Approved geography AND (professional phrases OR interests)",
    "visit_comparison": "ANY(3d/30d) AND NONE(6d/7d) versus ANY(6d/7d), after matched geography review",
    "requirements": [
        "Confirm Direct goal/scope availability and EPK compatibility",
        "Confirm native HOME geography independently; regular does not mean home",
        "Confirm geometry for comparisons; do not infer subset or overlap from mode",
        "Exclude non-ready segments, review automatic targeting and all OR conditions",
    ],
    "overlap": None,
    "reach": None,
    "live_write_enabled": False,
}


class InventoryRejected(ValueError):
    """Fixed diagnostic codes only; never expose raw customer values."""


def need(ok, reason):
    if not ok:
        raise InventoryRejected(reason)


def json_keys(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "duplicate_json_key")
        out[key] = value
    return out


def invalid_constant(_):
    raise InventoryRejected("invalid_json_number")


def read_json(path):
    need(path.is_file() and not path.is_symlink(), "missing_evidence_file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    need(0 < len(raw) <= MAX_BYTES, "evidence_size")
    try:
        value = json.loads(raw, object_pairs_hook=json_keys, parse_constant=invalid_constant)
    except (UnicodeError, RecursionError, json.JSONDecodeError):
        raise InventoryRejected("invalid_json") from None
    return value, hashlib.sha256(raw).hexdigest()


def positive(value):
    return type(value) is int and 0 < value < 2**63


def text(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 1024


def dated(value):
    if not text(value):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is not None
    except ValueError:
        return False


def row_map(rows):
    need(isinstance(rows, list), "invalid_segments_array")
    result = {}
    for row in rows:
        need(isinstance(row, dict) and positive(row.get("id")), "invalid_segment_id")
        key = row["id"]
        need(key not in result, "duplicate_segment_id")
        result[key] = row
    return result


def mode_for(row):
    mode = row.get("geo_segment_type")
    if not isinstance(mode, str) or mode not in MODES:
        return None
    if mode == "condition":
        days, times = row.get("period_length"), row.get("times_quantity")
        if not (positive(days) and positive(times) and 1 <= times <= days <= 90):
            return None
        return f"condition_{times}_of_{days}"
    # Do not infer duration from a name, or a home classification from regular.
    return mode


def geometry_presence(row):
    return "returned_unverified" if any(row.get(k) is not None for k in ("polygons", "points", "radius")) \
        else "unavailable"


def analyze(path, expected_count, expected_ids=()):
    """Verify local snapshot against original pages; scope is selected, not all accessible rows."""
    need(positive(expected_count) and expected_count <= PAGE_SIZE * MAX_PAGES, "invalid_expected_count")
    need(not expected_ids or len(expected_ids) == expected_count == len(set(expected_ids))
         and all(positive(i) for i in expected_ids), "invalid_expected_ids")
    doc, digest = read_json(path)
    need(isinstance(doc, dict) and doc.get("source") == "actual_api_readonly"
         and dated(doc.get("captured_utc")), "invalid_capture_source")
    pages = doc.get("pages")
    need(isinstance(pages, list) and 1 <= len(pages) <= MAX_PAGES, "invalid_page_count")
    all_rows = {}
    for i, meta in enumerate(pages):
        need(isinstance(meta, dict) and type(meta.get("page")) is int and meta["page"] == i
             and isinstance(meta.get("sha256"), str) and re.fullmatch(r"[a-fA-F0-9]{64}", meta["sha256"]),
             "invalid_page_metadata")
        raw, page_sha = read_json(path.parent / f"page-{i}.json")
        need(page_sha == meta["sha256"].lower(), "page_hash_mismatch")
        need(isinstance(raw, dict), "invalid_page_object")
        rows = row_map(raw.get("segments"))
        # Original trusted-v1 collector stops on the first short page.
        need(len(rows) == PAGE_SIZE if i < len(pages)-1 else len(rows) < PAGE_SIZE,
             "incomplete_page_chain")
        need(not (all_rows.keys() & rows.keys()), "duplicate_segment_id")
        all_rows.update(rows)
    need(type(doc.get("all_count")) is int and doc["all_count"] == len(all_rows), "total_mismatch")
    selected = row_map(doc.get("selected"))
    need(len(selected) == expected_count, "selected_count_mismatch")
    need(not expected_ids or selected.keys() == set(expected_ids), "selected_ids_mismatch")
    for key, row in selected.items():
        need(key in all_rows and json.dumps(all_rows[key], sort_keys=True, allow_nan=False)
             == json.dumps(row, sort_keys=True, allow_nan=False), "selected_raw_mismatch")
        need(row.get("type") == "geo" and text(row.get("owner")) and text(row.get("name")),
             "selected_scope_mismatch")
    need(len({row["owner"] for row in selected.values()}) == 1, "owner_scope_mismatch")

    statuses = {k: 0 for k in ("ready", "low", "pending", "failed", "unknown")}
    modes = {}
    blocked = []
    normalized = []
    for key, row in sorted(selected.items()):
        status = row.get("status")
        state = STATES.get(status, "unknown") if isinstance(status, str) else "unknown"
        statuses[state] += 1
        mode = mode_for(row)
        if state == "ready" and mode is not None:
            modes.setdefault(mode, []).append(key)
        else:
            blocked.append(key)
        normalized.append({
            "id": key, "name": row["name"], "state": state, "mode_key": mode,
            "geometry": geometry_presence(row), "reach": None,
        })
    candidate_count = sum(map(len, modes.values()))
    summary = {
        "result": "snapshot_verified",
        "source": "actual_api_readonly",
        "capture_sha256": digest,
        "captured_utc": doc["captured_utc"],
        "selected": len(selected),
        "accessible": len(all_rows),
        "statuses": statuses,
        "mode_unknown": sum(row["mode_key"] is None for row in normalized),
        "ready_candidate_count": candidate_count,
        "blocked_count": len(blocked),
        "ready_modes": {key: len(ids) for key, ids in sorted(modes.items())},
        "geometry_unverified": len(normalized),
        "reach_unknown": len(normalized),
        "deduplicated_reach": None,
        "intersection": None,
        "scope_owner_observed": True,
        "scope_ids_independently_checked": bool(expected_ids),
        "remote_calls": 0,
        "live_write_enabled": False,
    }
    # Local-only data. IDs are candidate references, never a ready API payload.
    local_plan = {
        "schema_version": 1,
        "summary": summary,
        "segments": normalized,
        "ready_candidate_ids": modes,
        "not_candidate_ids": blocked,
        "rules": POLICY,
        "sendable": False,
    }
    return summary, local_plan


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path, help="Local inventory.json beside original page JSON files")
    p.add_argument("--expect-count", type=int, required=True)
    p.add_argument("--expect-id", type=int, action="append", default=[])
    p.add_argument("--local-plan", action="store_true", help="Create local-only audience-plan.json once")
    args = p.parse_args(argv)
    try:
        summary, local_plan = analyze(args.inventory, args.expect_count, args.expect_id)
        if args.local_plan:
            target = args.inventory.parent / "audience-plan.json"
            # Exclusive create, never replace any existing file or link.
            with target.open("x", encoding="utf-8") as handle:
                json.dump(local_plan, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
        print(json.dumps(summary, ensure_ascii=True, sort_keys=True, allow_nan=False))
        return 0
    except InventoryRejected as exc:
        print(json.dumps({"result": "blocked", "reason": str(exc), "remote_calls": 0}))
    except (OSError, ValueError, RecursionError):
        print('{"result":"blocked","reason":"local_evidence_error","remote_calls":0}')
    return 2


if __name__ == "__main__":
    sys.exit(main())
