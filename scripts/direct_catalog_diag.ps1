# Reconcile existing catalog page from the exact blocked one-shell event. No API/no replay.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$base='F:\projects\_test-runs'
$deadline='__NOT_AFTER_UTC__'
$nameB64='__APPROVED_NAME_B64__'
$remoteFirst=[DateTime]::Parse('2027-01-01T10:13:34Z').ToUniversalTime().AddSeconds(-5)
$remoteLast=[DateTime]::Parse('2027-01-01T10:14:17Z').ToUniversalTime().AddSeconds(5)
function Block([string]$why){
  Write-Output ('REPORT '+([ordered]@{operation='shell_catalog_diag';result='blocked';reason=$why;remote_calls=0;attempted=$false}|ConvertTo-Json -Compress))
  exit 0
}
try{
  $step='expired'
  if([DateTime]::UtcNow -gt [DateTime]::Parse($deadline).ToUniversalTime()){Block $step}
  $step='identity_unverified'
  $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
  if($null -eq $sid){Block $step}
  function DirectObject([string]$p,[bool]$dir){
    $item=Get-Item -LiteralPath $p -Force
    if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (($item -is [IO.DirectoryInfo]) -ne $dir)){throw 'unverified'}
    return $item
  }
  function Private([string]$p,[bool]$dir){
    $null=DirectObject $p $dir
    $a=Get-Acl -LiteralPath $p
    if($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value -or -not $a.AreAccessRulesProtected){throw 'unverified'}
    $ar=@($a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    if($ar.Count -ne 1 -or $ar[0].IdentityReference.Value -ne $sid.Value -or $ar[0].AccessControlType -ne 'Allow' -or $ar[0].FileSystemRights -ne 'FullControl' -or $ar[0].IsInherited){throw 'unverified'}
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
  $prior=Join-Path $jobs 'run-697d1c351ecaef387933b5ddda65ca0e'
  $null=DirectObject $prior $true
  $src=Join-Path $prior 'direct_one_shell_stdin.ps1'
  $cap=Join-Path $prior 'capture.json'
  $si=DirectObject $src $false;$ci=DirectObject $cap $false
  if($si.Length -gt 65536 -or $ci.Length -gt 16384 -or (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash.ToLowerInvariant() -cne '6b27cf705b6a7918f475a24c002394617849b6e60d651df68b4d253fa17d0ebb'){Block 'prior_source'}
  $first=$si.CreationTimeUtc.AddSeconds(-2);$last=$ci.LastWriteTimeUtc.AddSeconds(2)
  if($first -lt $remoteFirst -or $last -gt $remoteLast -or $last -lt $first){Block 'event_time_mismatch'}
  $step='stage_scope'
  $dirs=@(Get-ChildItem -LiteralPath $base -Directory -Filter 'ecositi-one-shell-*' -Force | Where-Object {$_.Name -cmatch '^ecositi-one-shell-[a-f0-9]{32}$' -and $_.CreationTimeUtc -ge $first -and $_.CreationTimeUtc -le $last})
  if($dirs.Count -ne 1){Block 'stage_ambiguous'}
  $stage=$dirs[0].FullName
  $e=Join-Path $stage 'evidence';$raw=Join-Path $e 'raw'
  foreach($p in @($stage,$e,$raw)){Private $p $true}
  $step='raw_scope'
  foreach($leaf in @('03-campaigns-get.bin','03-campaigns-get.json')){
    $p=Join-Path $raw $leaf;Private $p $false
    $item=DirectObject $p $false
    $limit=if($leaf.EndsWith('.bin')){1000000}else{100000}
    if($item.Length -lt 1 -or $item.Length -gt $limit -or $item.CreationTimeUtc -lt $first -or $item.LastWriteTimeUtc -gt $last){Block $step}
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
  $step='diag_failed'
  $source=@'
import sys,json,hashlib,base64,re
from pathlib import Path
BASE=Path(r'F:\projects\_test-runs')
EVENT='697d1c351ecaef387933b5ddda65ca0e'
SOURCE='697d1c351ecaef387933b5ddda65ca0e2485421f'
SOURCE_SHA='6b27cf705b6a7918f475a24c002394617849b6e60d651df68b4d253fa17d0ebb'
EXPECTED={'operation':'direct_one_shell','result':'blocked','reason':'invalid_name','stage':'preflight','calls':3,'preflight':False,'reserved':False,'attempted':False,'id_saved':False,'inactive':False}
jobs,stage,name_b64=Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]
def need(ok,reason):
    if not ok: raise ValueError(reason)
def sha(b):return hashlib.sha256(b).hexdigest()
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
def comparison(v):
    return ' '.join(v.casefold().split())
def classify(rows,name):
    needed={'Id','Name','State'}
    states={'ARCHIVED','CONVERTED','ENDED','OFF','ON','SUSPENDED'}
    seen=set();c={'bad':0,'trim':0,'nonprint':0,'empty':0,'long':0,'nontext':0}
    found=False;unclear=False
    for row in rows:
        need(isinstance(row,dict) and set(row)==needed and type(row['Id']) is int
             and 0<row['Id']<2**63 and row['Id'] not in seen and row['State'] in states,
             'catalog_shape')
        seen.add(row['Id']);v=row['Name']
        if not isinstance(v,str):
            c['bad']+=1;c['nontext']+=1;unclear=True;continue
        if comparison(v)==comparison(name):found=True
        if v==v.strip() and 0<len(v)<=255 and v.isprintable():continue
        c['bad']+=1
        flags=not v.strip(),len(v)>255,not v.isprintable()
        if flags[0]:c['empty']+=1
        if flags[1]:c['long']+=1
        if flags[2]:c['nonprint']+=1
        if not any(flags) and v!=v.strip():c['trim']+=1
        else:unclear=True
    return c,'found' if found else 'unknown' if unclear else 'none_in_page'
def run():
    need(jobs.name=='script-jobs' and jobs.is_relative_to(BASE),'event_scope')
    run_dir=jobs/('run-'+EVENT)
    need(sha(read(run_dir/'direct_one_shell_stdin.ps1',65536))==SOURCE_SHA,'prior_source')
    c=load(read(run_dir/'capture.json',16384))
    need(isinstance(c,dict) and c['event_id']==c['job_id']==EVENT and c['sha']==SOURCE and c['timeout'] is False,'prior_capture')
    o=c['outcome']
    need(isinstance(o,dict) and o['version']==1 and o['event_id']==o['job_id']==EVENT
         and o['status']=='completed' and type(o['exit_code']) is int and o['exit_code']==0
         and o['report']==EXPECTED and type(o['report']['calls']) is int
         and all(type(o['report'][k]) is bool for k in ('preflight','reserved','attempted','id_saved','inactive')),'prior_outcome')
    need(stage.parent==BASE and re.fullmatch(r'ecositi-one-shell-[0-9a-f]{32}',stage.name),'stage_scope')
    raw_dir=stage/'evidence'/'raw'
    meta=load(read(raw_dir/'03-campaigns-get.json',100000))
    raw=read(raw_dir/'03-campaigns-get.bin',1000000)
    need(isinstance(meta,dict) and set(meta)=={'http','complete','sha256','body'}
         and type(meta['http']) is int and meta['http']==200 and meta['complete'] is True
         and meta['sha256']==sha(raw) and meta['body']=={'method':'get','params':{
         'SelectionCriteria':{},'FieldNames':['Id','Name','State'],'Page':{'Limit':100,'Offset':0}}},
         'raw_scope')
    payload=load(raw)
    need(isinstance(payload,dict) and set(payload)=={'result'} and isinstance(payload['result'],dict)
         and set(payload['result'])<={'Campaigns','LimitedBy'},'catalog_shape')
    result=payload['result'];rows=result.get('Campaigns')
    need(isinstance(rows,list) and 0<len(rows)<=100,'catalog_shape')
    if 'LimitedBy' in result:
        need(type(result['LimitedBy']) is int and result['LimitedBy']==len(rows),'catalog_shape')
    name=base64.b64decode(name_b64,validate=True).decode('utf-8')
    need(name==name.strip() and 0<len(name)<=255 and name.isprintable(),'proposal_shape')
    counts,collision=classify(rows,name)
    need(counts['bad']>0,'catalog_no_invalid')
    print('REPORT '+json.dumps({'operation':'shell_catalog_diag','result':'classified','rows':len(rows),
         **counts,'collision':collision,'remote_calls':0,'attempted':False},separators=(',',':')))
try:run()
except ValueError as e:
    safe={'duplicate_json','invalid_json','unsafe_file','file_size','file_changed','event_scope','prior_source','prior_capture','prior_outcome','stage_scope','raw_scope','catalog_shape','proposal_shape','catalog_no_invalid'}
    print('REPORT '+json.dumps({'operation':'shell_catalog_diag','result':'blocked','reason':str(e) if str(e) in safe else 'diag_failed','remote_calls':0,'attempted':False},separators=(',',':')))
except Exception:
    print('REPORT {"operation":"shell_catalog_diag","result":"blocked","reason":"diag_failed","remote_calls":0,"attempted":false}')
'@
  $ErrorActionPreference='Continue'
  $output=@($source| & $python -I -B - $jobs $stage $nameB64 2>$null)
  $exitCode=$LASTEXITCODE;$ErrorActionPreference='Stop'
  if($exitCode -ne 0 -or $output.Count -ne 1 -or [string]$output[0] -notmatch '^REPORT (.{1,4096})$'){Block $step}
  $obj=$Matches[1]|ConvertFrom-Json
  if($obj.operation -cne 'shell_catalog_diag' -or $obj.remote_calls -ne 0 -or $obj.attempted -isnot [bool] -or $obj.attempted -ne $false){Block 'report_invalid'}
  if($obj.result -ceq 'blocked'){
    if($obj.reason -cnotmatch '^[a-z0-9_]{1,32}$'){Block 'report_invalid'}
    Block ([string]$obj.reason)
  }
  $allowed=@('operation','result','rows','bad','trim','nonprint','empty','long','nontext','collision','remote_calls','attempted')
  $keys=@($obj.PSObject.Properties.Name)
  if($keys.Count -ne $allowed.Count -or @($keys|Where-Object {$_ -cnotin $allowed}).Count -ne 0 -or $obj.result -cne 'classified' -or $obj.collision -cnotin @('found','none_in_page','unknown')){Block 'report_invalid'}
  foreach($field in @('rows','bad','trim','nonprint','empty','long','nontext')){
    if(($obj.$field -isnot [int] -and $obj.$field -isnot [long]) -or $obj.$field -lt 0 -or $obj.$field -gt 100){Block 'report_invalid'}
  }
  if($obj.bad -lt 1 -or $obj.bad -gt $obj.rows){Block 'report_invalid'}
  Write-Output ('REPORT '+($obj|ConvertTo-Json -Compress))
  exit 0
}catch{Block $step}
