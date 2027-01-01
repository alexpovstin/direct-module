import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from direct_module.campaign_snapshot_diff import main, reconcile


def encode(x):
    return json.dumps(x).encode()

def fixture():
    c=[{"Id":i,"Name":str(i),"Type":"UNIFIED_CAMPAIGN","Status":"DRAFT","State":"OFF"} for i in [1,2,3]]
    g=[{"Id":i,"CampaignId":1+(i-10)%3} for i in range(10,15)]
    a=[{"Id":i+10,"AdGroupId":i,"CampaignId":1+(i-10)%3,
        "ResponsiveAd":{"Titles":[{"Title":"synthetic"}],"Texts":[],"SitelinkSetId":None}}
       for i in range(10,15)]
    raw={"campaigns":c,"adgroups":g,"ads":a,"sitelinks":[],"callouts":None}
    report={"schema_version":1,"source":"synthetic","campaigns":c,
            "services":{"adgroups":{"unsupported":[]},"ads":{"unsupported":["ResponsiveAd.VideoExtensions"]},
                        "sitelinks":{"status":"not_applicable"},"callouts":{"status":"not_returned"}}}
    manifest={"campaigns":[{"Id":r["Id"]} for r in c],
              "adgroups":[{"Id":r["Id"],"CampaignId":r["CampaignId"]} for r in g],
              "ads":[{"Id":r["Id"],"CampaignId":r["CampaignId"],"AdGroupId":r["AdGroupId"],
                     "fields":{"ResponsiveAd.Titles":[{"Title":"synthetic"}],
                               "ResponsiveAd.Texts":["other"],"ResponsiveAd.Href":"unknown"}}
                     for r in a],
              "proposals":[{"key":"sample","group_id":10,"title":"future"},
                           {"key":"new","planned_group":"future group"}]}
    return raw,report,manifest

def run(raw, report, manifest, **kwargs):
    b=encode(raw)
    report["raw_sha256"]=hashlib.sha256(b).hexdigest()
    return reconcile(b,encode(report),encode(manifest),**kwargs)


class SnapshotDiffTests(unittest.TestCase):
    def test_per_id_states(self):
        r,p,m=fixture()
        out=run(r,p,m,synthetic=True)
        f=out["ads"][0]["fields"]
        self.assertEqual(f["ResponsiveAd.Titles"]["comparison"],"equal")
        self.assertEqual(f["ResponsiveAd.Texts"],{"state":"present","value":[],"comparison":"different"})
        self.assertEqual(f["ResponsiveAd.Href"],{"state":"missing","comparison":"unknown"})
        self.assertEqual(f["ResponsiveAd.VideoExtensions"]["state"],"unsupported")
        self.assertEqual(f["ResponsiveAd.SitelinkSetId"]["state"],"null")
        self.assertEqual(out["optional"]["callouts"],{"coverage":"not_returned","state":"null"})
        self.assertEqual(out["optional"]["sitelinks"]["records"],[])
        self.assertEqual(out["proposals"][0]["status"],"proposal_only")

    def test_same_count_different_id(self):
        r,p,m=fixture()
        r["ads"][0]["Id"]=999
        with self.assertRaisesRegex(ValueError,"exact entity ID"):
            run(r,p,m,synthetic=True)

    def test_parent_mismatch(self):
        r,p,m=fixture()
        r["ads"][0]["AdGroupId"]=11
        with self.assertRaisesRegex(ValueError,"ad parent mismatch"):
            run(r,p,m,synthetic=True)

    def test_wrong_hash(self):
        r,p,m=fixture()
        p["raw_sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"SHA mismatch"):
            reconcile(encode(r),encode(p),encode(m),synthetic=True)

    def test_synthetic_explicit(self):
        r,p,m=fixture()
        with self.assertRaisesRegex(ValueError,"source not allowed"):
            run(r,p,m)

    def test_cli_and_partial_source(self):
        r,p,m=fixture()
        p["source"]="actual_api_readonly_partial"
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            raw=encode(r)
            p["raw_sha256"]=hashlib.sha256(raw).hexdigest()
            for k,v in (("raw",raw),("report",encode(p)),("manifest",encode(m))):
                (root/k).write_bytes(v)
            args=[v for k in ("raw","report","manifest","output") for v in ("--"+k,str(root/k))]
            self.assertEqual(main(args),0)
            out=json.loads((root/"output").read_text())
            self.assertEqual(out["source"],"actual_api_readonly_partial")
            self.assertEqual(out["kind"],"private_offline_audit_not_writer_evidence")
            self.assertEqual(main(args),2) # exclusive output

    def test_duplicate_and_proposal_with_id(self):
        r,p,m=fixture()
        r["ads"][1]["Id"]=r["ads"][0]["Id"]
        with self.assertRaisesRegex(ValueError,"duplicate ID"):
            run(r,p,m,synthetic=True)
        r,p,m=fixture()
        m["proposals"][0]["ad_id"]=20
        with self.assertRaisesRegex(ValueError,"proposal must not"):
            run(r,p,m,synthetic=True)

if __name__=="__main__":
    unittest.main()
