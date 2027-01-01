# Extract one already verified campaign ID only; no API/no replay.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$base='F:\projects\_test-runs'
$deadline='__NOT_AFTER_UTC__'
$nameB64='__APPROVED_NAME_B64__'
$planSha='__APPROVED_PLAN_SHA__'
$inputSha='__APPROVED_INPUT_SHA__'
$remoteFirst=[DateTime]::Parse('2027-01-01T10:22:42Z').ToUniversalTime().AddSeconds(-5)
$remoteLast=[DateTime]::Parse('2027-01-01T10:24:08Z').ToUniversalTime().AddSeconds(5)
function Block([string]$why){
  Write-Output ('REPORT '+([ordered]@{operation='one_shell_id';result='blocked';reason=$why;remote_calls=0}|ConvertTo-Json -Compress))
  exit 0
}
try{
  $step='expired'
  if([DateTime]::UtcNow -gt [DateTime]::Parse($deadline).ToUniversalTime()){Block $step}
  $step='proposal_shape'
  foreach($h in @($planSha,$inputSha)){if($h -cnotmatch '^[a-f0-9]{64}$'){Block $step}}
  $step='identity_unverified'
  $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
  if($null -eq $sid){Block $step}
  function DirectObject([string]$p,[bool]$dir){
    $item=Get-Item -LiteralPath $p -Force
    if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (($item -is [IO.DirectoryInfo]) -ne $dir)){throw 'unverified'}
    return $item
  }
  function Private([string]$p,[bool]$dir){
    $item=DirectObject $p $dir
    $a=Get-Acl -LiteralPath $p
    if($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value -or -not $a.AreAccessRulesProtected){throw 'unverified'}
    $ar=@($a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    if($ar.Count -ne 1 -or $ar[0].IdentityReference.Value -ne $sid.Value -or $ar[0].AccessControlType -ne 'Allow' -or $ar[0].FileSystemRights -ne 'FullControl' -or $ar[0].IsInherited){throw 'unverified'}
    return $item
  }
  $step='event_scope'
  foreach($p in @('F:\','F:\projects',$base)){$null=DirectObject $p $true}
  $jobs=Split-Path -Parent $PSScriptRoot
  if((Split-Path -Leaf $jobs) -cne 'script-jobs' -or -not $jobs.StartsWith($base+'\',[StringComparison]::OrdinalIgnoreCase)){Block $step}
  $ancestor=Get-Item -LiteralPath $jobs -Force
  while($null -ne $ancestor){
    if($ancestor -isnot [IO.DirectoryInfo] -or ($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint)){Block $step}
    $ancestor=$ancestor.Parent
  }
  $prior=Join-Path $jobs 'run-c5c396f6d2f8e6249082e85d1771ecdd'
  $null=DirectObject $prior $true
  $src=Join-Path $prior 'direct_one_shell_legacy.ps1';$cap=Join-Path $prior 'capture.json'
  $si=DirectObject $src $false;$ci=DirectObject $cap $false
  if($si.Length -gt 65536 -or $ci.Length -gt 16384 -or (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash.ToLowerInvariant() -cne '78fc1e178212648231e5fc2d2389b973795b33b35a56795f468157c4b4a0b13d'){Block 'prior_source'}
  $first=$si.CreationTimeUtc.AddSeconds(-2);$last=$ci.LastWriteTimeUtc.AddSeconds(2)
  if($first -lt $remoteFirst -or $last -gt $remoteLast -or $last -lt $first){Block 'event_time_mismatch'}
  $step='stage_scope'
  $dirs=@(Get-ChildItem -LiteralPath $base -Directory -Filter 'ecositi-one-shell-*' -Force | Where-Object {$_.Name -cmatch '^ecositi-one-shell-[a-f0-9]{32}$' -and $_.CreationTimeUtc -ge $first -and $_.CreationTimeUtc -le $last})
  if($dirs.Count -ne 1){Block 'stage_ambiguous'}
  $stage=$dirs[0].FullName;$e=Join-Path $stage 'evidence';$raw=Join-Path $e 'raw'
  foreach($p in @($stage,$e,$raw)){$null=Private $p $true}
  $step='raw_scope'
  foreach($stem in @('01-clients-get','05-campaigns-add','06-campaigns-get','07-adgroups-get')){
    foreach($suffix in @('.bin','.json')){
      $p=Join-Path $raw ($stem+$suffix);$item=Private $p $false
      $limit=if($suffix -ceq '.bin'){1000000}else{100000}
      if($item.Length -lt 1 -or $item.Length -gt $limit -or $item.CreationTimeUtc -lt $first -or $item.LastWriteTimeUtc -gt $last){Block $step}
    }
  }
  $step='runtime_unavailable'
  $python=$env:AGENT_PYTHON
  if(-not $python -or -not [IO.Path]::IsPathRooted($python) -or $python -notmatch '^[A-Za-z]:\\'){Block $step}
  $p=DirectObject $python $false
  if($p.Name -ine 'python.exe'){Block $step}
  $ancestor=$p.Directory
  while($null -ne $ancestor){
    if($ancestor -isnot [IO.DirectoryInfo] -or ($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint)){Block $step}
    $ancestor=$ancestor.Parent
  }
  $source=@'
import sys,json,hashlib,base64,re
from pathlib import Path
BASE=Path(r'F:\projects\_test-runs')
EVENT='c5c396f6d2f8e6249082e85d1771ecdd'
SOURCE='c5c396f6d2f8e6249082e85d1771ecdded497a30'
SOURCE_SHA='78fc1e178212648231e5fc2d2389b973795b33b35a56795f468157c4b4a0b13d'
EXPECTED={'operation':'direct_one_shell','result':'verified','reason':'ok','stage':'done','calls':7,'preflight':True,'reserved':True,'attempted':True,'id_saved':True,'inactive':True}
mode,jobs,stage,name_b64,expected_plan,expected_input=sys.argv[1:]
jobs,stage=Path(jobs),Path(stage)
def need(ok,reason):
    if not ok: raise ValueError(reason)
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def pairs(values):
    out={}
    for k,v in values:
        need(k not in out,'duplicate_json')
        out[k]=v
    return out
def load(raw):
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid_json')))
def read(path,maximum):
    for p in (path,*path.parents):
        st=p.lstat()
        need(not (getattr(st,'st_file_attributes',0)&0x400) and not p.is_symlink(),'unsafe_file')
    st=path.stat()
    need(path.is_file() and st.st_nlink==1 and 0<st.st_size<=maximum,'file_size')
    with path.open('rb') as f:raw=f.read(maximum+1)
    need(len(raw)==st.st_size and len(raw)<=maximum,'file_changed')
    return raw
def pos(v):return type(v) is int and 0<v<2**63
def read_response(stem,expected_body):
    raw_dir=stage/'evidence'/'raw'
    meta=load(read(raw_dir/(stem+'.json'),100000))
    raw=read(raw_dir/(stem+'.bin'),1000000)
    need(isinstance(meta,dict) and set(meta)=={'http','complete','sha256','body'}
         and type(meta['http']) is int and meta['http']==200 and meta['complete'] is True
         and meta['sha256']==sha(raw) and meta['body']==expected_body,'raw_scope')
    body=load(raw)
    need(isinstance(body,dict) and set(body)=={'result'} and isinstance(body['result'],dict),'response_shape')
    return body['result']
def only(result,k):
    need(isinstance(result,dict) and set(result)=={k} and isinstance(result[k],list),'response_shape')
    return result[k]
def run():
    need(mode in {'locate','verify'} and jobs.name=='script-jobs' and jobs.is_relative_to(BASE),'event_scope')
    root=jobs/('run-'+EVENT)
    need(sha(read(root/'direct_one_shell_legacy.ps1',65536))==SOURCE_SHA,'prior_source')
    c=load(read(root/'capture.json',16384))
    need(isinstance(c,dict) and c['event_id']==c['job_id']==EVENT and c['sha']==SOURCE and c['timeout'] is False,'prior_capture')
    o=c['outcome']
    need(isinstance(o,dict) and o['version']==1 and o['event_id']==o['job_id']==EVENT
         and o['status']=='completed' and type(o['exit_code']) is int and o['exit_code']==0
         and o['report']==EXPECTED and type(o['report']['calls']) is int
         and all(type(o['report'][k]) is bool for k in ('preflight','reserved','attempted','id_saved','inactive')),'prior_outcome')
    need(stage.parent==BASE and re.fullmatch(r'ecositi-one-shell-[0-9a-f]{32}',stage.name),'stage_scope')
    name=base64.b64decode(name_b64,validate=True).decode('utf-8')
    need(name==name.strip() and 0<len(name)<=255 and name.isprintable()
         and re.fullmatch(r'[a-f0-9]{64}',expected_plan) and re.fullmatch(r'[a-f0-9]{64}',expected_input),'proposal_shape')
    fields='ClientId Login Archived Currency Grants VatRate ForbiddenPlatform AvailableCampaignTypes Type Restrictions Representatives'.split()
    clients=only(read_response('01-clients-get',{'method':'get','params':{'FieldNames':fields}}),'Clients')
    need(len(clients)==1 and isinstance(clients[0],dict) and pos(clients[0].get('ClientId')),'client_scope')
    client_id=clients[0]['ClientId']
    leaf='ecositi-shell-reserve-'+sha(enc([client_id,' '.join(name.casefold().split())]))
    if mode=='locate':
        print(leaf)
        return
    reservation=BASE/leaf
    intent=load(read(reservation/'intent.json',100000))
    created=load(read(reservation/'created.json',4096))
    verified=load(read(reservation/'verified.json',4096))
    need(isinstance(intent,dict) and set(intent)=={'plan','reserved_utc'}
         and isinstance(intent['reserved_utc'],str) and isinstance(intent['plan'],dict),'intent_shape')
    plan=dict(intent['plan'])
    h=plan.pop('plan_sha256',None)
    need(h==expected_plan and h==sha(enc(plan)) and plan.get('source_package_sha256')==expected_input
         and plan.get('target',{}).get('client_id')==client_id and plan.get('capture_source')=='actual_api_readonly_partial'
         and plan.get('review_revision')=='c53a3de656cd91879649462020d54f6ef98ec098'
         and plan.get('gross_kopecks')==120000 and plan.get('vat_bps')==2200
         and plan.get('net_microunits')==983600000 and plan.get('live_write_enabled') is False
         and plan.get('sendable') is False,'intent_mismatch')
    need(isinstance(created,dict) and set(created)=={'id'} and pos(created['id'])
         and isinstance(verified,dict) and set(verified)=={'id','verified_utc'}
         and verified['id']==created['id'] and isinstance(verified['verified_utc'],str),'reservation_mismatch')
    new_id=created['id']
    expected_places={'SearchResults':'YES','DynamicPlaces':'YES','ProductGallery':'NO','Maps':'NO','SearchOrganizationList':'NO'}
    strategy={'Search':{'BiddingStrategyType':'WB_MAXIMUM_CLICKS','WbMaximumClicks':{'WeeklySpendLimit':983600000},'PlacementTypes':expected_places},
              'Network':{'BiddingStrategyType':'SERVING_OFF'}}
    obj={'Name':name,'StartDate':'2027-01-09','UnifiedCampaign':{'BiddingStrategy':strategy}}
    operation={'service':'campaigns','body':{'method':'add','params':{'Campaigns':[obj]}}}
    need(plan.get('operation')==operation and plan.get('expected_readback')=={'Type':'UNIFIED_CAMPAIGN','Status':'DRAFT','State':'OFF'},'plan_operation')
    old=plan.get('existing_campaigns')
    need(isinstance(old,list) and len(old)==3 and all(isinstance(r,dict) and set(r)=={'Id','Name','Type','Status','State'}
         and pos(r['Id']) and (r['Type'],r['Status'],r['State'])==('UNIFIED_CAMPAIGN','DRAFT','OFF') for r in old),'old_scope')
    ids={r['Id'] for r in old}
    need(len(ids)==3 and new_id not in ids,'old_scope')
    adds=only(read_response('05-campaigns-add',operation['body']),'AddResults')
    need(len(adds)==1 and isinstance(adds[0],dict) and adds[0].get('Id')==new_id
         and set(adds[0])<={'Id','Errors','Warnings'}
         and all(k not in adds[0] or adds[0][k]==[] for k in ('Errors','Warnings')),'add_mismatch')
    old_fields=['Id','Name','State','Status','Type']
    readparams={'SelectionCriteria':{'Ids':sorted(ids|{new_id})},'FieldNames':old_fields+['StartDate','Currency','Statistics'],
                'UnifiedCampaignFieldNames':['BiddingStrategy'],
                'UnifiedCampaignSearchStrategyPlacementTypesFieldNames':['SearchResults','ProductGallery','DynamicPlaces','Maps','SearchOrganizationList']}
    rows=only(read_response('06-campaigns-get',{'method':'get','params':readparams}),'Campaigns')
    need(len(rows)==4 and all(isinstance(r,dict) and pos(r.get('Id')) for r in rows)
         and {r['Id'] for r in rows}==ids|{new_id},'readback_scope')
    r=next(r for r in rows if r['Id']==new_id)
    need(r.get('Name')==name and r.get('StartDate')=='2027-01-09' and r.get('Currency')=='RUB'
         and (r.get('Type'),r.get('Status'),r.get('State'))==('UNIFIED_CAMPAIGN','DRAFT','OFF'),'readback_state')
    s=r.get('UnifiedCampaign',{}).get('BiddingStrategy',{})
    a,b=s.get('Search',{}),s.get('Network',{})
    need(a.get('BiddingStrategyType')=='WB_MAXIMUM_CLICKS' and a.get('WbMaximumClicks',{}).get('WeeklySpendLimit')==983600000
         and a.get('PlacementTypes')==expected_places and b.get('BiddingStrategyType')=='SERVING_OFF','readback_strategy')
    stat=r.get('Statistics',{})
    need(type(stat.get('Clicks')) is int and type(stat.get('Impressions')) is int
         and stat['Clicks']==stat['Impressions']==0,'readback_stats')
    observed=[{k:x.get(k) for k in old_fields} for x in rows if x['Id']!=new_id]
    need(sorted(observed,key=lambda x:x['Id'])==sorted(old,key=lambda x:x['Id']),'old_changed')
    groups=only(read_response('07-adgroups-get',{'method':'get','params':{
          'SelectionCriteria':{'CampaignIds':[new_id]},'FieldNames':['Id','CampaignId'],'Page':{'Limit':1,'Offset':0}}}),'AdGroups')
    need(groups==[],'groups_not_empty')
    print('REPORT '+json.dumps({'operation':'one_shell_id','result':'verified','new_id':str(new_id),
                                'verified':True,'status':'draft','state':'off','groups':0,'remote_calls':0},separators=(',',':')))
try:run()
except Exception:
    if mode=='locate':sys.exit(2)
    print('REPORT {"operation":"one_shell_id","result":"blocked","reason":"evidence_unverified","remote_calls":0}')
'@
  $step='reservation_scope'
  # The first computation returns only the deterministic leaf internally; no enumeration.
  $ErrorActionPreference='Continue'
  $locate=@($source| & $python -I -B - 'locate' $jobs $stage $nameB64 $planSha $inputSha 2>$null)
  $rc=$LASTEXITCODE;$ErrorActionPreference='Stop'
  if($rc -ne 0 -or $locate.Count -ne 1 -or [string]$locate[0] -cnotmatch '^ecositi-shell-reserve-[a-f0-9]{64}$'){Block $step}
  $reservation=Join-Path $base ([string]$locate[0])
  $d=Private $reservation $true
  if($d.CreationTimeUtc -lt $first -or $d.CreationTimeUtc -gt $last){Block $step}
  foreach($leaf in @('intent.json','created.json','verified.json')){
    $item=Private (Join-Path $reservation $leaf) $false
    $limit=if($leaf -ceq 'intent.json'){100000}else{4096}
    if($item.Length -lt 1 -or $item.Length -gt $limit -or $item.CreationTimeUtc -lt $first -or $item.LastWriteTimeUtc -gt $last){Block $step}
  }
  $step='evidence_unverified'
  $ErrorActionPreference='Continue'
  $output=@($source| & $python -I -B - 'verify' $jobs $stage $nameB64 $planSha $inputSha 2>$null)
  $exitCode=$LASTEXITCODE;$ErrorActionPreference='Stop'
  if($exitCode -ne 0 -or $output.Count -ne 1 -or [string]$output[0] -notmatch '^REPORT (.{1,4096})$'){Block $step}
  $obj=$Matches[1]|ConvertFrom-Json
  if($obj.operation -cne 'one_shell_id' -or $obj.result -cne 'verified' -or $obj.new_id -cnotmatch '^[1-9][0-9]{0,18}$' -or $obj.new_id -isnot [string] -or $obj.verified -isnot [bool] -or $obj.verified -ne $true -or $obj.status -cne 'draft' -or $obj.state -cne 'off' -or ($obj.groups -isnot [int] -and $obj.groups -isnot [long]) -or $obj.groups -ne 0 -or ($obj.remote_calls -isnot [int] -and $obj.remote_calls -isnot [long]) -or $obj.remote_calls -ne 0){Block $step}
  $allowed=@('operation','result','new_id','verified','status','state','groups','remote_calls')
  $keys=@($obj.PSObject.Properties.Name)
  if($keys.Count -ne $allowed.Count -or @($keys|Where-Object {$_ -cnotin $allowed}).Count -ne 0){Block 'report_invalid'}
  Write-Output ('REPORT '+($obj|ConvertTo-Json -Compress))
  exit 0
}catch{Block $step}
