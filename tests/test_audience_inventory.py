"""Synthetic files only; nothing uses a live account, DB or network."""
import hashlib
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from direct_module.audience_inventory import InventoryRejected, analyze, main


def sample_rows():
    return [
        {"id": 1001, "type": "geo", "owner": "fictional", "name": "regular synthetic",
         "status": "processed", "geo_segment_type": "regular"},
        {"id": 1002, "type": "geo", "owner": "fictional", "name": "condition synthetic",
         "status": "processed", "geo_segment_type": "condition", "times_quantity": 3, "period_length": 30},
        {"id": 1003, "type": "geo", "owner": "fictional", "name": "low synthetic",
         "status": "few_data", "geo_segment_type": "condition", "times_quantity": 6, "period_length": 7},
        {"id": 1004, "type": "geo", "owner": "fictional", "name": "mode not proven",
         "status": "processed", "mode": "home", "reach": 999},
    ]


def pack(selected=None, rows=None):
    rows = sample_rows() if rows is None else rows
    selected = rows if selected is None else selected
    raw = json.dumps({"segments": rows}).encode()
    doc = {"source": "actual_api_readonly", "captured_utc": "2027-01-01T02:00:00Z",
           "pages": [{"page": 0, "sha256": hashlib.sha256(raw).hexdigest()}],
           "selected": selected, "all_count": len(rows)}
    return {"inventory.json": json.dumps(doc).encode(), "page-0.json": raw}


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.files = pack()
        self.path = Path("inventory.json")
        self.addCleanup(patch.stopall)
        patch.object(Path, "is_file", lambda p: p.name in self.files).start()
        patch.object(Path, "is_symlink", return_value=False).start()
        patch.object(Path, "open", lambda path, mode, **kwargs: self.fake_open(path, mode, **kwargs)).start()

    def fake_open(self, path, mode, **kwargs):
        if mode == "rb":
            return io.BytesIO(self.files[path.name])
        if mode == "x":
            if path.name in self.files:
                raise FileExistsError
            self.files[path.name] = b"created"
            return io.StringIO()
        raise AssertionError("unexpected file write")

    def test_verified_counts_unknown_reach_and_modes(self):
        summary, plan = analyze(self.path, 4, [1001, 1002, 1003, 1004])
        self.assertEqual(summary["statuses"], {"ready": 3, "low": 1, "pending": 0, "failed": 0, "unknown": 0})
        self.assertEqual(summary["ready_modes"], {"condition_3_of_30": 1, "regular": 1})
        self.assertEqual(summary["mode_unknown"], 1)
        self.assertEqual(summary["ready_candidate_count"], 2)
        self.assertEqual(summary["reach_unknown"], 4)
        self.assertIsNone(summary["intersection"])
        self.assertIsNone(summary["deduplicated_reach"])
        self.assertEqual(plan["not_candidate_ids"], [1003, 1004])
        self.assertEqual(plan["ready_candidate_ids"], {"regular": [1001], "condition_3_of_30": [1002]})
        self.assertFalse(plan["sendable"])
        self.assertNotIn("fictional", json.dumps(summary))
        self.assertNotIn("mode not proven", json.dumps(summary))
        self.assertIsNone(plan["segments"][-1]["reach"])

    def test_expected_ids_scope(self):
        with self.assertRaisesRegex(InventoryRejected, "selected_ids_mismatch"):
            analyze(self.path, 4, [1001, 1002, 1003, 9999])

    def test_page_hash_mismatch(self):
        self.files["page-0.json"] += b" "
        with self.assertRaisesRegex(InventoryRejected, "page_hash_mismatch"):
            analyze(self.path, 4)

    def test_selected_raw_mismatch(self):
        selected = sample_rows()
        selected[0]["status"] = "few_data"
        self.files = pack(selected=selected)
        with self.assertRaisesRegex(InventoryRejected, "selected_raw_mismatch"):
            analyze(self.path, 4)

    def test_duplicate_and_owner_scope(self):
        rows = sample_rows()
        self.files = pack(rows=rows + [rows[0]])
        with self.assertRaisesRegex(InventoryRejected, "duplicate_segment_id"):
            analyze(self.path, 5)
        rows[1]["owner"] = "another-fictional"
        self.files = pack(rows=rows)
        with self.assertRaisesRegex(InventoryRejected, "owner_scope_mismatch"):
            analyze(self.path, 4)

    def test_non_ready_and_invalid_condition_are_not_candidates(self):
        rows = sample_rows()
        rows[0]["status"] = "uploaded"
        rows[1]["period_length"] = True
        rows[2]["status"] = "processing_failed"
        rows[3]["status"] = "something_unrecognized"
        self.files = pack(rows=rows)
        summary, plan = analyze(self.path, 4)
        self.assertEqual(summary["statuses"], {"ready": 1, "low": 0, "pending": 1, "failed": 1, "unknown": 1})
        self.assertEqual(summary["ready_candidate_count"], 0)
        self.assertEqual(plan["not_candidate_ids"], [1001, 1002, 1003, 1004])

    def test_unfinished_page_chain(self):
        rows = [{"id": n} for n in range(1, 101)]
        self.files = pack(selected=[], rows=rows)
        with self.assertRaisesRegex(InventoryRejected, "incomplete_page_chain"):
            analyze(self.path, 4)

    def test_two_pages_and_unselected_rows(self):
        selected = sample_rows()
        first = selected + [{"id": n} for n in range(1, 97)]
        second = [{"id": 900}]
        raw0, raw1 = (json.dumps({"segments": rows}).encode() for rows in (first, second))
        doc = {"source": "actual_api_readonly", "captured_utc": "2027-01-01T02:00:00Z",
               "pages": [{"page": i, "sha256": hashlib.sha256(raw).hexdigest()}
                         for i, raw in enumerate((raw0, raw1))],
               "selected": selected, "all_count": 101}
        self.files = {"inventory.json": json.dumps(doc).encode(),
                      "page-0.json": raw0, "page-1.json": raw1}
        summary, plan = analyze(self.path, 4)
        self.assertEqual(summary["accessible"], 101)
        self.assertEqual(len(plan["segments"]), 4)
        self.assertTrue(all(row["id"] >= 1001 for row in plan["segments"]))

    def test_duplicate_json_key(self):
        self.files["inventory.json"] = b'{"source":"actual_api_readonly","source":"foreign"}'
        with self.assertRaisesRegex(InventoryRejected, "duplicate_json_key"):
            analyze(self.path, 4)

    def test_cli_summary_and_exclusive_local_plan(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["inventory.json", "--expect-count", "4", "--local-plan"]), 0)
        self.assertEqual(json.loads(output.getvalue())["remote_calls"], 0)
        self.assertIn("audience-plan.json", self.files)
        self.assertNotIn("fictional", output.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["inventory.json", "--expect-count", "4", "--local-plan"]), 2)
            self.assertEqual(main(["inventory.json", "--expect-count", "5"]), 2)


if __name__ == "__main__":
    unittest.main()
