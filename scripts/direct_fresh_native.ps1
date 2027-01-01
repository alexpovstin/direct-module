# Render the three placeholders only, then sign exact script bytes in trusted-v1.
# No external file transfer, no API write, no new account.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$VerbosePreference='SilentlyContinue'
$DebugPreference='SilentlyContinue'
$RuntimeB64='__RUNTIME_B64__'
$RuntimeSha='__RUNTIME_SHA256__'
$Deadline='__NOT_AFTER_UTC__'
function Result([string]$reason){
  if($reason -notmatch '^[a-z0-9_]{1,32}$'){$reason='wrapper_blocked'}
  Write-Output ('REPORT '+([ordered]@{operation='direct_fresh_capture';result='blocked';reason=$reason}|ConvertTo-Json -Compress))
  exit 0
}
try{
  $step='expired'
  if([DateTime]::UtcNow -gt [DateTime]::Parse($Deadline).ToUniversalTime()){Result 'expired'}
  # UAC-off/elevated token is expected; never use its default Administrators owner.
  # Each evidence file/directory is created with explicit current SID, protected ACL.
  $step='identity_unavailable'
  $who=[Security.Principal.WindowsIdentity]::GetCurrent()
  $sid=$who.User
  if($null -eq $sid){Result 'identity_unavailable'}
  $step='path_missing'
  $projects='F:\projects';$tests=Join-Path $projects '_test-runs';$root=Join-Path $projects 'Direct Modul'
  $db=Join-Path $root 'data\direct-module.sqlite3';$python=Join-Path $root '.venv\Scripts\python.exe'
  foreach($p in @('F:\',$projects,$tests,$root,(Join-Path $root 'data'),$db,(Join-Path $root '.venv'),(Join-Path $root '.venv\Scripts'),$python)){
    if(-not(Test-Path -LiteralPath $p)){Result 'path_missing'}
    if((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){Result 'unsafe_path'}
  }
  if(-not(Test-Path -LiteralPath $python -PathType Leaf) -or -not(Test-Path -LiteralPath $db -PathType Leaf)){Result 'path_missing'}
  $step='runtime_invalid'
  if($RuntimeSha -cnotmatch '^[a-f0-9]{64}$' -or $RuntimeB64.Length -gt 500000 -or $RuntimeB64 -notmatch '^[A-Za-z0-9+/=]+$'){Result 'runtime_invalid'}
  $stage=Join-Path $tests ('ecositi-direct-fresh-'+[guid]::NewGuid().ToString('N'))
  $step='private_storage_failed'
  if(Test-Path -LiteralPath $stage){Result 'stage_exists'}
  $ds=[Security.AccessControl.DirectorySecurity]::new()
  $ds.SetOwner($sid);$ds.SetAccessRuleProtection($true,$false)
  $rule=[Security.AccessControl.FileSystemAccessRule]::new($sid,[Security.AccessControl.FileSystemRights]::FullControl,([Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [Security.AccessControl.InheritanceFlags]::ObjectInherit),[Security.AccessControl.PropagationFlags]::None,[Security.AccessControl.AccessControlType]::Allow)
  $ds.AddAccessRule($rule);[void][IO.Directory]::CreateDirectory($stage,$ds)
  $acl=Get-Acl -LiteralPath $stage
  if($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value -or -not $acl.AreAccessRulesProtected){Result 'private_storage_failed'}
  foreach($a in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){
    if($a.AccessControlType -eq 'Allow' -and $a.IdentityReference.Value -ne $sid.Value){Result 'private_storage_failed'}
  }
  $zip=Join-Path $stage 'runtime.zip';$runtime=Join-Path $stage 'runtime';$out=Join-Path $stage 'evidence'
  [IO.File]::WriteAllBytes($zip,[Convert]::FromBase64String($RuntimeB64))
  $step='runtime_hash_mismatch'
  if((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() -cne $RuntimeSha){Result 'runtime_hash_mismatch'}
  $step='runtime_shape_invalid'
  $expected=@('__init__.py','campaign_draft.py','campaign_readonly_capture.py','campaign_fresh_capture.py','capture_private_files.py','campaign_write.py','catalog.py','config.py','db.py','errors.py','models.py','schemas.py','secrets.py','yandex_common.py','yandex_v5.py')|ForEach-Object {'direct_module/'+$_}
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $archive=[IO.Compression.ZipFile]::OpenRead($zip)
  try {
    $entries=@($archive.Entries)
    if($entries.Count -ne $expected.Count -or @($entries|Where-Object {$_.FullName -cnotin $expected -or $_.Length -gt 500000}).Count -ne 0 -or @($entries.FullName|Sort-Object -Unique).Count -ne $expected.Count){Result 'runtime_shape_invalid'}
  } finally {$archive.Dispose()}
  [void][IO.Directory]::CreateDirectory($runtime,$ds);[void][IO.Directory]::CreateDirectory($out,$ds)
  foreach($d in @($runtime,$out)){
    $acl=Get-Acl -LiteralPath $d
    if($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value -or -not $acl.AreAccessRulesProtected){Result 'private_storage_failed'}
    foreach($a in $acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])){
      if($a.AccessControlType -eq 'Allow' -and $a.IdentityReference.Value -ne $sid.Value){Result 'private_storage_failed'}
    }
  }
  Expand-Archive -LiteralPath $zip -DestinationPath $runtime
  $step='python_failed'
  $env:DIRECT_MODULE_DB=$db;$env:PYTHONDONTWRITEBYTECODE='1'
  $diag=Join-Path $stage 'local-diagnostic.txt'
  # No credentials on argv. A private stderr file is outside the export manifest.
  $source="import sys,runpy;sys.path.insert(0,r'$runtime');sys.argv=['campaign_fresh_capture','--out',r'$out'];runpy.run_module('direct_module.campaign_fresh_capture',run_name='__main__')"
  $ErrorActionPreference='Continue';$output=@(& $python -I -B -c $source 2>$diag);$exitCode=$LASTEXITCODE;$ErrorActionPreference='Stop'
  if($exitCode -ne 0 -or $output.Count -ne 1 -or [string]$output[0] -notmatch '^REPORT (.{1,4096})$'){Result 'python_failed'}
  $step='report_invalid'
  $obj=$Matches[1] | ConvertFrom-Json
  $allowed=@('operation','result','reason','calls','http','campaigns','groups','keywords','ads','manifest','raw_files','unknown')
  $keys=@($obj.PSObject.Properties.Name)
  if($keys.Count -notin @(3,12) -or @($keys|Where-Object {$_ -cnotin $allowed}).Count -ne 0 -or $obj.operation -cne 'direct_fresh_capture' -or $obj.result -cnotin @('complete','partial','blocked') -or $obj.reason -cnotin @('ok','output_invalid','capture_blocked','raw_incomplete','client_mismatch','counts_changed','state_changed','invalid_response_page','pagination_invalid','scope_mismatch','call_cap','api_rejected','http_failed','client_unverified','storage_unverified','manifest_blocked')){Result 'report_invalid'}
  if($keys.Count -eq 3){if($obj.result -cne 'blocked'){Result 'report_invalid'};Result ([string]$obj.reason)}
  foreach($key in @('calls','http','campaigns','groups','keywords','ads','raw_files','unknown')){
    $v=$obj.$key
    if(($v -isnot [int] -and $v -isnot [long]) -or $v -lt -1 -or $v -gt 1000000){Result 'report_invalid'}
  }
  if($obj.manifest -isnot [bool] -or $obj.calls -lt 0 -or $obj.calls -gt 20 -or $obj.http -lt 0 -or $obj.http -gt 599 -or $obj.raw_files -lt 0 -or $obj.raw_files -gt 20 -or $obj.unknown -lt 0 -or $obj.unknown -gt 20){Result 'report_invalid'}
  if($obj.result -cin @('complete','partial') -and ($obj.manifest -ne $true -or $obj.campaigns -ne 3)){Result 'report_invalid'}
  if($obj.manifest -eq $true -and -not(Test-Path -LiteralPath (Join-Path $out 'manifest.json') -PathType Leaf)){Result 'report_invalid'}
  Write-Output ('REPORT '+($obj|ConvertTo-Json -Compress))
  exit 0
}catch {Result $step}
