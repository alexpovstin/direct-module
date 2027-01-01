"""Synthetic crosswalk, exact geometry and fail-closed local CLI tests."""
import hashlib
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from direct_module.audience_intersection import compare, geometry, main
from direct_module.audience_inventory import InventoryRejected


def rows_for_test():
    coords = [{"latitude": 54.6, "longitude": 55.8}, {"latitude": 54.7, "longitude": 55.9}]
    def row(i, mode, period=None, times=None):
        data = {"id": i, "name": f"fictional-{i}", "type": "geo", "owner": "fictional",
                "status": "processed", "geo_segment_type": mode, "radius": 500, "points": coords[:]}
        if period is not None:
            data.update(period_length=period, times_quantity=times)
        return data
    return [row(1001, "regular"), row(1002, "condition", 30, 3), row(1003, "condition", 7, 6)]


def bytes_json(value):
    return json.dumps(value, allow_nan=False).encode()


def make_files(rows=None, *, crosswalk_edit=None, own_edit=None):
    rows = rows_for_test() if rows is None else rows
    raw = bytes_json({"segments": rows})
    audience_sha = hashlib.sha256(raw).hexdigest()
    inv = {"source": "actual_api_readonly", "captured_utc": "2027-01-01T02:00:00Z",
           "pages": [{"page": 0, "sha256": audience_sha}], "selected": rows, "all_count": len(rows)}
    guard = {"result": {"Clients": [{"Login": "fictional-login", "Archived": "NO"}]}}
    ready = [r for r in rows if r["status"] == "processed"]
    goal_ids = [9001, 9123, 8613, 9912, 9966, 9980]
    own = [{"Login": "FICTIONAL-LOGIN", "Name": r["name"], "GoalID": goal_ids[i],
            "Type": "audience_segment"} for i, r in enumerate(ready)]
    if own_edit:
        own_edit(own)
    pairs = [{"audience_id": r["id"], "direct_goal_id": goal_ids[i],
              "status": "processed", "evidence": "exact_unique_label_same_client", "sendable": False}
             for i, r in enumerate(ready)]
    live = {"data": own + [{"Login": "other", "Type": "audience_segment", "GoalID": 3,
                            "Name": "unselected-private"}]}
    files = {"inventory.json": bytes_json(inv), "page-0.json": raw}
    digests = {}
    for service, data in (("guard", guard), ("live", live)):
        body = bytes_json(data)
        digests[service] = hashlib.sha256(body).hexdigest()
        meta = {"source": "actual_api_readonly", "service": service, "http_status": 200,
                "complete": True, "truncated": False, "content_encoding": "identity",
                "saved_sha256": digests[service], "saved_bytes": len(body)}
        files[service + ".meta.json"] = bytes_json(meta)
        files[service + ".response.bin"] = body
    x = {"source": "actual_api_readonly_label_crosswalk", "audience_sha256": audience_sha,
         "direct_sha256": digests["live"], "pairs": pairs, "sendable": False}
    if crosswalk_edit:
        crosswalk_edit(x)
    files["direct-audience-crosswalk.json"] = bytes_json(x)
    return files


class IntersectionTests(unittest.TestCase):
    def setUp(self):
        self.files = make_files()
        self.inventory = Path("inventory.json")
        self.crosswalk = Path("direct-audience-crosswalk.json")
        self.addCleanup(patch.stopall)
        patch.object(Path, "is_file", lambda p: p.name in self.files).start()
        patch.object(Path, "is_symlink", return_value=False).start()
        patch.object(Path, "open", lambda p, mode, **kw: self.fake_open(p, mode)).start()
        patch.object(Path, "stat", lambda p: SimpleNamespace(st_size=len(self.files[p.name]))).start()

    def fake_open(self, path, mode):
        if mode == "rb":
            return io.BytesIO(self.files[path.name])
        if mode == "x":
            if path.name in self.files:
                raise FileExistsError
            self.files[path.name] = b"created"
            return io.StringIO()
        raise AssertionError("unexpected file action")

    def test_exact_circle_and_direct_ids(self):
        rows = rows_for_test()
        rows[2]["points"] = list(reversed(rows[2]["points"]))
        self.files = make_files(rows)
        summary, plan = compare(self.inventory, self.crosswalk, 3, [1001, 1002, 1003])
        self.assertEqual(summary["result"], "comparison_draft")
        self.assertEqual(summary["matched_geometries"], 1)
        self.assertEqual(summary["regular_ready"], 1)
        self.assertEqual(summary["short_ready"], 1)
        self.assertEqual(summary["frequent_ready"], 1)
        self.assertIsNone(summary["reach"])
        self.assertIsNone(summary["overlap"])
        self.assertFalse(plan["sendable"])
        self.assertEqual(plan["comparison"][0]["conditions"], [
            {"kind": "ANY", "direct_goal_ids": [9123]}, {"kind": "NONE", "direct_goal_ids": [8613]}])
        self.assertEqual(plan["comparison"][1]["conditions"], [{"kind": "ANY", "direct_goal_ids": [8613]}])

    def test_missing_geometry_blocks_even_if_other_pairs(self):
        rows = rows_for_test()
        extra = dict(rows[2], id=1004, name="fictional-1004")
        extra.pop("points")
        rows.append(extra)
        self.files = make_files(rows)
        summary, plan = compare(self.inventory, self.crosswalk, 4)
        self.assertEqual(summary["matched_geometries"], 1)
        self.assertEqual(summary["result"], "blocked_geometry")
        self.assertEqual(summary["geometry_unknown"], 1)
        self.assertIsNone(plan)

    def test_point_or_radius_difference_not_inferred(self):
        rows = rows_for_test()
        rows[2]["radius"] = 501
        self.files = make_files(rows)
        summary, plan = compare(self.inventory, self.crosswalk, 3)
        self.assertEqual(summary["result"], "blocked_no_pairs")
        self.assertIsNone(plan)
        rows[2]["radius"] = 500
        rows[2]["points"] = [{"latitude": 54.600000001, "longitude": 55.8}, rows[2]["points"][1]]
        self.files = make_files(rows)
        self.assertEqual(compare(self.inventory, self.crosswalk, 3)[0]["matched_geometries"], 0)

    def test_duplicate_geometry_per_mode_blocks(self):
        rows = rows_for_test()
        rows.append(dict(rows[1], id=1004, name="fictional-1004"))
        self.files = make_files(rows)
        summary, plan = compare(self.inventory, self.crosswalk, 4)
        self.assertEqual(summary["geometry_ambiguous"], 1)
        self.assertIsNone(plan)

    def test_polygon_ring_normalization_and_invalid_mix(self):
        p = [{"latitude": 54.0, "longitude": 55.0}, {"latitude": 54.1, "longitude": 55.0},
             {"latitude": 54.1, "longitude": 55.1}]
        a = {"polygons": [{"points": p+[p[0]]}]}
        b = {"polygons": [{"points": [p[2], p[1], p[0], p[2]]}]}
        self.assertEqual(geometry(a), geometry(b))
        with self.assertRaises(InventoryRejected):
            geometry(dict(a, radius=500, points=p))
        with self.assertRaises(InventoryRejected):
            geometry({"polygons": [{"points": p+[p[1]]}]})

    def test_crosswalk_wrong_goal_and_incomplete(self):
        self.files = make_files(crosswalk_edit=lambda x: x["pairs"][1].update(direct_goal_id=1002))
        with self.assertRaisesRegex(InventoryRejected, "crosswalk_evidence_mismatch"):
            compare(self.inventory, self.crosswalk, 3)
        self.files = make_files(crosswalk_edit=lambda x: x["pairs"].pop())
        with self.assertRaisesRegex(InventoryRejected, "incomplete_crosswalk"):
            compare(self.inventory, self.crosswalk, 3)

    def test_hash_and_live_client(self):
        self.files = make_files()
        self.files["live.response.bin"] += b" "
        with self.assertRaisesRegex(InventoryRejected, "direct_raw_metadata_mismatch"):
            compare(self.inventory, self.crosswalk, 3)
        self.files = make_files(crosswalk_edit=lambda x: x.update(audience_sha256="0"*64))
        with self.assertRaisesRegex(InventoryRejected, "invalid_crosswalk"):
            compare(self.inventory, self.crosswalk, 3)
        self.files = make_files(own_edit=lambda x: x[0].update(Login="other"))
        with self.assertRaisesRegex(InventoryRejected, "incomplete_crosswalk"):
            compare(self.inventory, self.crosswalk, 3)

    def test_low_readiness_no_group(self):
        rows = rows_for_test()
        rows[2]["status"] = "few_data"
        self.files = make_files(rows)
        summary, plan = compare(self.inventory, self.crosswalk, 3)
        self.assertEqual(summary["ready_joined"], 2)
        self.assertEqual(summary["frequent_ready"], 0)
        self.assertIsNone(plan)

    def test_cli_no_leak_and_exclusive_output(self):
        argv = ["inventory.json", "direct-audience-crosswalk.json", "--expect-count", "3", "--local-plan"]
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(argv), 0)
        self.assertNotIn("fictional", out.getvalue())
        self.assertNotIn("9123", out.getvalue())
        self.assertIn("audience-intersection-plan.json", self.files)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(argv), 2)
        rows = rows_for_test()
        rows[2].pop("radius")
        self.files = make_files(rows)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(argv), 2)
        self.assertNotIn("audience-intersection-plan.json", self.files)


if __name__ == "__main__":
    unittest.main()
