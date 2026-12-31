import hashlib
import json

import httpx
import pytest

from direct_module.campaign_draft import DraftRejected
from direct_module.campaign_readonly_capture import (
    ReadApi,
    capture,
    coverage,
    diagnose,
    paged,
    result_shape,
)

IDS=[900011,900012,900013]
TARGET={"organization_id":900001,"account_id":900002,"client_id":900005}


class Fake:
    synthetic=True

    def __init__(self):
        self.calls=[]
        self.problem=None

    def get(self,service,params):
        self.calls.append((service,params))
        if service=="clients":
            return {"Clients":[{"ClientId": 900006 if self.problem=="client" else 900005,
                               "Login":"mock","Archived":"NO"}]}
        assert params["SelectionCriteria"]
        if service=="campaigns":
            ids=IDS[:-1] if self.problem=="partial" else IDS
            rows=[dict(Id=i,Name=f"mock{i}",Type="UNIFIED_CAMPAIGN",Status="DRAFT",
                       State="ON" if self.problem=="active" else "OFF") for i in ids]
            return {"Campaigns":rows}
        if service=="adgroups":
            rows=[{"Id":i+100,"CampaignId":i} for i in IDS]
            if self.problem=="foreign":
                rows[0]["CampaignId"]=987
            if self.problem=="duplicate":
                rows[1]=rows[0]
            return {"AdGroups":rows}
        if service=="keywords":
            return {"Keywords":[{"Id":i+200,"CampaignId":i,"AdGroupId":i+100} for i in IDS]}
        if service=="ads":
            return {"Ads":[{"Id":i+300,"CampaignId":i,"AdGroupId":i+100,
                "ResponsiveAd":{"SitelinkSetId":999,"AdExtensions":[{"Type":"CALLOUT","AdExtensionId":888}],
                "AdImages":{"Items":[{"ImageHash":"mock-hash"}]},
                "VideoExtensions":{"Items":[{"CreativeId":777}]}}} for i in IDS]}
        if service=="audiencetargets":
            return {"AudienceTargets":[]}
        if service=="sitelinks":
            assert params["SelectionCriteria"]=={"Ids":[999]}
            return {"SitelinksSets":[{"Id":999,"Sitelinks":[]}]}
        if service=="adextensions":
            assert params["SelectionCriteria"]=={"Ids":[888]}
            return {"AdExtensions":[{"Id":888,"Callout":{"CalloutText":"mock"}}]}
        if service=="adimages":
            assert params["SelectionCriteria"]=={"AdImageHashes":["mock-hash"]}
            return {"AdImages":[{"AdImageHash":"mock-hash"}]}
        if service=="creatives":
            assert params["SelectionCriteria"]=={"Ids":[777]}
            return {"Creatives":[{"Id":777}]}
        raise AssertionError(service)


def test_capture_contract():
    raw,report=capture(Fake(),IDS,TARGET,"mock")
    r=json.loads(report)
    d=json.loads(raw)
    assert r["source"]=="synthetic" and r["target"]==TARGET
    assert r["raw_sha256"]==hashlib.sha256(raw).hexdigest()
    assert len(d["campaigns"])==3 and len(d["ads"])==3 and len(d["creatives"])==1
    assert d["media_coverage"]["advideos"]["status"]=="unsupported"
    for entry in r["services"].values():
        assert set(entry["requested"])==set(sum([entry[k] for k in ("present","null","missing","unsupported")],[]))
    for k in ("campaigns","adgroups","keywords","ads"):
        assert r["services"][k]["status"]=="complete"
        assert "Id" in r["services"][k]["present"]


@pytest.mark.parametrize("problem",["client","foreign","partial","duplicate","active"])
def test_fail_closed(problem):
    fake=Fake()
    fake.problem=problem
    with pytest.raises(DraftRejected):
        capture(fake,IDS,TARGET,"mock")


def test_pagination():
    class Pages:
        def get(self,service,params):
            offset=params["Page"]["Offset"]
            if offset==0:
                return {"Keywords":[{"Id":1}],"LimitedBy":1}
            return {"Keywords":[{"Id":2}]}
    assert [r["Id"] for r in paged(Pages(),"keywords",{"SelectionCriteria":{"CampaignIds":IDS}})]==[1,2]
    class Bad:
        def get(self,service,params):
            return {"Keywords":[{"Id":1}],"LimitedBy":99}
    with pytest.raises(DraftRejected):
        paged(Bad(),"keywords",{"SelectionCriteria":{"CampaignIds":IDS}})


def test_mixed_coverage():
    c=coverage([{"A":None},{"A":"value"},{}],["A"],unsupported=["B"])
    assert "A" in c["present"] and "A" in c["null"] and "A" in c["missing"]
    assert c["unsupported"]==["B"]


def test_transport_exact_get_only():
    seen=[]
    def responder(request):
        body=json.loads(request.content)
        seen.append(body)
        assert body["method"]=="get"
        return httpx.Response(200,json={"result":{"Campaigns":[]}})
    with httpx.Client(transport=httpx.MockTransport(responder)) as client:
        api=ReadApi(client,"synthetic-not-real",None)
        api.get("campaigns",{"SelectionCriteria":{"Ids":IDS}})
        with pytest.raises(DraftRejected):
            api.get("campaigns",{"SelectionCriteria":{}})
        with pytest.raises(DraftRejected):
            api.get("unknown",{"SelectionCriteria":{"Ids":IDS}})
    assert len(seen)==1



@pytest.mark.parametrize("result,shape", [({}, "absent"), ({"Keywords":None}, "null"),
    ({"Keywords": {"private-key":"sensitive-value"}}, "dict"), ({"Keywords":"private-value"}, "str")])
def test_bad_page_diagnostic(result,shape):
    class BadShape:
        def get(self,service,params):
            return result
    with pytest.raises(DraftRejected) as exc:
        paged(BadShape(),"keywords",{"SelectionCriteria":{"CampaignIds":IDS}})
    msg=str(exc.value)
    assert "service=keywords" in msg and "expected=Keywords" in msg and ("shape="+shape) in msg
    assert "private" not in msg and "sensitive" not in msg
    s=result_shape("keywords",result)
    assert s["array_state"]==shape


def test_minimal_probe_stops_and_never_issues_writer_evidence():
    class EmptyAudience(Fake):
        def get(self,service,params):
            if service=="audiencetargets":
                self.calls.append((service,params))
                return {"private-api-key":"not-shareable"}
            return super().get(service,params)
    fake=EmptyAudience()
    raw,report=diagnose(fake,IDS,TARGET,"mock")
    d=json.loads(report)
    assert d["source"]=="diagnostic_only" and d["status"]=="blocked" and d["calls"]==6
    assert d["shapes"][-1]["service"]=="audiencetargets"
    assert d["shapes"][-1]["array_state"]=="absent"
    assert "private-api-key" not in report.decode() and "not-shareable" not in report.decode()
    assert "private-api-key" in raw.decode()
    assert fake.calls[1][1]["FieldNames"]==["Id","Name","Type","Status","State"]
    assert fake.calls[2][1]["FieldNames"]==["Id","CampaignId"]
    assert fake.calls[-1][1]["SelectionCriteria"]=={"CampaignIds":IDS}
