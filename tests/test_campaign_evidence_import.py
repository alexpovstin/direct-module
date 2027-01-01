"""Synthetic structurally identical evidence; no live account values."""
import base64
import json
import unittest

from direct_module.campaign_evidence_import import EvidenceRejected, digest, encode, import_evidence

IDS = [900101, 900102, 900103]
EVENT = "1" * 32


def fixture(*, foreign=False, audience_rows=False, bad_guard=False, lower_coverage=False):
    c = [{"Id": i, "Name": f"Synthetic {n}", "Type": "UNIFIED_CAMPAIGN", "Status": "DRAFT",
          "State": "OFF"} for n, i in enumerate(IDS)]
    g = [{"Id": 9100 + i, "CampaignId": IDS[i % 3]} for i in range(5)]
    k = [{"Id": 9200 + i, "CampaignId": g[i % 5]["CampaignId"], "AdGroupId": g[i % 5]["Id"],
          "Keyword": "synthetic phrase"} for i in range(37)]
    if foreign:
        k[0]["CampaignId"] = 999999
    a = [{"Id": 9300+i, "CampaignId": row["CampaignId"], "AdGroupId": row["Id"],
          "ResponsiveAd": {"AdImages": {"Items": [{"ImageHash": "synthetic-a" if i % 2 else "synthetic-b"}]}}}
         for i, row in enumerate(g)]
    images = [{"AdImageHash": "synthetic-a"}, {"AdImageHash": "synthetic-b"}]
    cv = {"status": "complete", "requested": [], "present": [], "null": [], "missing": [], "unsupported": []}
    target = dict(cv, status="not_returned", unsupported=["NativeMapHOME", "NativeMapCoordinates", "NativeMapRadius"])
    if lower_coverage:
        target["status"] = "complete"
    raw = {"campaigns": c, "adgroups": g, "keywords": k, "ads": a, "targeting": None,
           "sitelinks": [], "callouts": [], "adimages": images, "retargetinglists": None,
           "creatives": [], "optional_coverage": {"retargetinglists": dict(cv, status="not_returned")},
           "media_coverage": {"creatives": dict(cv, status="not_applicable"),
                              "advideos": {"status": "not_applicable"}}}
    report = {"schema_version": 1, "source": "actual_api_readonly_partial",
              "target": {"organization_id": 900001, "account_id": 900002, "client_id": 900003},
              "campaigns": c, "services": {
                  "campaigns": cv, "adgroups": cv, "keywords": cv, "ads": cv,
                  "targeting": target, "sitelinks": dict(cv, status="not_applicable"),
                  "callouts": dict(cv, status="not_applicable"), "adimages": cv},
              "raw_sha256": digest(encode(raw))}
    files = {"capture-raw.json": encode(raw), "capture-report.json": encode(report),
             "partial-index.json": b"{}", "api-raw/001-clients.response.bin": b"{}",
             "api-raw/001-clients.meta.json": b"{}"}
    pages = []
    data = [("campaigns", "Campaigns", c), ("adgroups", "AdGroups", g), ("keywords", "Keywords", k),
            ("ads", "Ads", a), ("audiencetargets", "AudienceTargets", []), ("adimages", "AdImages", images)]
    for i, (service, coll, rows) in enumerate(data, 2):
        result = {} if service == "audiencetargets" and not audience_rows else {coll: rows}
        body = encode({"result": result})
        stem = f"api-raw/{i:03d}-{service}"
        files[stem + ".response.bin"] = body
        files[stem + ".meta.json"] = b"{}"
        selection = "Ids" if service == "campaigns" else "AdImageHashes" if service == "adimages" else "CampaignIds"
        pages.append({"service": service, "state": "not_returned" if service == "audiencetargets" else "observed",
                      "body_b64": base64.b64encode(body).decode(), "body_bytes": len(body), "body_sha256": digest(body),
                      "http_status": 200, "method": "get", "sequence": i, "requested_at_capture_utc": "2027-01-01T00:00:00Z",
                      "params": {"Page": {"Limit": 100, "Offset": 0}, "FieldNames": ["Id"],
                                 "SelectionCriteria": {selection: ["synthetic-a", "synthetic-b"] if service == "adimages" else IDS}}})
    manifest = {"schema_version": 1, "source": "direct_readonly_local_evidence", "result": "partial",
                "raw_responses": 7, "transfer_authorized": False,
                "files": [{"name": n, "bytes": len(b), "sha256": digest(b)} for n, b in sorted(files.items())]}
    msha = digest(encode(manifest))
    x = {"schema": "direct-scoped-evidence-v1", "source_manifest_sha256": msha,
         "capture_event": EVENT, "sendable": False, "normalized_capture": raw, "response_pages": pages,
         "guard": {"client_id": 900004 if bad_guard else 900003, "archived": "NO",
                   "identity_check": "prior_exact_local_guard", "raw_omitted": "login_identity",
                   "body_sha256": digest(b"{}")}}
    y = {"schema": "direct-scoped-review-v1", "source_manifest": manifest, "source_manifest_sha256": msha,
         "capture_event": EVENT, "capture_report": report, "exact_response_pages": 6,
         "guard_raw_omitted": True, "raw_excluded_services": [], "redactions": 0, "mode": "prepared_six_raw",
         "unknown_is_not_empty": True, "transfer_authorized": False, "owner_review_required": True}
    return x, y


def run(x, y, **overrides):
    a, b = encode(x), encode(y)
    args = {"raw_sha": digest(a), "report_sha": digest(b), "raw_size": len(a), "report_size": len(b),
            "campaign_ids": IDS, "capture_event": EVENT, "source_manifest_sha": y["source_manifest_sha256"]}
    args.update(overrides)
    return import_evidence(a, b, **args)


class EvidenceTests(unittest.TestCase):
    def test_exact_restore_and_partial_gate(self):
        x, y = fixture()
        raw, report, index, summary = run(x, y)
        self.assertEqual(raw, encode(x["normalized_capture"]))
        self.assertEqual(report, encode(y["capture_report"]))
        self.assertEqual(summary["targeting"], "not_returned")
        self.assertEqual(summary["retargetinglists"], "not_returned")
        self.assertEqual(summary["home_map"], "unsupported")
        self.assertFalse(summary["writer_eligible"])
        self.assertEqual(summary["phrases"], 37)
        self.assertFalse(index["writer_eligible"])
        self.assertNotIn("Synthetic", json.dumps(summary))
        self.assertNotIn("900101", json.dumps(summary))

    def test_hash_before_parse(self):
        x, y = fixture()
        with self.assertRaisesRegex(EvidenceRejected, "package_hash"):
            run(x, y, raw_sha="0"*64)

    def test_tampered_body_outer_rehash(self):
        x, y = fixture()
        x["response_pages"][0]["body_b64"] = base64.b64encode(b"{}").decode()
        with self.assertRaisesRegex(EvidenceRejected, "page_hash"):
            run(x, y)

    def test_foreign_child_even_rehashed(self):
        with self.assertRaisesRegex(EvidenceRejected, "child_scope"):
            run(*fixture(foreign=True))

    def test_absence_not_empty_array(self):
        with self.assertRaisesRegex(EvidenceRejected, "target_shape_changed"):
            run(*fixture(audience_rows=True))

    def test_guard_scope_and_status(self):
        with self.assertRaisesRegex(EvidenceRejected, "guard_mismatch"):
            run(*fixture(bad_guard=True))
        with self.assertRaisesRegex(EvidenceRejected, "target_coverage"):
            run(*fixture(lower_coverage=True))

    def test_redaction_and_wrong_expected_campaign(self):
        x, y = fixture()
        y["redactions"] = 1
        with self.assertRaisesRegex(EvidenceRejected, "package_partial_or_redacted"):
            run(x, y)
        x, y = fixture()
        with self.assertRaisesRegex(EvidenceRejected, "campaign_scope"):
            run(x, y, campaign_ids=[900101, 900102, 999999])

    def test_normalized_hash_not_rewritten(self):
        x, y = fixture()
        x["normalized_capture"]["targeting"] = []
        with self.assertRaisesRegex(EvidenceRejected, "original_hash_mismatch"):
            run(x, y)


if __name__ == "__main__":
    unittest.main()
