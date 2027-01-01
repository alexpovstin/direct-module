"""Offline audit of a SHA-bound PR19 capture; no API, DB, or writer imports.

Manifest IDs and values are supplied locally, never inferred from names/counts.
Result is PRIVATE and is not writer evidence. A plan row has no observed ad ID.

CLI: python -m direct_module.campaign_snapshot_diff --raw LOCAL_CAPTURE
     --report LOCAL_REPORT --manifest LOCAL_MANIFEST --output NEW_LOCAL_FILE
Manifest: campaigns [{Id}], adgroups [{Id, CampaignId, fields?}],
ads [{Id, AdGroupId, CampaignId, fields?}], proposals [{key, group_id or
planned_group, ...}]. The optional fields object maps the documented paths
below to independently reviewed expected values; absent expectations stay
unreviewed. Never infer actual IDs from campaign names, proposal keys, counts
or local image byte SHA256. Use --synthetic only for synthetic source reports.
No output may be forwarded to chat, GitHub or the writer.
"""
import argparse
import hashlib
import json
from pathlib import Path

GROUP_FIELDS = ("Name", "CampaignId", "RegionIds", "RestrictedRegionIds",
                "NegativeKeywords", "TrackingParams", "UnifiedAdGroup.OfferRetargeting")
AD_FIELDS = ("CampaignId", "AdGroupId", "Status", "State", "ResponsiveAd.Titles",
             "ResponsiveAd.Texts", "ResponsiveAd.Href", "ResponsiveAd.DisplayUrlPath",
             "ResponsiveAd.AdImages", "ResponsiveAd.SitelinkSetId",
             "ResponsiveAd.AdExtensions", "ResponsiveAd.VideoExtensions",
             "ResponsiveAd.BusinessId", "ResponsiveAd.PriceExtension")
EXTRAS = (("sitelinks", "Id"), ("callouts", "Id"), ("adimages", "AdImageHash"),
          ("creatives", "Id"), ("retargetinglists", "Id"))
MAX_BYTES = 10_000_000


def fail(condition, reason):
    if not condition:
        raise ValueError(reason)


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        fail(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def decode(raw):
    fail(len(raw) <= MAX_BYTES, "input exceeds limit")
    def invalid(_):
        raise ValueError("invalid JSON constant")
    obj = json.loads(raw, object_pairs_hook=no_duplicates, parse_constant=invalid)
    fail(isinstance(obj, dict), "object required")
    return obj


def positive(value):
    return type(value) is int and 0 < value < 2**63


def index(rows, name):
    fail(isinstance(rows, list) and all(isinstance(r, dict) for r in rows),
         "invalid " + name)
    result = {}
    for row in rows:
        key = row.get("Id")
        fail(positive(key) and key not in result, "invalid or duplicate ID in " + name)
        result[key] = row
    return result


def observe(row, path, unsupported):
    if path in unsupported:
        return {"state": "unsupported"}
    value = row
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return {"state": "missing"}
        value = value[part]
        if value is None:
            return {"state": "null", "value": None}
    return {"state": "present", "value": value}


def row_diff(actual, expected, paths, unsupported):
    fields = expected.get("fields", {})
    fail(isinstance(fields, dict) and set(fields).issubset(paths), "invalid expected fields")
    result = {}
    for path in paths:
        obs = observe(actual, path, unsupported)
        if path not in fields:
            compare = "unreviewed"
        elif obs["state"] not in ("present", "null"):
            compare = "unknown"
        else:
            compare = "equal" if obs["value"] == fields[path] else "different"
        result[path] = {**obs, "comparison": compare}
    return result


def reconcile(raw_bytes, report_bytes, manifest_bytes, *, synthetic=False):
    raw, report, manifest = map(decode, (raw_bytes, report_bytes, manifest_bytes))
    fail(report.get("schema_version") == 1, "unsupported report schema")
    fail(report.get("raw_sha256") == hashlib.sha256(raw_bytes).hexdigest(),
         "raw SHA mismatch")
    sources = {"actual_api_readonly", "actual_api_readonly_partial"}
    fail((synthetic and report.get("source") == "synthetic") or
         (not synthetic and report.get("source") in sources), "source not allowed")
    c, g, a = (index(raw.get(key), key) for key in ("campaigns", "adgroups", "ads"))
    ec, eg, ea = (index(manifest.get(key), "manifest " + key)
                  for key in ("campaigns", "adgroups", "ads"))
    # Counts or names are not evidence: the exact ID sets and parent links must match.
    fail((len(c), len(g), len(a)) == (3, 5, 5), "scope changed")
    fail(set(c) == set(ec) and set(g) == set(eg) and set(a) == set(ea),
         "exact entity ID sets differ")
    rc = index(report.get("campaigns"), "report campaigns")
    fail(set(rc) == set(c) and all(all(rc[i].get(k) == c[i].get(k)
         for k in ("Id", "Name", "Type", "Status", "State")) for i in c),
         "report campaign mismatch")
    for row in c.values():
        fail((row.get("Type"), row.get("Status"), row.get("State")) ==
             ("UNIFIED_CAMPAIGN", "DRAFT", "OFF"), "not inactive EPK")
    for key, row in g.items():
        parent = row.get("CampaignId")
        fail(positive(parent) and parent in c and parent == eg[key].get("CampaignId"),
             "group parent mismatch")
    for key, row in a.items():
        parent = row.get("AdGroupId")
        fail(positive(parent) and parent in g and parent == ea[key].get("AdGroupId")
             and positive(row.get("CampaignId")) and row["CampaignId"] == g[parent]["CampaignId"]
             and row["CampaignId"] == ea[key].get("CampaignId"), "ad parent mismatch")

    services = report.get("services")
    fail(all(isinstance(raw.get(k, {}), dict) for k in ("media_coverage", "optional_coverage")),
         "invalid optional coverage")
    fail(isinstance(services, dict), "missing service coverage")
    def unsupported(key):
        service = services.get(key)
        fail(isinstance(service, dict) and isinstance(service.get("unsupported"), list),
             "invalid service coverage")
        fail(all(isinstance(x, str) for x in service["unsupported"]), "invalid unsupported path")
        return set(service["unsupported"])

    plan = manifest.get("proposals")
    fail(isinstance(plan, list) and all(isinstance(x, dict) for x in plan), "invalid proposals")
    keys = set()
    for proposal in plan:
        key = proposal.get("key")
        parent = proposal.get("group_id")
        fail(isinstance(key, str) and key and key not in keys, "duplicate proposal key")
        keys.add(key)
        fail("ad_id" not in proposal and "Id" not in proposal, "proposal must not claim actual ad")
        fail((positive(parent) and parent in g and "planned_group" not in proposal)
             or (parent is None and isinstance(proposal.get("planned_group"), str)
                 and bool(proposal["planned_group"])), "unknown proposal group")
    # Keep optional data globally separate: absent collection is not explicit [].
    optional = {}
    for key, ident in EXTRAS:
        cov = (services.get(key) if key in ("sitelinks", "callouts", "adimages") else
               raw.get("media_coverage", {}).get(key) if key == "creatives" else
               raw.get("optional_coverage", {}).get(key))
        optional[key] = {"coverage": cov.get("status", "unknown") if isinstance(cov, dict) else "unknown",
                         "state": "missing" if key not in raw else
                          "null" if raw[key] is None else "present"}
        if optional[key]["state"] == "present":
            fail(isinstance(raw[key], list) and all(isinstance(r, dict) and ident in r
                 for r in raw[key]), "malformed optional collection")
            optional[key]["records"] = raw[key]
    return {"kind": "private_offline_audit_not_writer_evidence", "source": report["source"],
            "raw_sha256": report["raw_sha256"],
            "adgroups": [{"Id": i, "fields": row_diff(g[i], eg[i], GROUP_FIELDS,
                          unsupported("adgroups"))} for i in sorted(g)],
            "ads": [{"Id": i, "fields": row_diff(a[i], ea[i], AD_FIELDS,
                      unsupported("ads"))} for i in sorted(a)],
            "optional": optional, "proposals": [{"status": "proposal_only", "data": p} for p in plan]}


def read(path):
    with open(path, "rb") as stream:
        return stream.read(MAX_BYTES + 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("raw", "report", "manifest", "output"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = reconcile(read(args.raw), read(args.report), read(args.manifest),
                           synthetic=args.synthetic)
        encoded = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode()
        with args.output.open("xb") as stream:
            stream.write(encoded)
        print("offline_audit_ok", len(result["adgroups"]), len(result["ads"]),
              len(result["proposals"]))
        return 0
    except (OSError, ValueError, TypeError, KeyError):
        print("offline_audit_rejected")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
