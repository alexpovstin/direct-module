"""Synthetic only: exercise actual-shell guards with fabricated RPC replies."""
import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from direct_module.campaign_shell_actual import (
    CONFIRM,
    REVIEW_REV,
    NativeApi,
    authorized_plan,
    execute,
    legacy_name_collision,
    minimum,
    package_from_report,
    preflight,
)
from direct_module.campaign_shell_review import ShellRejected, encode, review, sha

NOW = datetime(2027, 1, 1, 9, tzinfo=UTC)


def fixture():
    # Fabricated IDs and names. The source label is intentional to exercise the actual guard.
    report = {"schema_version": 1, "source": "actual_api_readonly_partial",
              "target": {"organization_id": 900001, "account_id": 900002, "client_id": 900003},
              "campaigns": [{"Id": i, "Name": f"Synthetic Existing {i}", "Type": "UNIFIED_CAMPAIGN",
                             "Status": "DRAFT", "State": "OFF"} for i in (101, 102, 103)]}
    raw = encode(report)
    pack = package_from_report(raw, report_sha=sha(raw), manifest_sha="a"*64,
                               name="Synthetic New Search", review_day="2027-01-01",
                               hold_start="2027-01-09")
    plan = review(pack)
    return pack, authorized_plan(pack, input_sha=plan["source_package_sha256"],
                                 plan_sha=plan["plan_sha256"], confirmation=CONFIRM)


class FakeApi:
    def __init__(self, plan, mode=None):
        self.plan, self.mode, self.calls = plan, mode, []
        self.new = copy.deepcopy(plan["operation"]["body"]["params"]["Campaigns"][0])
        self.new.update(Id=999, Type="UNIFIED_CAMPAIGN", State="OFF", Status="DRAFT",
                        Currency="RUB", Statistics={"Impressions": 0, "Clicks": 0})

    def get(self, service, params):
        self.calls.append(service)
        mode = self.mode
        old = copy.deepcopy(self.plan["existing_campaigns"])
        if service == "clients":
            return {"Clients": [{"ClientId": 900003, "Login": "synthetic", "Type": "SUBCLIENT",
                                "Currency": "RUB", "VatRate": 22, "Archived": "NO",
                                "ForbiddenPlatform": "NONE", "AvailableCampaignTypes": ["UNIFIED_CAMPAIGN"],
                                "Grants": [{"Privilege": "EDIT_CAMPAIGNS",
                                            "Value": "NO" if mode == "grant" else "YES"}],
                                "Representatives": [{"Login": "synthetic",
                                                     "Role": "READONLY" if mode == "role" else "DELEGATE"}],
                                "Restrictions": [{"Element": "CAMPAIGNS_TOTAL_PER_CLIENT",
                                                  "Value": 3 if mode == "quota" else 10},
                                                 {"Element": "CAMPAIGNS_UNARCHIVED_PER_CLIENT", "Value": 10}]}]}
        if service == "dictionaries":
            return {"Currencies": [{"Currency": "RUB", "Properties": [
                {"Name": "MinimumWeeklySpendLimit", "Value": "1000000000" if mode == "minimum"
                 else "300000000"}]}]}
        if service == "adgroups":
            return {} if mode == "groups_unknown" else {"AdGroups": []}
        if params["SelectionCriteria"] == {}:
            batch = [{k: r[k] for k in ("Id", "Name", "State")} for r in old]
            if mode == "duplicate":
                batch.append({"Id": 120, "Name": self.new["Name"].upper(), "State": "ARCHIVED"})
            if mode == "pagination":
                return {"Campaigns": batch, "LimitedBy": 99}
            return {"Campaigns": batch}
        if "UnifiedCampaignFieldNames" in params:
            if mode == "state_changed":
                self.new["State"] = "ON"
            return {"Campaigns": old+[self.new]}
        if mode == "old_changed":
            old[0]["Status"] = "ACCEPTED"
        return {"Campaigns": old}

    def add(self, operation):
        self.calls.append("add")
        assert operation == self.plan["operation"]
        if self.mode == "timeout":
            raise TimeoutError
        return {"AddResults": [{"Id": 999, "Warnings": [{"Code": 12}]} if self.mode == "warning"
                               else {"Id": 999}]}


class ActualShellTests(unittest.TestCase):
    def setUp(self):
        self.pack, self.plan = fixture()
        self.assertEqual(self.pack["review_revision"], REVIEW_REV)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).absolute()

    def run_one(self, api, report=None, now=lambda: NOW):
        report = {} if report is None else report
        execute(self.plan, api, "synthetic", self.path, now, report)
        return report

    def test_exact_hash_and_budget(self):
        self.assertEqual(self.plan["net_microunits"], 983600000)
        with self.assertRaisesRegex(ShellRejected, "approval_mismatch"):
            authorized_plan(self.pack, input_sha="0"*64, plan_sha=self.plan["plan_sha256"],
                            confirmation=CONFIRM)
        with self.assertRaisesRegex(ShellRejected, "capture_mismatch"):
            package_from_report(b"{}", report_sha="a"*64, manifest_sha="a"*64,
                                name="synthetic", review_day="2027-01-01", hold_start="2027-01-09")

    def test_exact_add_and_no_repeat(self):
        api = FakeApi(self.plan)
        r = self.run_one(api)
        self.assertTrue(r["inactive"])
        self.assertEqual(api.calls, ["clients", "campaigns", "campaigns", "dictionaries",
                                     "add", "campaigns", "adgroups"])
        before = list(api.calls)
        with self.assertRaisesRegex(ShellRejected, "reservation_exists"):
            self.run_one(api)
        self.assertEqual(api.calls, before)

    def test_block_before_add(self):
        for mode, reason in (("role", "role_unverified"), ("grant", "edit_unverified"),
                             ("quota", "quota_unverified"), ("minimum", "minimum_unverified"),
                             ("duplicate", "duplicate_name"), ("pagination", "catalog_incomplete"),
                             ("old_changed", "existing_scope")):
            with self.subTest(mode=mode):
                api = FakeApi(self.plan, mode)
                with self.assertRaisesRegex(ShellRejected, reason):
                    self.run_one(api)
                self.assertNotIn("add", api.calls)
                self.assertFalse(list(self.path.iterdir()))

    def test_timeout_keeps_reservation(self):
        api = FakeApi(self.plan, "timeout")
        with self.assertRaises(TimeoutError):
            self.run_one(api)
        self.assertEqual(api.calls.count("add"), 1)
        with self.assertRaisesRegex(ShellRejected, "reservation_exists"):
            self.run_one(api)
        self.assertEqual(api.calls.count("add"), 1)

    def test_warning_keeps_created_id(self):
        api = FakeApi(self.plan, "warning")
        with self.assertRaisesRegex(ShellRejected, "add_warning_or_error"):
            self.run_one(api)
        stored = list(self.path.glob("*/created.json"))
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].read_bytes(), b'{"id":999}')
        self.assertFalse(list(self.path.glob("*/verified.json")))

    def test_missing_groups_not_zero(self):
        api = FakeApi(self.plan, "groups_unknown")
        with self.assertRaisesRegex(ShellRejected, "result_shape"):
            self.run_one(api)
        self.assertFalse(list(self.path.glob("*/verified.json")))

    def test_changed_state_not_verified(self):
        api = FakeApi(self.plan, "state_changed")
        with self.assertRaisesRegex(ShellRejected, "readback_inactive"):
            self.run_one(api)
        self.assertFalse(list(self.path.glob("*/verified.json")))

    def test_expired_review(self):
        api = FakeApi(self.plan)
        with self.assertRaisesRegex(ShellRejected, "review_expired"):
            self.run_one(api, now=lambda: NOW+timedelta(days=1))
        self.assertEqual(api.calls, [])

    def test_minimum_no_guess(self):
        with self.assertRaisesRegex(ShellRejected, "minimum_unverified"):
            minimum({"Currencies": [{"Currency": "RUB", "Properties": [
                {"Name": "MinimumWeeklySpendLimit", "Value": 300000000}]}]})

    def test_exact_native_transport_and_persist(self):
        import httpx

        seen = []

        def handler(request):
            seen.append((str(request.url), request.method))
            self.assertEqual(str(request.url), "https://api.direct.yandex.com/json/v501/campaigns")
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.content), self.plan["operation"]["body"])
            return httpx.Response(200, stream=httpx.ByteStream(b'{"result":{"AddResults":[{"Id":999}]}}'))

        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            api = NativeApi(http, "synthetic-token", self.path, self.plan)
            self.assertEqual(api.add(self.plan["operation"]), {"AddResults": [{"Id": 999}]})
            with self.assertRaisesRegex(ShellRejected, "operation_invalid"):
                api.add(self.plan["operation"])
        self.assertEqual(len(seen), 1)
        self.assertEqual(len(list(self.path.glob("*.bin"))), 1)
        self.assertNotIn(b"synthetic-token", list(self.path.glob("*.json"))[0].read_bytes())


class LegacyCatalogNames(unittest.TestCase):
    def setUp(self):
        self.pack, self.plan = fixture()

    def legacy_api(self, value):
        api = FakeApi(self.plan)
        original = api.get

        def get(service, params):
            result = original(service, params)
            if service == "campaigns" and params["SelectionCriteria"] == {}:
                result["Campaigns"].append({"Id": 120, "Name": value, "State": "ARCHIVED"})
            return result
        api.get = get
        return api

    def test_existing_legacy_whitespace_and_format_only(self):
        for value in (" Legacy ", "Legacy\u00a0Name", "Legacy\u200bName",
                      "Legacy\nName", "Legacy\u0085Name", "Legacy\u202eName"):
            with self.subTest(value=ascii(value)):
                api = self.legacy_api(value)
                ids, _ = preflight(api, self.plan, "synthetic", lambda: NOW)
                self.assertIn(120, ids)
                self.assertNotIn("add", api.calls)

    def test_legacy_collision_all_normal_forms(self):
        for value in (" Synthetic New Search ", "Synthetic\u00a0New Search",
                      "Syn\u200bthetic\u200bNew Sear\u200bch", "Synthetic\nNew Search",
                      "Ｓynthetic New Search", "Synthetic\u202e New Search"):
            with self.subTest(value=ascii(value)):
                api = self.legacy_api(value)
                with self.assertRaisesRegex(ShellRejected, "duplicate_name"):
                    preflight(api, self.plan, "synthetic", lambda: NOW)
                self.assertNotIn("add", api.calls)
        self.assertTrue(legacy_name_collision("Cafe\u0301", "Café"))
        self.assertFalse(legacy_name_collision("SyntheticNew Search", "Synthetic New Search"))

    def test_unhandled_legacy_categories_block(self):
        values = (("Legacy\x00Name", "legacy_control"), ("Legacy\x1cName", "legacy_control"),
                  ("Legacy\ud800Name", "legacy_surrogate"), ("Legacy\u0378Name", "legacy_unassigned"),
                  ("Legacy\ue000Name", "legacy_private"), (" \u200b ", "legacy_name_empty"),
                  ("", "legacy_name_shape"), (42, "legacy_name_shape"), ("x"*256, "legacy_name_shape"))
        for value, reason in values:
            with self.subTest(reason=reason):
                api = self.legacy_api(value)
                with self.assertRaisesRegex(ShellRejected, reason):
                    preflight(api, self.plan, "synthetic", lambda: NOW)
                self.assertNotIn("add", api.calls)

    def test_outgoing_and_known_three_remain_strict(self):
        for value in (" Synthetic ", "Synthetic\u00a0New Search", "Synthetic\u200bNew Search",
                      "Synthetic\nNew Search"):
            with self.subTest(value=ascii(value)):
                pack = copy.deepcopy(self.pack)
                pack["name"] = value
                with self.assertRaisesRegex(ShellRejected, "invalid_name"):
                    review(pack)
                pack = copy.deepcopy(self.pack)
                pack["existing_campaigns"][0]["Name"] = value
                with self.assertRaisesRegex(ShellRejected, "invalid_name"):
                    review(pack)
