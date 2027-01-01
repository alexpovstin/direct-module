"""Synthetic-only single shell review and reservation regression."""
import copy
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from direct_module.campaign_shell_review import (
    CONFIRM,
    JOURNAL,
    SCHEMA,
    ShellRejected,
    encode,
    main,
    open_journal,
    review,
    synthetic_apply,
)

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
REVISION = "a" * 40


def package():
    return {"schema_version": 1, "target": {"organization_id": 900001, "account_id": 900002,
                                           "client_id": 900003}, "review_revision": REVISION,
            "source_manifest_sha256": "b"*64, "capture_report_sha256": "c"*64,
            "capture_source": "synthetic",
            "existing_campaigns": [{"Id": i, "Name": f"Synthetic Existing {i}", "Type": "UNIFIED_CAMPAIGN",
                                    "Status": "DRAFT", "State": "OFF"} for i in (101, 102, 103)],
            "name": "Synthetic Professional Search", "review_day": "2027-01-01",
            "hold_start": "2027-01-08", "gross_kopecks": 120000, "vat_bps": 2200,
            "accept_dynamic_places": True, "acknowledge_unknown_targeting": True}


class Fake:
    synthetic = True

    def __init__(self, mode=None):
        self.mode = mode
        self.calls = []
        self.plan = None

    def preflight(self, plan):
        self.calls.append("preflight")
        self.plan = plan
        old = plan["existing_campaigns"]
        client = {"ClientId": plan["target"]["client_id"], "Currency": "RUB", "Archived": "NO",
                  "Role": "DELEGATE", "edit_grant": "YES", "vat_bps": 2200, "total": 3,
                  "unarchived": 3, "max_total": 100, "max_unarchived": 100}
        d = {"source": "synthetic", "plan_sha256": plan["plan_sha256"], "checked_at": NOW.isoformat(),
             "target": plan["target"], "client": client, "existing_campaigns": old,
             "name_scope": "same_client_minimal_name_catalog", "scope_approved": True,
             "catalog_complete": True, "uncertain": False, "name_catalog": [r["Name"] for r in old],
             "minimum_weekly_net_micros": 900000000}
        if self.mode == "duplicate":
            d["name_catalog"].append(plan["operation"]["body"]["params"]["Campaigns"][0]["Name"].upper())
            client["total"] += 1
        if self.mode == "unknown":
            d["uncertain"] = True
        if self.mode == "stale":
            d["checked_at"] = (NOW-timedelta(minutes=6)).isoformat()
        if self.mode == "quota":
            client["max_total"] = 3
        if self.mode == "auth":
            client["edit_grant"] = "NO"
        if self.mode == "minimum":
            d["minimum_weekly_net_micros"] = 999999999
        return d

    def add_shell(self, operation):
        self.calls.append("add")
        assert operation["service"] == "campaigns"
        item = operation["body"]["params"]["Campaigns"]
        assert len(item) == 1 and set(item[0]) == {"Name", "StartDate", "UnifiedCampaign"}
        if self.mode == "timeout":
            raise TimeoutError
        return {"AddResults": [{"Id": 501, "Warnings": [{"Code": 1}]} if self.mode == "warning" else {"Id": 501}]}

    def read_created(self, item_id):
        self.calls.append("get")
        plan = self.plan
        obj = copy.deepcopy(plan["operation"]["body"]["params"]["Campaigns"][0])
        obj.update(Id=item_id, Type="UNIFIED_CAMPAIGN", Status="DRAFT", State="OFF", Currency="RUB",
                   Statistics={"Impressions": 0, "Clicks": 0})
        if self.mode == "state_changed":
            obj["State"] = "ON"
        if self.mode == "delivery_unknown":
            obj.pop("Statistics")
        return {"target": plan["target"], "campaign": obj,
                "groups": None if self.mode == "group_unknown" else [],
                "existing_campaigns": plan["existing_campaigns"], "uncertain": False}


def apply(pack, adapter, path, **changes):
    args = {"journal": path, "approval_sha": review(pack)["plan_sha256"], "confirmation": CONFIRM,
            "revision": REVISION, "now": NOW}
    args.update(changes)
    return synthetic_apply(pack, adapter, **args)


class ShellTests(unittest.TestCase):
    def setUp(self):
        # Shared in-memory SQLite exercises the actual reservation transitions, no files required.
        self.uri = "file:shell-" + str(id(self)) + "?mode=memory&cache=shared"
        self.keep = sqlite3.connect(self.uri, uri=True)
        self.keep.execute(SCHEMA)
        self.keep.commit()
        self.addCleanup(self.keep.close)
        self.p = patch("direct_module.campaign_shell_review.open_journal",
                       side_effect=lambda _: sqlite3.connect(self.uri, uri=True))
        self.p.start()
        self.addCleanup(self.p.stop)
        self.path = Path(JOURNAL)

    def test_exact_review_shell_only(self):
        pack = package()
        p = review(pack)
        obj = p["operation"]["body"]["params"]["Campaigns"][0]
        self.assertEqual(p["operation"]["body"]["method"], "add")
        self.assertEqual(set(obj), {"Name", "StartDate", "UnifiedCampaign"})
        self.assertEqual(p["expected_readback"]["State"], "OFF")
        self.assertFalse(p["live_write_enabled"])
        self.assertFalse(p["sendable"])
        self.assertEqual(p["net_microunits"], 983600000)
        self.assertEqual(review(pack)["plan_sha256"], p["plan_sha256"])

    def test_actual_partial_review_but_never_apply(self):
        pack = package()
        pack["capture_source"] = "actual_api_readonly_partial"
        self.assertFalse(review(pack)["sendable"])
        f = Fake()
        with self.assertRaisesRegex(ShellRejected, "synthetic_consent_required"):
            apply(pack, f, self.path)
        self.assertEqual(f.calls, [])

    def test_success_and_historical_no_repeat(self):
        pack = package()
        f = Fake()
        self.assertEqual(apply(pack, f, self.path)["status"], "synthetic_shell_verified")
        self.assertEqual(f.calls, ["preflight", "add", "get"])
        self.assertEqual(apply(pack, f, self.path)["status"], "historical_verified")
        self.assertEqual(f.calls, ["preflight", "add", "get"])
        pack["hold_start"] = "2027-01-09"
        with self.assertRaisesRegex(ShellRejected, "existing_reservation"):
            apply(pack, f, self.path)
        self.assertEqual(f.calls, ["preflight", "add", "get"])

    def test_preflight_guards_no_mutation(self):
        for mode, code in (("duplicate", "duplicate_name"), ("unknown", "fresh_scope_invalid"),
                           ("stale", "fresh_scope_expired"), ("quota", "quota_unverified"),
                           ("auth", "client_unverified"), ("minimum", "minimum_unverified")):
            with self.subTest(mode=mode):
                f = Fake(mode)
                with self.assertRaisesRegex(ShellRejected, code):
                    apply(package(), f, self.path)
                self.assertEqual(f.calls, ["preflight"])
                self.assertEqual(self.keep.execute("SELECT COUNT(*) FROM shell_ops").fetchone(), (0,))

    def test_timeout_reservation_no_replay(self):
        f = Fake("timeout")
        with self.assertRaises(TimeoutError):
            apply(package(), f, self.path)
        self.assertEqual(self.keep.execute("SELECT state,remote_id FROM shell_ops").fetchone(), ("reserved", None))
        with self.assertRaisesRegex(ShellRejected, "existing_reservation"):
            apply(package(), f, self.path)
        self.assertEqual(f.calls, ["preflight", "add"])

    def test_warning_id_preserved_no_replay(self):
        f = Fake("warning")
        with self.assertRaisesRegex(ShellRejected, "add_warning_or_error"):
            apply(package(), f, self.path)
        self.assertEqual(self.keep.execute("SELECT state,remote_id FROM shell_ops").fetchone(), ("created", 501))
        with self.assertRaisesRegex(ShellRejected, "existing_reservation"):
            apply(package(), f, self.path)
        self.assertEqual(f.calls, ["preflight", "add"])

    def test_unknown_readback_blocks(self):
        for mode, code in (("state_changed", "readback_inactive"),
                           ("delivery_unknown", "delivery_unknown"), ("group_unknown", "readback_scope")):
            with self.subTest(mode=mode):
                self.keep.execute("DELETE FROM shell_ops")
                self.keep.commit()
                f = Fake(mode)
                with self.assertRaisesRegex(ShellRejected, code):
                    apply(package(), f, self.path)
                self.assertEqual(self.keep.execute("SELECT state FROM shell_ops").fetchone(), ("created",))
                self.assertEqual(f.calls, ["preflight", "add", "get"])
                with self.assertRaisesRegex(ShellRejected, "existing_reservation"):
                    apply(package(), f, self.path)

    def test_hold_budget_revision_and_consent(self):
        pack = package()
        pack["hold_start"] = "2027-01-07"
        with self.assertRaisesRegex(ShellRejected, "hold_too_short"):
            review(pack)
        pack = package()
        pack["gross_kopecks"] += 1
        with self.assertRaisesRegex(ShellRejected, "budget_requires_new_contract"):
            review(pack)
        f = Fake()
        with self.assertRaisesRegex(ShellRejected, "synthetic_consent_required"):
            apply(package(), f, self.path, revision="b"*40)
        self.assertEqual(f.calls, [])

    def test_cli_summary_dry_run(self):
        buffer = io.StringIO()
        with patch.object(Path, "open", return_value=io.BytesIO(encode(package()))), redirect_stdout(buffer):
            self.assertEqual(main(["synthetic.json", "--summary"]), 0)
        result = json.loads(buffer.getvalue())
        self.assertEqual(result["operations"], 1)
        self.assertEqual(result["remote_calls"], 0)
        self.assertFalse(result["sendable"])

    def test_file_journal_no_foreign_mutation(self):
        self.p.stop()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / JOURNAL
            db = open_journal(path)
            db.close()
            db = open_journal(path)
            db.close()
            other = Path(d) / "other"
            other.mkdir()
            foreign = other / JOURNAL
            with sqlite3.connect(foreign) as db:
                db.execute("CREATE TABLE unrelated (value INTEGER)")
            db.close()
            before = foreign.read_bytes()
            with self.assertRaisesRegex(ShellRejected, "journal_schema"):
                open_journal(foreign)
            self.assertEqual(before, foreign.read_bytes())


if __name__ == "__main__":
    unittest.main()
