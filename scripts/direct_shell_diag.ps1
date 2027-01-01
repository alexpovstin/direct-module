# Offline classification of the single prior generated diagnostic; no API or write.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$base='F:\projects\_test-runs'
$since=[DateTime]::Parse('2027-01-01T10:01:17Z').ToUniversalTime().AddSeconds(-5)
$until=[DateTime]::Parse('2027-01-01T10:01:46Z').ToUniversalTime().AddSeconds(5)
$manifestSha='__ORIGINAL_MANIFEST_SHA__'
$oldInput='__APPROVED_INPUT_SHA__'
$nameB64='__APPROVED_NAME_B64__'
$deadline='__NOT_AFTER_UTC__'
function Emit([string]$result,[string]$reason,[int]$line=0){
  Write-Output ('REPORT '+([ordered]@{operation='one_shell_diag';result=$result;reason=$reason;line=$line;remote_calls=0;attempted=$false}|ConvertTo-Json -Compress))
  exit 0
}
try{
  $step='expired'
  if([DateTime]::UtcNow -gt [DateTime]::Parse($deadline).ToUniversalTime()){Emit 'blocked' $step}
  $step='identity_unverified'
  $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
  if($null -eq $sid){Emit 'blocked' $step}
  function DirectObject([string]$p,[bool]$dir){
    $item=Get-Item -LiteralPath $p -Force
    if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (($item -is [IO.DirectoryInfo]) -ne $dir)){throw 'unverified'}
    return $item
  }
  function Private([string]$p,[bool]$dir,[bool]$strict=$true){
    $null=DirectObject $p $dir
    $a=Get-Acl -LiteralPath $p
    $owner=$a.GetOwner([Security.Principal.SecurityIdentifier]).Value
    if($strict){
      if($owner -ne $sid.Value -or -not $a.AreAccessRulesProtected){throw 'unverified'}
    }else{
      if($owner -notin @($sid.Value,'S-1-5-32-544')){throw 'unverified'}
    }
    $ar=@($a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    if($ar.Count -ne 1 -or $ar[0].IdentityReference.Value -ne $sid.Value -or $ar[0].AccessControlType -ne 'Allow' -or $ar[0].FileSystemRights -ne 'FullControl'){throw 'unverified'}
  }
  $step='local_scope'
  foreach($p in @('F:\','F:\projects',$base)){$null=DirectObject $p $true}
  $candidates=@(Get-ChildItem -LiteralPath $base -Directory -Filter 'ecositi-one-shell-review-*' -Force | Where-Object {$_.Name -cmatch '^ecositi-one-shell-review-[a-f0-9]{32}$' -and $_.CreationTimeUtc -ge $since -and $_.CreationTimeUtc -le $until})
  if($candidates.Count -ne 1){Emit 'blocked' 'stage_ambiguous'}
  $stage=$candidates[0].FullName
  Private $stage $true
  $step='diagnostic_unverified'
  $diag=Join-Path $stage 'local-diagnostic.txt'
  Private $diag $false $false
  $d=DirectObject $diag $false
  if($d.CreationTimeUtc -lt $since -or $d.CreationTimeUtc -gt $until -or $d.LastWriteTimeUtc -lt $since -or $d.LastWriteTimeUtc -gt $until -or $d.Length -gt 16384){Emit 'blocked' $step}
  # No raw stderr returned. Decode bounded bytes locally only.
  $bytes=[IO.File]::ReadAllBytes($diag)
  if($bytes.Length -ne $d.Length -or $bytes.Length -gt 16384){Emit 'blocked' $step}
  if($bytes.Length -eq 0){Emit 'classified' 'stderr_empty'}
  if($bytes.Length -ge 2 -and $bytes[0] -eq 255 -and $bytes[1] -eq 254){$s=[Text.Encoding]::Unicode.GetString($bytes)}
  elseif($bytes.Length -ge 2 -and $bytes[0] -eq 254 -and $bytes[1] -eq 255){$s=[Text.Encoding]::BigEndianUnicode.GetString($bytes)}
  else{$s=[Text.Encoding]::UTF8.GetString($bytes)}
  $line=0
  $found=[regex]::Matches($s,'File "<string>", line ([0-9]{1,3})')
  if($found.Count -gt 0){$line=[int]$found[$found.Count-1].Groups[1].Value}
  if($s -match '(?m)^\s*SyntaxError:'){Emit 'classified' 'syntax_error' $line}
  if($s -match '(?m)^\s*(ModuleNotFoundError|ImportError):'){Emit 'classified' 'import_error' $line}
  if($s -match '(?m)^\s*(FileNotFoundError|PermissionError|OSError):'){Emit 'classified' 'local_io_error' $line}
  if($s -match '(?m)^\s*(TypeError|ValueError|KeyError|UnicodeDecodeError|JSONDecodeError):'){Emit 'classified' 'decode_or_shape' $line}
  if($s -match '(?m)^\s*(?:direct_module\.campaign_shell_review\.)?ShellRejected:'){Emit 'classified' 'review_rejected' $line}
  if($s -notmatch '(?m)^\s*AssertionError\s*$'){Emit 'classified' 'stderr_unclassified' $line}
  if($line -ne 12){
    $reason=switch($line){8{'report_mismatch'}10{'source_mismatch'}15{'canonical_mismatch'}16{'non_sendable_mismatch'}17{'budget_mismatch'}18{'operation_mismatch'}default{'assertion_other'}}
    Emit 'classified' $reason $line
  }
  # Gate: exact existing stderr proves line 12 input digest mismatch. Only now derive.
  $step='derive_blocked'
  foreach($h in @($manifestSha,$oldInput)){if($h -cnotmatch '^[a-f0-9]{64}$'){Emit 'blocked' $step 12}}
  $runtime=Join-Path $stage 'runtime'
  Private $runtime $true
  $moduleDir=Join-Path $runtime 'direct_module';$null=DirectObject $moduleDir $true
  $src=Join-Path $moduleDir 'campaign_shell_review.py'
  Private $src $false $false
  if((Get-Item -LiteralPath $src).Length -gt 100000 -or (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash.ToLowerInvariant() -cne '585bb1d59838e9451ef5a6b59bb49a9dd729844acb431e28caffadbccb9d27c4'){Emit 'blocked' 'review_source_mismatch' 12}
  $hits=@()
  $dirs=@(Get-ChildItem -LiteralPath $base -Directory -Filter 'ecositi-direct-fresh-*' -Force)
  if($dirs.Count -gt 20){Emit 'blocked' 'capture_ambiguous' 12}
  foreach($f in $dirs){
    if($f.Name -cnotmatch '^ecositi-direct-fresh-[a-f0-9]{32}$' -or ($f.Attributes -band [IO.FileAttributes]::ReparsePoint)){continue}
    $e=Join-Path $f.FullName 'evidence';$m=Join-Path $e 'manifest.json'
    if(-not(Test-Path -LiteralPath $m -PathType Leaf)){continue}
    try{Private $f.FullName $true;Private $e $true;Private $m $false}catch{continue}
    if((Get-Item -LiteralPath $m).Length -ne 2343){continue}
    if((Get-FileHash -LiteralPath $m -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $manifestSha){$hits+=,$e}
  }
  if($hits.Count -ne 1){Emit 'blocked' 'capture_ambiguous' 12}
  $m=Join-Path $hits[0] 'manifest.json'
  Private $m $false
  $mb=[IO.File]::ReadAllBytes($m)
  $digest=[Security.Cryptography.SHA256]::Create()
  try{$actualSha=([BitConverter]::ToString($digest.ComputeHash($mb))).Replace('-','').ToLowerInvariant()}finally{$digest.Dispose()}
  if($mb.Length -ne 2343 -or $actualSha -cne $manifestSha){Emit 'blocked' 'capture_mismatch' 12}
  $mm=[Text.Encoding]::UTF8.GetString($mb)|ConvertFrom-Json
  if($mm.schema_version -ne 1 -or $mm.source -cne 'direct_readonly_local_evidence' -or $mm.result -cne 'partial' -or $mm.raw_responses -ne 7 -or $mm.transfer_authorized -isnot [bool] -or $mm.transfer_authorized -ne $false -or @($mm.files).Count -ne 17){Emit 'blocked' 'capture_mismatch' 12}
  $rr=@($mm.files|Where-Object {$_.name -ceq 'capture-report.json'})
  if($rr.Count -ne 1 -or $rr[0].sha256 -cnotmatch '^[a-f0-9]{64}$' -or $rr[0].bytes -lt 1 -or $rr[0].bytes -gt 100000){Emit 'blocked' 'capture_mismatch' 12}
  $capture=Join-Path $hits[0] 'capture-report.json';Private $capture $false
  if((Get-Item -LiteralPath $capture).Length -ne $rr[0].bytes -or (Get-FileHash -LiteralPath $capture -Algorithm SHA256).Hash.ToLowerInvariant() -cne $rr[0].sha256){Emit 'blocked' 'capture_mismatch' 12}
  $roots=@(Get-ChildItem -LiteralPath 'F:\projects' -Directory -Force | Where-Object {$_.Name.ToLowerInvariant().Replace('-','_').Replace(' ','_') -ceq 'direct_modul'})
  if($roots.Count -ne 1){Emit 'blocked' 'root_ambiguous' 12}
  $root=$roots[0].FullName;$python=Join-Path $root '.venv\Scripts\python.exe'
  foreach($p in @($root,(Join-Path $root '.venv'),(Join-Path $root '.venv\Scripts'))){$null=DirectObject $p $true}
  $null=DirectObject $python $false
  $source=@'
import sys,json,hashlib,base64
from pathlib import Path
src,report_file,report_sha,manifest_sha,name_b64,old_input=sys.argv[1:]
name=base64.b64decode(name_b64,validate=True).decode('utf-8')
def sha(raw): return hashlib.sha256(raw).hexdigest()
raw=Path(src).read_bytes()
assert len(raw)<100000 and sha(raw)=='585bb1d59838e9451ef5a6b59bb49a9dd729844acb431e28caffadbccb9d27c4'
ns={'__name__':'offline_review'}
exec(compile(raw,'review.py','exec'),ns)
review,encode,decode=ns['review'],ns['encode'],ns['decode']
raw=Path(report_file).read_bytes()
assert len(raw)<=100000 and sha(raw)==report_sha
r=decode(raw)
assert r['schema_version']==1 and r['source']=='actual_api_readonly_partial'
p={'schema_version':1,'target':r['target'],'review_revision':'c53a3de656cd91879649462020d54f6ef98ec098','source_manifest_sha256':manifest_sha,'capture_report_sha256':sha(encode(r)),'capture_source':r['source'],'existing_campaigns':r['campaigns'],'name':name,'review_day':'2027-01-01','hold_start':'2027-01-09','gross_kopecks':120000,'vat_bps':2200,'accept_dynamic_places':True,'acknowledge_unknown_targeting':True}
actual_input=sha(encode(p))
assert actual_input!=old_input
plan=review(p)
digest=plan.pop('plan_sha256')
assert plan['source_package_sha256']==actual_input and digest==sha(encode(plan))
obj=plan['operation']['body']['params']['Campaigns']
assert len(obj)==1 and set(obj[0])=={'Name','StartDate','UnifiedCampaign'} and obj[0]['Name']==name and obj[0]['StartDate']=='2027-01-09'
expected={'SearchResults':'YES','DynamicPlaces':'YES','ProductGallery':'NO','Maps':'NO','SearchOrganizationList':'NO'}
assert obj[0]['UnifiedCampaign']['BiddingStrategy']=={'Search':{'BiddingStrategyType':'WB_MAXIMUM_CLICKS','WbMaximumClicks':{'WeeklySpendLimit':983600000},'PlacementTypes':expected},'Network':{'BiddingStrategyType':'SERVING_OFF'}}
assert plan['sendable'] is False and plan['live_write_enabled'] is False and plan['remote_calls']==0
print('REPORT '+json.dumps({'operation':'one_shell_diag','result':'derived','reason':'input_mismatch','line':12,'input_a':actual_input[:32],'input_b':actual_input[32:],'plan_a':digest[:32],'plan_b':digest[32:],'settings_ok':True,'old_match':False,'remote_calls':0,'attempted':False},separators=(',',':')))
'@
  # Program text via stdin, not quoted native -c; no secret, DB or transport.
  $ErrorActionPreference='Continue'
  $output=@($source| & $python -I -B - $src $capture ([string]$rr[0].sha256) $manifestSha $nameB64 $oldInput 2>$null)
  $exitCode=$LASTEXITCODE;$ErrorActionPreference='Stop'
  if($exitCode -ne 0 -or $output.Count -ne 1 -or [string]$output[0] -notmatch '^REPORT (.{1,4096})$'){Emit 'blocked' $step 12}
  $obj=$Matches[1]|ConvertFrom-Json
  $allowed=@('operation','result','reason','line','input_a','input_b','plan_a','plan_b','settings_ok','old_match','remote_calls','attempted')
  $keys=@($obj.PSObject.Properties.Name)
  if($keys.Count -ne $allowed.Count -or @($keys|Where-Object {$_ -cnotin $allowed}).Count -ne 0 -or $obj.operation -cne 'one_shell_diag' -or $obj.result -cne 'derived' -or $obj.reason -cne 'input_mismatch' -or $obj.line -ne 12 -or $obj.settings_ok -isnot [bool] -or $obj.settings_ok -ne $true -or $obj.old_match -isnot [bool] -or $obj.old_match -ne $false -or $obj.remote_calls -ne 0 -or $obj.attempted -isnot [bool] -or $obj.attempted -ne $false){Emit 'blocked' 'report_invalid' 12}
  foreach($field in @('input_a','input_b','plan_a','plan_b')){if($obj.$field -cnotmatch '^[a-f0-9]{32}$'){Emit 'blocked' 'report_invalid' 12}}
  Write-Output ('REPORT '+($obj|ConvertTo-Json -Compress))
  exit 0
}catch{Emit 'blocked' $step}
