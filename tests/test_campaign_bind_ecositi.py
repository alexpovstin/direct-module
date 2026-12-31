import hashlib
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from direct_module.campaign_bind_ecositi import (
    GEO,
    SUBSET_CONFIRM,
    ReadOnlyApi,
    bind_inputs,
    choose_regions,
    dictionary_exact,
    discover_binding,
    public_status,
    vat_details,
)
from direct_module.campaign_draft import DraftRejected, _canonical

ROOT=Path(__file__).resolve().parents[1]
DATE=date(2026,12,31)


def row(rid,name,parent="Республика Башкортостан"):
    return {"GeoRegionId":rid,"GeoRegionName":name,"ParentGeoRegionNames":{"Items":["Россия",parent]}}


def fullrow(rid,name,kind,parent):
    return {"GeoRegionId":rid,"GeoRegionName":name,"GeoRegionType":kind,"ParentId":parent}


def catalog(full=False):
    rows=[fullrow(0,"Все регионы","World",None),fullrow(225,"Россия","Country",None),fullrow(111,"Республика Башкортостан","Region",225),
          fullrow(222,"Вологодская область","Region",225),fullrow(901,"Район условный","District",111),
          fullrow(172,"Уфа","City",111),fullrow(33333,"Нагаево","Village",901),
          fullrow(44444,"Нагаево","Village",222),fullrow(55551,"Зинино","Village",172)]
    if full:
        rows += [fullrow(55553,"Шмидтово","Village",901),fullrow(55554,"Акбердино","Rural settlement",901)]
    else:
        rows += [fullrow(55552,"Зинино","Village",901),fullrow(991,"Шмидтово","District",111)]
    return rows


class Fake:
    def __init__(self):
        self.calls=[]
        self.raw_vat=22
        self.full=False
        self.empty=False
        self.malformed=False
    def reply(self, request):
        body=json.loads(request.content)
        service=request.url.path.rsplit("/",1)[1]
        self.calls.append((service,body))
        assert body["method"] in {"get","getGeoRegions"}
        if service=="clients":
            result={"Clients":[{"ClientId":789,"Login":"fictional","Currency":"RUB","Archived":"NO","Type":"CLIENT",
                    "VatRate":self.raw_vat,"ForbiddenPlatform":"NONE","AvailableCampaignTypes":["UNIFIED_CAMPAIGN"],
                    "Grants":[{"Privilege":"EDIT_CAMPAIGNS","Value":"YES"}],"Representatives":[{"Login":"fictional","Role":"DELEGATE"}]}]}
        elif body["method"]=="get":
            assert body["params"]=={"DictionaryNames":["GeoRegions"]}
            result={"GeoRegions":catalog(self.full)}
        else:
            criteria=body["params"]["SelectionCriteria"]
            if "ExactNames" in criteria:
                assert criteria["ExactNames"]==list(GEO.values())
                result={"GeoRegions":[row(172,"Уфа"),row(33333,"Нагаево"),row(44444,"Нагаево","Вологодская область"),
                            row(55551,"Зинино"),row(55552,"Зинино")]}
                if self.full:
                    result={"GeoRegions":[row(172,"Уфа"),row(33333,"Нагаево"),row(55551,"Зинино"),row(55553,"Шмидтово"),row(55554,"Акбердино")] }
            else:
                raise AssertionError("no fuzzy fallback")
            if self.empty:
                result={}
            if self.malformed:
                result={"GeoRegions":{}}
        return httpx.Response(200,json={"result":result})


def config(fake=None):
    fake=fake or Fake()
    with httpx.Client(transport=httpx.MockTransport(fake.reply)) as client:
        return discover_binding(ReadOnlyApi(client,"fake",None),org_id=123,account_id=456,client_id=789,
                                account_login="fictional",route="own",as_of=DATE)


def test_readonly_exact_and_ambiguous_no_private_ids():
    fake=Fake()
    c=config(fake)
    report=public_status(c)
    assert report["status"]=="geo_unresolved" and report["vat_bps"]==2200 and report["ufa_id"]==172
    assert report["nagaevo_id"]==33333 and report["zinino_id"]==0 and report["shmidtovo_id"]==0
    assert c["geo"]["zinino"]["state"]=="ambiguous"
    assert c["geo"]["shmidtovo"]["candidates"]==[]  # District deliberately excluded
    output=json.dumps(report)
    assert all(x not in output for x in ("organization_id","account_id","client_id","fictional","789","456","123"))
    assert len(fake.calls)==3  # target, exact, public full dictionary
    assert c["geo_source"]=="geo_dictionary"


def test_geo_refuses_wrong_parent_or_missing_parent():
    result=choose_regions([row(1,"Уфа","Московская область"),{"GeoRegionId":2,"GeoRegionName":"Уфа"}])
    assert result["ufa"]["state"]=="missing" and result["ufa"]["selected"] is None


def test_vat_nonpercent_is_blocked():
    assert vat_details(22)["vat_bps"]==2200
    assert vat_details(0)["vat_bps"]==0
    assert vat_details("0.22")["vat_status"]=="unit_ambiguous"
    assert vat_details("-1")["vat_status"]=="invalid"
    fake=Fake()
    fake.raw_vat="0.22"
    assert public_status(config(fake))["status"]=="partial"


def fixtures():
    source=(ROOT/"examples/campaign-draft-synthetic.json").read_bytes()
    matrix=json.loads((ROOT/"examples/campaign-matrix-synthetic.json").read_bytes())
    matrix["project_id"]="ecositi-uran"
    matrix_raw=_canonical(matrix)
    fake=Fake()
    fake.full=True
    c=config(fake)
    common=["Уфа","Нагаево","Зинино","Шмидтово","Акбердино"]
    selection={"binding_sha256":c["binding_sha256"],"package_sha256":hashlib.sha256(source).hexdigest(),
               "matrix_sha256":hashlib.sha256(matrix_raw).hexdigest(),"project_id":"ecositi-uran",
               "group_regions":{"search-intent":common,"network-builders":common.copy()},
               "landing_urls":{"ufa-rent":"https://approved-host.ru/ufa/","nagaevo-rent":"https://approved-host.ru/nagaevo/"},
               "landing_host":"approved-host.ru","start_date":"2027-01-08",
               "negative_phrases":{"search-intent":["утюг"],"network-builders":[]}}
    return source,matrix_raw,c,selection,{"example-image":"reviewed_hash_01"}


def test_bind_changes_only_placeholders_and_review_hash():
    source,matrix,c,selection,images=fixtures()
    package,_,policy,supplement,plan=bind_inputs(source,matrix,c,selection,images,as_of=DATE)
    assert (package.organization_id,package.account_id)==(123,456)
    assert package.campaigns[0].groups[0].region_ids==[172,33333,55551,55553,55554]
    assert package.campaigns[1].groups[0].region_ids==[172,33333,55551,55553,55554]
    original=json.loads(source)
    assert package.campaigns[0].groups[0].ads[0].title==original["campaigns"][0]["groups"][0]["ads"][0]["title"]
    assert package.campaigns[0].groups[0].keywords==original["campaigns"][0]["groups"][0]["keywords"]
    assert policy.vat_bps==2200 and supplement["region_names"]=={"172":"Уфа","33333":"Нагаево","55551":"Зинино","55553":"Шмидтово","55554":"Акбердино"}
    assert plan["remote_calls"]==0 and not plan["live_write_enabled"]


@pytest.mark.parametrize("problem",["geo","hash","route","stale"])
def test_bind_fails_closed(problem):
    source,matrix,c,selection,images=fixtures()
    as_of=DATE
    if problem=="geo":
        selection["group_regions"]["network-builders"]=["Зинино"]
    elif problem=="hash":
        selection["package_sha256"]="0"*64
    elif problem=="route":
        selection["landing_urls"]["ufa-rent"]="https://approved-host.ru/other/"
    else:
        as_of=date(2027,1,1)
    with pytest.raises(DraftRejected):
        bind_inputs(source,matrix,c,selection,images,as_of=as_of)


def test_empty_exact_is_not_absence_and_uses_full_dictionary():
    fake=Fake()
    fake.empty=True
    fake.full=True
    c=config(fake)
    assert public_status(c)["status"]=="bound_readonly"
    assert c["geo"]["ufa"]["selected"]["id"]==172
    assert c["geo"]["nagaevo"]["selected"]["parents"]==["Район условный","Республика Башкортостан","Россия"]
    assert len(fake.calls)==3


def test_malformed_exact_not_treated_as_empty():
    fake=Fake()
    fake.malformed=True
    with pytest.raises(DraftRejected):
        config(fake)
    assert len(fake.calls)==2


@pytest.mark.parametrize("problem",["duplicate","missing_parent","cycle"])
def test_full_dictionary_rejects_malformed_ancestry(problem):
    rows=catalog()
    if problem=="duplicate":
        rows.append(rows[0].copy())
    elif problem=="missing_parent":
        next(r for r in rows if r["GeoRegionId"]==172)["ParentId"]=999999
    else:
        next(r for r in rows if r["GeoRegionId"]==172)["ParentId"]=172
    with pytest.raises(DraftRejected):
        dictionary_exact(rows)


def test_owner_subset_is_explicit_and_never_uses_broad_or_ambiguous_names():
    source,matrix,_,selection,images=fixtures()
    c=config()
    selection["binding_sha256"]=c["binding_sha256"]
    chosen=["Уфа","Нагаево"]
    selection["group_regions"]={k:chosen.copy() for k in selection["group_regions"]}
    with pytest.raises(DraftRejected):
        bind_inputs(source,matrix,c,selection,images,as_of=DATE)
    selection["geo_subset"]={"selected_names":chosen,"excluded_primary_names":["Зинино","Шмидтово","Акбердино"],"confirm_exclusions":SUBSET_CONFIRM}
    package,_,_,supplement,plan=bind_inputs(source,matrix,c,selection,images,as_of=DATE)
    assert package.campaigns[0].groups[0].region_ids==[172,33333] and set(supplement["region_names"])=={"172","33333"}
    assert plan["remote_calls"]==0
    selection["geo_subset"]["excluded_primary_names"]=["Зинино"]
    with pytest.raises(DraftRejected):
        bind_inputs(source,matrix,c,selection,images,as_of=DATE)
    selection["geo_subset"]["excluded_primary_names"]=["Зинино","Шмидтово","Акбердино"]
    selection["geo_subset"]["selected_names"]=["Уфа","Республика Башкортостан"]
    with pytest.raises(DraftRejected):
        bind_inputs(source,matrix,c,selection,images,as_of=DATE)


def test_exact_and_full_disagreement_blocks():
    fake=Fake()
    def conflicting(request):
        ans=fake.reply(request)
        body=json.loads(request.content)
        if body["params"]=={"DictionaryNames":["GeoRegions"]}:
            rows=ans.json()["result"]["GeoRegions"]
            next(r for r in rows if r["GeoRegionId"]==172)["GeoRegionId"]=173
            next(r for r in rows if r["GeoRegionId"]==55551)["ParentId"]=173
            return httpx.Response(200,json={"result":{"GeoRegions":rows}})
        return ans
    with httpx.Client(transport=httpx.MockTransport(conflicting)) as client,pytest.raises(DraftRejected):
        discover_binding(ReadOnlyApi(client,"fake",None),org_id=123,account_id=456,client_id=789,
                         account_login="fictional",route="own",as_of=DATE)


def observed_catalog(ancestor_id=11111,ancestor_name="Республика Башкортостан",country_name="Россия",country_type="Country"):
    # The receipt proves the ancestor has a nonstandard type; do not invent its value.
    return [fullrow(225,country_name,country_type,None),fullrow(ancestor_id,ancestor_name,"ObservedOtherType",225),
            fullrow(120871,"Городской округ Уфа","ObservedOtherType",ancestor_id),fullrow(172,"Уфа","City",120871),
            fullrow(33333,"Нагаево","Village",120871),fullrow(55553,"Шмидтово","District",ancestor_id),
            fullrow(55554,"Акбердино","Rural settlement",ancestor_id)]


def test_proven_ancestor_exception_and_settlement_only():
    result=dictionary_exact(observed_catalog())
    assert result["ufa"]["selected"]["id"]==172 and result["nagaevo"]["selected"]["id"]==33333
    assert result["shmidtovo"]["state"]=="missing" and result["akberdino"]["state"]=="missing"


@pytest.mark.parametrize("override",[{"ancestor_id":11112},{"ancestor_name":"Республика Татарстан"},
                                      {"country_name":"Другая страна"},{"country_type":"Region"}])
def test_proven_ancestor_wrong_id_name_country_rejected(override):
    result=dictionary_exact(observed_catalog(**override))
    assert result["ufa"]["selected"] is None and result["nagaevo"]["selected"] is None
