"""Bound Direct read-only capture; API GET method only; never export credentials."""
import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

from .campaign_draft import API_BASE, DraftRejected, _reject_duplicate_json_keys
from .campaign_write import discover_account, require
from .errors import ModuleError
from .yandex_common import YandexTransport
from .yandex_v5 import headers

BASE = "Id Name Type Status State".split()
CF = BASE + "StartDate EndDate StatusPayment StatusClarification SourceId Statistics Currency DailyBudget NegativeKeywords BlockedIps ExcludedSites TimeTargeting TimeZone".split()
UF = "CounterIds Settings BiddingStrategy PriorityGoals TrackingParams AttributionModel PackageBiddingStrategy CanBeUsedAsPackageBiddingStrategySource NegativeKeywordSharedSetIds WeeklyBudgetRollover".split()
GF = "Id Name CampaignId RegionIds RestrictedRegionIds NegativeKeywords NegativeKeywordSharedSetIds TrackingParams Status ServingStatus Type Subtype".split()
KF = "Id Keyword State Status ServingStatus AdGroupId CampaignId Bid AutotargetingSearchBidIsAuto ContextBid StrategyPriority UserParam1 UserParam2 Productivity StatisticsSearch StatisticsNetwork AutotargetingCategories".split()
AF = "Id CampaignId AdGroupId Status State StatusClarification AdCategories AgeLabel Type Subtype".split()
RF = "Titles Texts Href DisplayDomain DisplayUrlPath AdImages SitelinkSetId DisplayUrlPathModeration SitelinksModeration AdExtensions VideoExtensions PriceExtension BusinessId ErirAdDescription".split()
TF = "Id AdGroupId CampaignId RetargetingListId InterestId ContextBid StrategyPriority State".split()
LF = ["Id", "Sitelinks"]
XF = "Id Type Status StatusClarification Associated".split()
IF = "AdImageHash OriginalUrl PreviewUrl Name Type Subtype Associated".split()
SERVICES = {"clients":"Clients","campaigns":"Campaigns","adgroups":"AdGroups","keywords":"Keywords","ads":"Ads",
            "audiencetargets":"AudienceTargets","retargetinglists":"RetargetingLists","sitelinks":"SitelinksSets",
            "adextensions":"AdExtensions","adimages":"AdImages","creatives":"Creatives"}
LIMIT = 100
MAX_BYTES = 10_000_000
MAX_RAW_TOTAL = 30_000_000
MAX_CALLS = 20
EXPECTED_CORE_COUNTS = (5, 37, 5)


def pos(x):
    return type(x) is int and 0 < x < 2**63


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class UnsupportedService(DraftRejected):
    """Explicit unknown method, never used for auth/timeout/invalid payload."""


class MissingCollection(DraftRejected):
    """Expected documented collection key was absent; not proof of no rows."""


class RawJournalFailure(DraftRejected):
    """Evidence write failed; forbid a normalized report even on optional read."""


class RawJournal:
    """Exclusive local directory, raw response bytes persisted before JSON parsing."""

    def __init__(self,path):
        self.path=Path(path)
        require(not self.path.exists() and not self.path.is_symlink() and self.path.parent.is_dir(),
                "fresh raw journal directory required")
        self.path.mkdir(exist_ok=False)
        self.calls=0
        self.total=0

    @staticmethod
    def write(path,data):
        with path.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())

    def preserve(self,service,params,status,content):
        require(service in SERVICES and type(status) is int and isinstance(content,bytes),"invalid journal input")
        require(self.calls<MAX_CALLS,"raw call cap reached")
        self.calls+=1
        stem=f"{self.calls:03d}-{service}"
        allowed=min(MAX_BYTES,MAX_RAW_TOTAL-self.total)
        saved=content[:max(0,allowed)]
        # Never store authorization headers, login argument, credentials or arbitrary URL.
        # Scope and exact request parameters are sensitive and remain local.
        self.write(self.path/(stem+".response.bin"),saved)
        self.total+=len(saved)
        meta={"schema_version":1,"sequence":self.calls,"service":service,"method":"get",
              "requested_at_capture_utc":datetime.now(UTC).isoformat(),"params":params,
              "http_status":status,"content_bytes":len(content),"saved_bytes":len(saved),
              "response_sha256":hashlib.sha256(content).hexdigest(),
              "saved_sha256":hashlib.sha256(saved).hexdigest(),"truncated":len(saved)!=len(content)}
        self.write(self.path/(stem+".meta.json"),encode(meta))
        require(not meta["truncated"],"raw response size cap reached")


class ReadApi:
    def __init__(self, http, token, login, *, journal=None, campaign_ids=None):
        self.transport, self.token, self.login = YandexTransport(http), token, login
        self.journal=journal
        self.synthetic=journal is None
        self.campaign_ids=campaign_ids
        self.calls=0
        self.blocked=False

    def get(self, service, params):
        require(service in SERVICES and isinstance(params, dict), "unapproved read endpoint")
        require(not self.blocked and self.calls<MAX_CALLS,"read scope or call cap blocked")
        if service != "clients":
            criteria = params.get("SelectionCriteria")
            selection={"campaigns":"Ids","adgroups":"CampaignIds","keywords":"CampaignIds","ads":"CampaignIds",
                       "audiencetargets":"CampaignIds","sitelinks":"Ids","adextensions":"Ids",
                       "adimages":"AdImageHashes","retargetinglists":"Ids","creatives":"Ids"}[service]
            require(isinstance(criteria,dict) and set(criteria)=={selection}
                    and isinstance(criteria[selection],list) and 0<len(criteria[selection])<=100,
                    "unbounded or malformed read rejected")
            if self.campaign_ids is not None and service in {"campaigns","adgroups","keywords","ads","audiencetargets"}:
                require(criteria[selection]==self.campaign_ids,"unapproved campaign selection")
        self.calls+=1
        try:
            response = self.transport.post(API_BASE + service, headers=headers(self.token,self.login),
                                           json={"method":"get","params":params})
        except ModuleError:
            self.blocked=True
            raise
        if self.journal is not None:
            try:
                self.journal.preserve(service,params,response.status_code,response.content)
            except Exception as exc:
                self.blocked=True
                raise RawJournalFailure("raw journal failed; stop") from exc
        if not response.is_success and response.status_code in {401,403,429}:
            self.blocked=True
        require(response.is_success, "HTTP read failed: " + service)
        try:
            body = json.loads(response.content, object_pairs_hook=_reject_duplicate_json_keys)
        except (ValueError,UnicodeError) as exc:
            raise DraftRejected("malformed JSON from "+service) from exc
        error = body.get("error") if isinstance(body,dict) else None
        code = error.get("error_code") if isinstance(error,dict) else None
        if code in {53,54,56,57,58,152,506,510,513,3228,8800}:
            self.blocked=True
        if code == 55:
            raise UnsupportedService("unsupported read method: " + service)
        require(error is None and isinstance(body,dict) and isinstance(body.get("result"),dict),
                "API read failed: " + service + (f" code={code}" if type(code) is int else ""))
        return body["result"]


def result_shape(service,result):
    """Only allowlisted key presence, types and bounded counts, never API values."""
    expected=SERVICES[service]
    if not isinstance(result,dict):
        return {"service":service,"expected":expected,"result_type":type(result).__name__,
                "array_state":"result_not_object","row_count":None,"known_keys":[],"extra_keys":0}
    val=result.get(expected)
    state=("absent" if expected not in result else
           "list" if isinstance(val,list) else "null" if val is None else type(val).__name__)
    allowed=set(SERVICES.values())|{"LimitedBy"}
    return {"service":service,"expected":expected,"result_type":"dict","array_state":state,
            "row_count":len(val) if isinstance(val,list) else None,
            "known_keys":sorted(set(result)&allowed),"extra_keys":len(set(result)-allowed)}


def page_reason(service,result):
    shape=result_shape(service,result)
    count=shape["row_count"] if shape["row_count"] is not None else -1
    return (f"invalid response page service={service} expected={shape['expected']} "
            f"shape={shape['array_state']} rows={count} extra={shape['extra_keys']}")


def paged(api, service, params, key="Id"):
    out, seen, offset = [], set(), 0
    for _ in range(100):
        result = api.get(service, {**params,"Page":{"Limit":LIMIT,"Offset":offset}})
        if isinstance(result,dict) and SERVICES[service] not in result:
            raise MissingCollection(page_reason(service,result))
        rows = result.get(SERVICES[service]) if isinstance(result,dict) else None
        require(isinstance(rows,list) and len(rows) <= LIMIT, page_reason(service,result))
        for r in rows:
            require(isinstance(r,dict), "invalid entity")
            val = r.get(key)
            require((pos(val) if key == "Id" else isinstance(val,str) and bool(val))
                    and val not in seen, "missing or duplicate entity key")
            seen.add(val)
            out.append(r)
        if "LimitedBy" not in result:
            return out
        nxt = result["LimitedBy"]
        require(type(nxt) is int and rows and nxt == offset + len(rows), "invalid pagination offset")
        offset = nxt
    require(False, "pagination cap reached")


def field_value(row, path):
    cur = row
    for key in path.split("."):
        if not isinstance(cur,dict) or key not in cur:
            return "missing"
        cur = cur[key]
        if cur is None:
            return "null"
    return "present"


def coverage(rows, fields, *, status="complete", unsupported=()):
    wanted = sorted(set(fields) | set(unsupported))
    result = {"status":status,"requested":wanted,"present":[],"null":[],"missing":[],"unsupported":[]}
    for path in wanted:
        if path in unsupported:
            result["unsupported"].append(path)
        else:
            flags = {field_value(r,path) for r in rows} or {"missing"}
            for flag in flags:
                result[flag].append(path)
    return result


def linked(rows, children, *, optional=False):
    for row in rows:
        require(pos(row.get("CampaignId")) and row["CampaignId"] in children, "foreign campaign")
        if optional:
            continue
        require(pos(row.get("AdGroupId")) and children[row["CampaignId"]] and
                row["AdGroupId"] in children[row["CampaignId"]], "foreign group")


def refs(ads, field, kind):
    result, known = set(), True
    for row in ads:
        ad = row.get("ResponsiveAd")
        if not isinstance(ad,dict) or field not in ad:
            known = False
            continue
        val = ad[field]
        if val is None:
            continue
        if kind == "single":
            require(pos(val), "malformed linked ID")
            result.add(val)
        else:
            if kind == "image":
                require(isinstance(val,dict) and isinstance(val.get("Items"),list), "malformed linked images")
                val = val["Items"]
            require(isinstance(val,list), "malformed linked rows")
            for item in val:
                require(isinstance(item,dict), "malformed linked item")
                if kind == "callout" and item.get("Type") != "CALLOUT":
                    known = False
                    continue
                value = item.get("ImageHash" if kind == "image" else "AdExtensionId")
                require((isinstance(value,str) and bool(value)) if kind == "image" else pos(value),
                        "malformed linked entity key")
                result.add(value)
    return sorted(result),known


def safe_refs(ads,field,kind):
    """Preserve valid independent references even if another ad lacks or corrupts a field."""
    ids=set()
    known=True
    for ad in ads:
        try:
            values,complete=refs([ad],field,kind)
        except DraftRejected:
            known=False
            continue
        ids.update(values)
        known=known and complete
    return sorted(ids),known


def optional(api, service, selection, ids, fields, known, extra=None, key="Id", paths=()):
    req = list(fields)+list(paths)
    if not ids:
        return ([] if known else None),coverage([],req,status="not_applicable" if known else "not_returned")
    try:
        rows = paged(api,service,{"SelectionCriteria":{selection:ids},"FieldNames":fields,**(extra or {})},key)
    except UnsupportedService:
        return None,coverage([],req,status="unsupported",unsupported=req)
    except MissingCollection:
        return None,coverage([],req,status="not_returned")
    except RawJournalFailure:
        raise
    except (DraftRejected,ModuleError):
        return None,coverage([],req,status="unknown")
    except Exception:
        return None,coverage([],req,status="unknown")
    if set(r[key] for r in rows)!=set(ids):
        return None,coverage([],req,status="unknown")
    return rows,coverage(rows,req,status="complete" if known else "not_returned")


def capture(api, ids, target, expected_login, *, expected_counts=None, partial_optional=True):
    require(len(ids)==3 and len(set(ids))==3 and all(pos(x) for x in ids), "three unique campaign IDs required")
    require(set(target)=={"organization_id","account_id","client_id"} and all(pos(x) for x in target.values()),
            "invalid target")
    client = api.get("clients",{"FieldNames":["ClientId","Login","Archived"]})
    rows = client.get("Clients")
    require(isinstance(rows,list) and len(rows)==1 and rows[0].get("ClientId")==target["client_id"]
            and str(rows[0].get("Login","")).casefold()==expected_login.casefold()
            and rows[0].get("Archived")=="NO", "remote client mismatch")
    select = {"CampaignIds":ids}
    c = paged(api,"campaigns",{"SelectionCriteria":{"Ids":ids},"FieldNames":CF,
        "UnifiedCampaignFieldNames":UF,
        "UnifiedCampaignSearchStrategyPlacementTypesFieldNames":["SearchResults","ProductGallery","DynamicPlaces","Maps","SearchOrganizationList"]})
    require({r["Id"] for r in c}==set(ids),"missing/foreign campaign")
    c.sort(key=lambda r:r["Id"])
    for row in c:
        require(all(isinstance(row.get(k),str) and row[k] for k in BASE if k!="Id")
            and row["Type"]=="UNIFIED_CAMPAIGN" and row["Status"]=="DRAFT" and row["State"]=="OFF",
            "campaign not inactive EPK draft")
    g = paged(api,"adgroups",{"SelectionCriteria":select,"FieldNames":GF,
        "UnifiedAdGroupFieldNames":["OfferRetargeting"]})
    children = {i:set() for i in ids}
    for row in g:
        require(pos(row.get("CampaignId")) and row["CampaignId"] in children,"foreign group")
        children[row["CampaignId"]].add(row["Id"])
    require(all(children.values()),"missing campaign groups")
    k = paged(api,"keywords",{"SelectionCriteria":select,"FieldNames":KF,
        "AutotargetingSettingsCategoriesFieldNames":["Exact","Narrow","Alternative","Accessory","Broader"],
        "AutotargetingSettingsBrandOptionsFieldNames":["WithoutBrands","WithAdvertiserBrand","WithCompetitorsBrand"]})
    a = paged(api,"ads",{"SelectionCriteria":select,"FieldNames":AF,"ResponsiveAdFieldNames":RF})
    linked(k,children)
    linked(a,children)
    require(k and a and {r["AdGroupId"] for r in a}==set().union(*children.values()),
        "required children absent")
    if expected_counts is not None:
        require((len(g),len(k),len(a))==expected_counts,"observed core counts changed")
    native=["NativeMapHOME","NativeMapCoordinates","NativeMapRadius"]
    try:
        t = paged(api,"audiencetargets",{"SelectionCriteria":select,"FieldNames":TF})
        linked(t,children)
        target_coverage=coverage(t,TF,unsupported=native)
    except UnsupportedService:
        if not partial_optional:
            raise
        t=None
        target_coverage=coverage([],TF,status="unsupported",unsupported=TF+native)
    except MissingCollection:
        if not partial_optional:
            raise
        t=None
        target_coverage=coverage([],TF,status="not_returned",unsupported=native)
    except RawJournalFailure:
        raise
    except (DraftRejected,ModuleError):
        if not partial_optional:
            raise
        t=None
        target_coverage=coverage([],TF,status="unknown",unsupported=native)
    link_ids, lk = safe_refs(a,"SitelinkSetId","single")
    x, xk = safe_refs(a,"AdExtensions","callout")
    i, ik = safe_refs(a,"AdImages","image")
    links, lc = optional(api,"sitelinks","Ids",link_ids,LF,lk)
    calls, xc = optional(api,"adextensions","Ids",x,XF,xk,{"CalloutFieldNames":["CalloutText"]},paths=["Callout.CalloutText"])
    imgs, ic = optional(api,"adimages","AdImageHashes",i,IF,ik,key="AdImageHash")
    # VideoExtensions.get entries expose CreativeId (numeric), not necessarily AdVideos Id (string).
    vids, vk = set(), True
    for row in a:
        ad = row.get("ResponsiveAd")
        if not isinstance(ad,dict) or "VideoExtensions" not in ad:
            vk = False
            continue
        v = ad["VideoExtensions"]
        if v is None:
            continue
        if not isinstance(v,dict) or not isinstance(v.get("Items"),list):
            vk=False
            continue
        for item in v["Items"]:
            if not isinstance(item,dict) or not pos(item.get("CreativeId")):
                vk=False
                continue
            vids.add(item["CreativeId"])
    creative_fields = "Id Type Name PreviewUrl Width Height ThumbnailUrl Associated IsAdaptive".split()
    creatives, vc = optional(api,"creatives","Ids",sorted(vids),creative_fields,vk,
        extra={"VideoExtensionCreativeFieldNames":["Duration"]},paths=["VideoExtensionCreative.Duration"])
    retids = sorted({r["RetargetingListId"] for r in (t or []) if pos(r.get("RetargetingListId"))})
    retfields = "Id Type Name Description Rules IsAvailable Scope AvailableForTargetsInAdGroupTypes".split()
    ret, rc = optional(api,"retargetinglists","Ids",retids,retfields,t is not None and all(
        "RetargetingListId" in row and (row["RetargetingListId"] is None or pos(row["RetargetingListId"])) for row in t))
    raw = {"campaigns":c,"adgroups":g,"keywords":k,"ads":a,"targeting":t,
            "sitelinks":links,"callouts":calls,"adimages":imgs,"retargetinglists":ret,"creatives":creatives,"optional_coverage":{"retargetinglists":rc},"media_coverage":{"creatives":vc,
            "advideos":{"status":"not_applicable" if vk and not vids else "unsupported" if vk else "not_returned",
            "reason":"Ads.get exposes CreativeId; no proven string media ID mapping"}}}
    raw_bytes = encode(raw)
    incomplete=any(cov["status"] not in {"complete","not_applicable"} for cov in
                   (target_coverage,lc,xc,ic,vc,rc)) or not vk or bool(vids)
    report = {"schema_version":1,"source":"synthetic" if api.synthetic else
        "actual_api_readonly_partial" if incomplete else "actual_api_readonly",
        "target":target,"campaigns":[{key:r[key] for key in BASE} for r in c],
        "services":{
            "campaigns":coverage(c,CF+["UnifiedCampaign."+f for f in UF]),
            "adgroups":coverage(g,GF+["UnifiedAdGroup.OfferRetargeting"]),
            "keywords":coverage(k,KF+["AutotargetingSettings.Categories","AutotargetingSettings.BrandOptions"]),
            "ads":coverage(a,AF+["ResponsiveAd."+f for f in RF]),
            "targeting":target_coverage,
            "sitelinks":lc,"callouts":xc,"adimages":ic},
        "raw_sha256":hashlib.sha256(raw_bytes).hexdigest()}
    report_bytes = encode(report)
    require(max(len(raw_bytes),len(report_bytes))<=MAX_BYTES,"capture exceeds byte limit")
    return raw_bytes,report_bytes


DIAG_FIELDS={
    "clients":["ClientId","Login","Archived"], "campaigns":BASE,
    "adgroups":["Id","CampaignId"],"keywords":["Id","CampaignId","AdGroupId"],
    "ads":["Id","CampaignId","AdGroupId"],"audiencetargets":["Id","CampaignId","AdGroupId","RetargetingListId"],
    "sitelinks":["Id"],"adextensions":["Id"],"adimages":["AdImageHash"],
    "retargetinglists":["Id"],"creatives":["Id"],
}


class DiagnosticApi:
    # Must never be accepted as evidence by writer, even with live read transport.
    synthetic=True

    def __init__(self,api):
        self.api=api
        self.shapes=[]
        self.partial={}
        self.calls=0

    def get(self,service,params):
        require(self.calls<20,"diagnostic query cap reached")
        self.calls+=1
        minimal={k:v for k,v in params.items() if k in {"SelectionCriteria","Page"}}
        minimal["FieldNames"]=DIAG_FIELDS[service]
        if service=="ads":
            minimal["ResponsiveAdFieldNames"]=["SitelinkSetId","AdExtensions","AdImages","VideoExtensions"]
        result=self.api.get(service,minimal)
        shape=result_shape(service,result)
        shape["offset"]=params.get("Page",{}).get("Offset",0)
        self.shapes.append(shape)
        # Keep only successful object-shaped raw responses locally, not client identity.
        # This is not writer evidence. Unverified or foreign IDs remain diagnostic-only.
        if service!="clients":
            self.partial.setdefault(service,[]).append(result)
        return result


def diagnose(api,ids,target,expected_login):
    probe=DiagnosticApi(api)
    try:
        capture(probe,ids,target,expected_login,partial_optional=False)
        reason="minimum requests completed"
        ok=True
    except DraftRejected as exc:
        reason=str(exc)[:160]
        ok=False
    except ModuleError as exc:
        reason=exc.code
        ok=False
    except Exception:
        reason="unexpected diagnostic failure"
        ok=False
    raw=encode({"source":"diagnostic_only","responses":probe.partial})
    report=encode({"source":"diagnostic_only","status":"complete" if ok else "blocked",
                   "reason":reason,"calls":probe.calls,"shapes":probe.shapes,
                   "raw_sha256":hashlib.sha256(raw).hexdigest()})
    require(max(len(raw),len(report))<=MAX_BYTES,"diagnostic exceeds byte limit")
    return raw,report


def local_capture(ids, *, diagnostic=False, journal=None):
    from sqlalchemy.orm import Session

    from .catalog import require_grant, require_row
    from .config import Settings
    from .db import open_engine
    from .models import Account, Connection
    from .secrets import EncryptedSecrets
    require(sys.platform=="win32","local Windows required")
    settings=Settings.from_env()
    engine=open_engine(settings.database,read_only=True)
    try:
        with Session(engine) as session,httpx.Client(timeout=12,follow_redirects=False) as http:
            match=discover_account(session)
            require(not isinstance(match,dict),"unique local client required")
            org_id,account_id,client_id=match
            require_grant(session,"local","get_spending",account_id)
            account=require_row(session,Account,account_id)
            require(account.organization_id==org_id and account.yandex_client_id==client_id
                    and account.route in {"own","agency"},"local target mismatch")
            connection=require_row(session,Connection,account.connection_id)
            token=EncryptedSecrets(settings.master_key).decrypt(connection.token_ciphertext)
            require(journal is not None,"raw journal required for live read")
            api=ReadApi(http,token,None if account.route=="own" else account.login,journal=journal,campaign_ids=ids)
            target=dict(organization_id=org_id,account_id=account_id,client_id=client_id)
            return diagnose(api,ids,target,account.login) if diagnostic else capture(
                api,ids,target,account.login,expected_counts=EXPECTED_CORE_COUNTS)
    finally:
        engine.dispose()


def main(argv=None):
    p=argparse.ArgumentParser(description="Three explicit Direct campaign drafts; read-only")
    p.add_argument("--campaign-id",type=int,action="append",required=True)
    p.add_argument("--capture-raw",type=Path,required=True)
    p.add_argument("--capture-report",type=Path,required=True)
    p.add_argument("--diagnose",action="store_true",help="minimal GET shape probe; never writer evidence")
    p.add_argument("--raw-journal",type=Path,required=True,help="new local directory for raw API responses")
    args=p.parse_args(argv)
    try:
        raw_path,report_path=args.capture_raw,args.capture_report
        require(raw_path.parent.resolve()==report_path.parent.resolve() and raw_path.parent.is_dir()
                and raw_path.resolve()!=report_path.resolve() and not any(p.exists() or p.is_symlink() for p in (raw_path,report_path)),
                "fresh local staging paths required")
        require(args.raw_journal.parent.resolve()==raw_path.parent.resolve() and
                args.raw_journal.resolve() not in {raw_path.resolve(),report_path.resolve()},"journal must be beside outputs")
        journal=RawJournal(args.raw_journal)
        raw,report=local_capture(args.campaign_id,diagnostic=args.diagnose,journal=journal)
        with raw_path.open("xb") as f:
            f.write(raw)
        with report_path.open("xb") as f:
            f.write(report)
        if args.diagnose:
            d=json.loads(report)
            last=d["shapes"][-1] if d["shapes"] else {}
            print(json.dumps({"status":"diagnostic_only", "result":d["status"],"reason":d["reason"],
                "calls":d["calls"],"last_service":last.get("service","none"),
                "last_expected":last.get("expected","none"),"last_shape":last.get("array_state","none"),
                "last_rows":last.get("row_count") if last.get("row_count") is not None else -1,
                "last_known_keys":"|".join(last.get("known_keys",[])),"last_extra_keys":last.get("extra_keys",0)}))
            return 0 if d["status"]=="complete" else 2
        payload=json.loads(raw)
        result=json.loads(report)
        print(json.dumps({"status":"captured_readonly_partial" if result["source"]=="actual_api_readonly_partial" else "captured_readonly","campaigns":len(payload["campaigns"]),
            "groups":len(payload["adgroups"]),"keywords":len(payload["keywords"]),"ads":len(payload["ads"]),
            "targeting":result["services"]["targeting"]["status"],"images":result["services"]["adimages"]["status"],
            "raw_sha_a":hashlib.sha256(raw).hexdigest()[:32],"raw_sha_b":hashlib.sha256(raw).hexdigest()[32:],
            "report_sha_a":hashlib.sha256(report).hexdigest()[:32],"report_sha_b":hashlib.sha256(report).hexdigest()[32:]}))
        return 0
    except DraftRejected as exc:
        # All DraftRejected strings here are fixed local messages or numeric API codes.
        print(json.dumps({"status":"blocked","reason":str(exc)[:160]}),file=sys.stderr)
        return 2
    except ModuleError as exc:
        print(json.dumps({"status":"blocked","reason":exc.code}),file=sys.stderr)
        return 2
    except Exception:
        print(json.dumps({"status":"blocked","reason":"capture failed; local diagnostic required; no retry"}),file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
