# Signed trusted-v1 job template. Render placeholders only; never use a real token here.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$VerbosePreference='SilentlyContinue'
$DebugPreference='SilentlyContinue'
$RuntimeB64='__RUNTIME_B64__'
$RuntimeSha='__RUNTIME_SHA256__'
$Deadline='__NOT_AFTER_UTC__'
$ManifestSha='__ORIGINAL_MANIFEST_SHA__'
$InputSha='__APPROVED_INPUT_SHA__'
$PlanSha='__APPROVED_PLAN_SHA__'
$NameB64='__APPROVED_NAME_B64__'
function Block([string]$reason){
  Write-Output ('REPORT '+([ordered]@{operation='direct_one_shell';result='blocked';reason=$reason;attempted=$false}|ConvertTo-Json -Compress))
  exit 0
}
try{
  $step='expired'
  if([DateTime]::UtcNow -gt [DateTime]::Parse($Deadline).ToUniversalTime()){Block 'expired'}
  $step='runtime_invalid'
  foreach($h in @($RuntimeSha,$ManifestSha,$InputSha,$PlanSha)){
    if($h -cnotmatch '^[a-f0-9]{64}$'){Block $step}
  }
  if($RuntimeB64.Length -gt 500000 -or $RuntimeB64 -notmatch '^[A-Za-z0-9+/=]+$'){Block $step}
  $name=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($NameB64))
  if($name.Length -lt 1 -or $name.Length -gt 255){Block $step}
  $step='path_missing'
  $projects='F:\projects';$tests=Join-Path $projects '_test-runs'
  $roots=@(Get-ChildItem -LiteralPath $projects -Directory -Force | Where-Object {$_.Name.ToLowerInvariant().Replace('-','_').Replace(' ','_') -ceq 'direct_modul'})
  if($roots.Count -ne 1){Block 'root_ambiguous'}
  $root=$roots[0].FullName
  $db=Join-Path $root 'data\direct-module.sqlite3';$python=Join-Path $root '.venv\Scripts\python.exe'
  foreach($p in @('F:\',$projects,$tests,$root,(Join-Path $root 'data'),$db,(Join-Path $root '.venv'),(Join-Path $root '.venv\Scripts'),$python)){
    if(-not(Test-Path -LiteralPath $p)){Block $step}
    if((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){Block 'unsafe_path'}
  }
  if(-not(Test-Path -LiteralPath $python -PathType Leaf) -or -not(Test-Path -LiteralPath $db -PathType Leaf)){Block $step}
  $step='capture_missing'
  $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
  if($null -eq $sid){Block 'identity_unavailable'}
  function Private([string]$p,[bool]$dir){
    $item=Get-Item -LiteralPath $p -Force
    if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or (($item -is [IO.DirectoryInfo]) -ne $dir)){throw 'private'}
    $a=Get-Acl -LiteralPath $p
    if($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value -or -not $a.AreAccessRulesProtected){throw 'private'}
    $ar=@($a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]))
    if($ar.Count -ne 1 -or $ar[0].AccessControlType -ne 'Allow' -or $ar[0].IdentityReference.Value -ne $sid.Value -or $ar[0].IsInherited -or $ar[0].FileSystemRights -ne 'FullControl'){throw 'private'}
  }
  $hits=@()
  $dirs=@(Get-ChildItem -LiteralPath $tests -Directory -Filter 'ecositi-direct-fresh-*' -Force)
  if($dirs.Count -gt 20){Block 'capture_ambiguous'}
  foreach($d in $dirs){
    if($d.Name -cnotmatch '^ecositi-direct-fresh-[a-f0-9]{32}$' -or ($d.Attributes -band [IO.FileAttributes]::ReparsePoint)){continue}
    $e=Join-Path $d.FullName 'evidence';$m=Join-Path $e 'manifest.json'
    if(-not(Test-Path -LiteralPath $m -PathType Leaf)){continue}
    try{Private $d.FullName $true;Private $e $true;Private $m $false}catch{continue}
    if((Get-Item -LiteralPath $m).Length -ne 2343){continue}
    if((Get-FileHash -LiteralPath $m -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $ManifestSha){$hits+=,$e}
  }
  if($hits.Count -ne 1){Block 'capture_ambiguous'}
  $selectedManifest=Join-Path $hits[0] 'manifest.json'
  Private $selectedManifest $false
  if((Get-Item -LiteralPath $selectedManifest).Length -ne 2343){Block 'capture_mismatch'}
  $manifestBytes=[IO.File]::ReadAllBytes($selectedManifest)
  $digest=[Security.Cryptography.SHA256]::Create()
  try{$actualSha=([BitConverter]::ToString($digest.ComputeHash($manifestBytes))).Replace('-','').ToLowerInvariant()}finally{$digest.Dispose()}
  if($manifestBytes.Length -ne 2343 -or $actualSha -cne $ManifestSha){Block 'capture_mismatch'}
  $mm=[Text.Encoding]::UTF8.GetString($manifestBytes)|ConvertFrom-Json
  if($mm.schema_version -ne 1 -or $mm.source -cne 'direct_readonly_local_evidence' -or $mm.result -cne 'partial' -or $mm.raw_responses -ne 7 -or $mm.transfer_authorized -isnot [bool] -or $mm.transfer_authorized -ne $false -or @($mm.files).Count -ne 17){Block 'capture_mismatch'}
  $rr=@($mm.files|Where-Object {$_.name -ceq 'capture-report.json'})
  if($rr.Count -ne 1 -or $rr[0].sha256 -cnotmatch '^[a-f0-9]{64}$' -or ($rr[0].bytes -isnot [int] -and $rr[0].bytes -isnot [long]) -or $rr[0].bytes -lt 1 -or $rr[0].bytes -gt 100000){Block 'capture_mismatch'}
  $ReportSha=[string]$rr[0].sha256
  $capture=Join-Path $hits[0] 'capture-report.json'
  Private $capture $false
  if((Get-Item -LiteralPath $capture).Length -ne $rr[0].bytes -or (Get-FileHash -LiteralPath $capture -Algorithm SHA256).Hash.ToLowerInvariant() -cne $ReportSha){Block 'capture_mismatch'}
  $step='private_storage_failed'
  $stage=Join-Path $tests ('ecositi-one-shell-'+[guid]::NewGuid().ToString('N'))
  $ds=[Security.AccessControl.DirectorySecurity]::new()
  $ds.SetOwner($sid);$ds.SetAccessRuleProtection($true,$false)
  $rule=[Security.AccessControl.FileSystemAccessRule]::new($sid,[Security.AccessControl.FileSystemRights]::FullControl,([Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [Security.AccessControl.InheritanceFlags]::ObjectInherit),[Security.AccessControl.PropagationFlags]::None,[Security.AccessControl.AccessControlType]::Allow)
  $ds.AddAccessRule($rule);[void][IO.Directory]::CreateDirectory($stage,$ds)
  Private $stage $true
  $zip=Join-Path $stage 'runtime.zip';$runtime=Join-Path $stage 'runtime';$out=Join-Path $stage 'evidence'
  [IO.File]::WriteAllBytes($zip,[Convert]::FromBase64String($RuntimeB64))
  $step='runtime_hash_mismatch'
  if((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() -cne $RuntimeSha){Block $step}
  $step='runtime_shape_invalid'
  $expected=@('__init__.py','campaign_draft.py','campaign_write.py','campaign_shell_review.py','campaign_shell_actual.py','capture_private_files.py','catalog.py','config.py','db.py','errors.py','models.py','schemas.py','secrets.py','yandex_common.py','yandex_v5.py')|ForEach-Object {'direct_module/'+$_}
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $archive=[IO.Compression.ZipFile]::OpenRead($zip)
  try {
    $entries=@($archive.Entries)
    if($entries.Count -ne $expected.Count -or @($entries|Where-Object {$_.FullName -cnotin $expected -or $_.Length -gt 500000}).Count -ne 0 -or @($entries.FullName|Sort-Object -Unique).Count -ne $expected.Count){Block $step}
  }finally{$archive.Dispose()}
  [void][IO.Directory]::CreateDirectory($runtime,$ds);[void][IO.Directory]::CreateDirectory($out,$ds)
  Private $runtime $true;Private $out $true
  Expand-Archive -LiteralPath $zip -DestinationPath $runtime
  $step='expired'
  if([DateTime]::UtcNow -gt [DateTime]::Parse($Deadline).ToUniversalTime()){Block $step}
  $step='python_started_unknown'
  $env:DIRECT_MODULE_DB=$db;$env:PYTHONDONTWRITEBYTECODE='1'
  # Native Windows PowerShell -c can strip quotes. Send ASCII program text via stdin.
  $source=@'
import sys,runpy,base64
sys.path.insert(0,sys.argv.pop(1))
i=sys.argv.index('--name-b64')
name=base64.b64decode(sys.argv[i+1],validate=True).decode('utf-8')
sys.argv[i:i+2]=['--name',name]
runpy.run_module('direct_module.campaign_shell_actual',run_name='__main__')
'@
  $diag=Join-Path $stage 'local-diagnostic.txt'
  $ErrorActionPreference='Continue'
  $output=@($source| & $python -I -B - $runtime --capture-report $capture --out $out --report-sha $ReportSha --manifest-sha $ManifestSha --name-b64 $NameB64 --review-day '2027-01-01' --hold-start '2027-01-09' --input-sha $InputSha --plan-sha $PlanSha --confirm 'CREATE ONE SEARCH SHELL ONLY' 2>$diag)
  $exitCode=$LASTEXITCODE;$ErrorActionPreference='Stop'
  if($exitCode -ne 0 -or $output.Count -ne 1 -or [string]$output[0] -notmatch '^REPORT (.{1,4096})$'){throw 'unknown'}
  $obj=$Matches[1] | ConvertFrom-Json
  $allowed=@('operation','result','reason','stage','calls','preflight','reserved','attempted','id_saved','inactive')
  $keys=@($obj.PSObject.Properties.Name)
  if($keys.Count -ne $allowed.Count -or @($keys|Where-Object {$_ -cnotin $allowed}).Count -ne 0 -or $obj.operation -cne 'direct_one_shell' -or $obj.result -cnotin @('verified','blocked') -or $obj.reason -cnotmatch '^[a-z0-9_]{1,32}$' -or $obj.stage -cnotin @('local','reservation_check','preflight','reserve','add','readback','done') -or ($obj.calls -isnot [int] -and $obj.calls -isnot [long]) -or $obj.calls -lt 0 -or $obj.calls -gt 10){throw 'unknown'}
  foreach($b in @('preflight','reserved','attempted','id_saved','inactive')){if($obj.$b -isnot [bool]){throw 'unknown'}}
  if($obj.result -ceq 'verified' -and ($obj.stage -cne 'done' -or -not($obj.preflight -and $obj.reserved -and $obj.attempted -and $obj.id_saved -and $obj.inactive))){throw 'unknown'}
  Write-Output ('REPORT '+($obj|ConvertTo-Json -Compress))
  exit 0
}catch{
  # Once Python has begun, its exit failure is ambiguous, never claim no add or replay.
  if($step -ceq 'python_started_unknown'){
    Write-Output 'REPORT {"operation":"direct_one_shell","result":"blocked","reason":"python_started_unknown"}'
    exit 0
  }
  Block $step
}
