"""Build a local non-sendable cohort comparison from verified Audience and Direct evidence."""
import argparse
import json
import math
import sys
from pathlib import Path

from .audience_inventory import (
    InventoryRejected,
    analyze,
    mode_for,
    need,
    positive,
    read_json,
    row_map,
)

SHORT = "condition_3_of_30"
FREQUENT = "condition_6_of_7"
MODES = ("regular", SHORT, FREQUENT)


def remote_id(value):
    # Live4 may represent the same positive ID as an integer or decimal string.
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        value = int(value)
    need(positive(value), "invalid_direct_goal_id")
    return value


def direct_file(root, service):
    raw = root / (service + ".response.bin")
    doc, digest = read_json(raw)
    meta, _ = read_json(root / (service + ".meta.json"))
    need(isinstance(meta, dict) and meta.get("source") == "actual_api_readonly"
         and meta.get("service") == service and meta.get("http_status") == 200
         and meta.get("complete") is True and meta.get("truncated") is False
         and meta.get("content_encoding") == "identity"
         and meta.get("saved_sha256") == digest
         and type(meta.get("saved_bytes")) is int and meta["saved_bytes"] == raw.stat().st_size,
         "direct_raw_metadata_mismatch")
    need(isinstance(doc, dict), "invalid_direct_raw")
    return doc, digest


def crosswalk(inventory, inv_summary, rows, path):
    inv, digest = read_json(inventory)
    need(digest == inv_summary["capture_sha256"], "inventory_changed")
    need(len(inv["pages"]) == 1, "unsupported_crosswalk_page_count")
    x, _ = read_json(path)
    need(isinstance(x, dict) and x.get("source") == "actual_api_readonly_label_crosswalk"
         and x.get("sendable") is False and x.get("audience_sha256") == inv["pages"][0]["sha256"]
         and isinstance(x.get("pairs"), list), "invalid_crosswalk")
    guard, _ = direct_file(path.parent, "guard")
    live, live_sha = direct_file(path.parent, "live")
    need(x.get("direct_sha256") == live_sha, "direct_hash_mismatch")
    result = guard.get("result")
    clients = result.get("Clients") if isinstance(result, dict) else None
    need(isinstance(clients, list) and len(clients) == 1 and isinstance(clients[0], dict)
         and isinstance(clients[0].get("Login"), str) and bool(clients[0]["Login"].strip())
         and clients[0].get("Archived") == "NO", "invalid_direct_guard")
    login = clients[0]["Login"].casefold()
    data = live.get("data")
    need(isinstance(data, list), "invalid_live_goal_array")
    own = [r for r in data if isinstance(r, dict) and isinstance(r.get("Login"), str)
           and r["Login"].casefold() == login and r.get("Type") == "audience_segment"]
    own_by_name = {}
    seen_goals = set()
    for row in own:
        name, goal = row.get("Name"), remote_id(row.get("GoalID"))
        need(isinstance(name, str) and name.strip() and name not in own_by_name
             and goal not in seen_goals, "ambiguous_direct_goal")
        own_by_name[name] = goal
        seen_goals.add(goal)
    ready = {i for i, row in rows.items() if row.get("status") == "processed"}
    need(len(own) == len(ready) == len(x["pairs"]), "incomplete_crosswalk")
    names = {}
    for row in rows.values():
        names[row["name"]] = names.get(row["name"], 0) + 1
    mapped = {}
    for pair in x["pairs"]:
        need(isinstance(pair, dict) and pair.get("sendable") is False
             and pair.get("evidence") == "exact_unique_label_same_client"
             and pair.get("status") == "processed" and positive(pair.get("audience_id"))
             and positive(pair.get("direct_goal_id")), "invalid_crosswalk_pair")
        aid, goal = pair["audience_id"], pair["direct_goal_id"]
        need(aid in ready and aid not in mapped and names[rows[aid]["name"]] == 1
             and own_by_name.get(rows[aid]["name"]) == goal and goal not in mapped.values(),
             "crosswalk_evidence_mismatch")
        mapped[aid] = goal
    need(set(mapped) == ready, "incomplete_crosswalk")
    return mapped


def point(row):
    need(isinstance(row, dict), "invalid_geometry")
    lat, lon = row.get("latitude"), row.get("longitude")
    need(type(lat) in {int, float} and type(lon) in {int, float}
         and -90 <= lat <= 90 and -180 <= lon <= 180
         and math.isfinite(lat) and math.isfinite(lon), "invalid_geometry")
    return lat, lon


def ring(poly):
    need(isinstance(poly, dict) and isinstance(poly.get("points"), list)
         and 4 <= len(poly["points"]) <= 1000, "invalid_geometry")
    pts = tuple(point(p) for p in poly["points"])
    need(pts[0] == pts[-1] and len(set(pts[:-1])) == len(pts)-1, "invalid_geometry")
    vertices = pts[:-1]
    # Exact coordinate equality only; normalize the ring starting point and direction.
    a = min(range(len(vertices)), key=vertices.__getitem__)
    forward = vertices[a:] + vertices[:a]
    reverse = (forward[0],) + tuple(reversed(forward[1:]))
    need(any((vertices[i][0]-vertices[0][0])*(vertices[1][1]-vertices[0][1]) !=
             (vertices[1][0]-vertices[0][0])*(vertices[i][1]-vertices[0][1])
             for i in range(2, len(vertices))), "invalid_geometry")
    return min(forward, reverse)


def geometry(row):
    polygons = row.get("polygons")
    points, radius = row.get("points"), row.get("radius")
    if polygons is not None:
        need(points is None and radius is None and isinstance(polygons, list)
             and 1 <= len(polygons) <= 10, "ambiguous_geometry")
        shapes = tuple(sorted(ring(p) for p in polygons))
        need(len(set(shapes)) == len(shapes), "ambiguous_geometry")
        return "polygon", shapes
    if points is None or radius is None:
        return None
    need(type(radius) is int and 500 <= radius <= 10_000 and isinstance(points, list)
         and 1 <= len(points) <= 100, "invalid_geometry")
    coords = tuple(sorted(point(p) for p in points))
    need(len(set(coords)) == len(coords), "ambiguous_geometry")
    return "circle", radius, coords


def compare(inventory, crosswalk_path, expected_count, expected_ids=()):
    inv_summary, _ = analyze(inventory, expected_count, expected_ids)
    doc, digest = read_json(inventory)
    need(digest == inv_summary["capture_sha256"], "inventory_changed")
    rows = row_map(doc["selected"])
    mapped = crosswalk(inventory, inv_summary, rows, crosswalk_path)
    totals = {m: sum(r.get("status") == "processed" and mode_for(r) == m for r in rows.values())
              for m in MODES}
    summary = {
        "result": "blocked_geometry",
        "selected": len(rows),
        "ready_joined": len(mapped),
        "regular_ready": totals["regular"],
        "short_ready": totals[SHORT],
        "frequent_ready": totals[FREQUENT],
        "geometry_unknown": 0,
        "geometry_ambiguous": 0,
        "matched_geometries": 0,
        "short_unpaired": totals[SHORT],
        "frequent_unpaired": totals[FREQUENT],
        "reach": None,
        "overlap": None,
        "remote_calls": 0,
        "sendable": False,
    }
    by_mode = {SHORT: {}, FREQUENT: {}}
    for aid, row in rows.items():
        mode = mode_for(row)
        if aid not in mapped or mode not in by_mode:
            continue
        try:
            geo = geometry(row)
        except InventoryRejected:
            summary["geometry_ambiguous"] += 1
            continue
        if geo is None:
            summary["geometry_unknown"] += 1
        elif geo in by_mode[mode]:
            summary["geometry_ambiguous"] += 1
        else:
            by_mode[mode][geo] = aid
    shared = by_mode[SHORT].keys() & by_mode[FREQUENT].keys()
    summary["matched_geometries"] = len(shared)
    summary["short_unpaired"] = totals[SHORT] - len(shared)
    summary["frequent_unpaired"] = totals[FREQUENT] - len(shared)
    if summary["geometry_unknown"] or summary["geometry_ambiguous"]:
        return summary, None
    if not shared:
        summary["result"] = "blocked_no_pairs"
        return summary, None
    pairs = sorted((by_mode[SHORT][g], by_mode[FREQUENT][g]) for g in shared)
    short_goals = sorted(mapped[s] for s, _ in pairs)
    frequent_goals = sorted(mapped[f] for _, f in pairs)
    summary["result"] = "comparison_draft"
    plan = {
        "schema_version": 1,
        "source": "local_verified_labels_and_exact_geo",
        "sendable": False,
        "summary": summary,
        "pairs": [{"short_audience_id": s, "frequent_audience_id": f,
                   "short_direct_goal_id": mapped[s], "frequent_direct_goal_id": mapped[f]} for s, f in pairs],
        "comparison": [
            {"label": "occasional_candidate",
             "join": "AND", "conditions": [{"kind": "ANY", "direct_goal_ids": short_goals},
                                           {"kind": "NONE", "direct_goal_ids": frequent_goals}]},
            {"label": "frequent_candidate",
             "join": "AND", "conditions": [{"kind": "ANY", "direct_goal_ids": frequent_goals}]},
        ],
        "limitations": [
            "Label crosswalk is not API write authorization; verify EPK targets and scope.",
            "Only explicit identical coordinates/radius or polygon ring vertices; no coverage inference.",
            "No deduplicated reach, person, home, profession or subset claim.",
            "Groups are logically disjoint for identical snapshots only; actual delivery not measured.",
        ],
    }
    return summary, plan


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path)
    p.add_argument("crosswalk", type=Path)
    p.add_argument("--expect-count", type=int, required=True)
    p.add_argument("--expect-id", type=int, action="append", default=[])
    p.add_argument("--local-plan", action="store_true")
    args = p.parse_args(argv)
    try:
        summary, plan = compare(args.inventory, args.crosswalk, args.expect_count, args.expect_id)
        if args.local_plan and plan is not None:
            with (args.crosswalk.parent / "audience-intersection-plan.json").open("x", encoding="utf-8") as f:
                json.dump(plan, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.write("\n")
        print(json.dumps(summary, sort_keys=True, allow_nan=False))
        return 0 if plan is not None else 2
    except InventoryRejected as exc:
        print(json.dumps({"result": "blocked_evidence", "reason": str(exc), "remote_calls": 0}))
    except (OSError, ValueError, RecursionError):
        print('{"result":"blocked_evidence","reason":"local_evidence_error","remote_calls":0}')
    return 2


if __name__ == "__main__":
    sys.exit(main())
