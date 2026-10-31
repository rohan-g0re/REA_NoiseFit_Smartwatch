<#
watch_smoke.ps1 - live runbook for a homebrew watch app: re-pair, link-up, install, verify, launch, send.
Drives scripts\dfuture_client.py over BLE (AA:BB:CC:DD:EE:FF) one step at a time and stops at the first failure,
printing the client's exact output. PowerShell 5.1 compatible. Make sure nothing else holds the BLE link first.

Usage:
  .\scripts\watch_smoke.ps1 -Package build\com.claude.usage.zip           # full lifecycle
  .\scripts\watch_smoke.ps1 -Package build\app.zip -AppId com.claude.hello -NoRepair
  .\scripts\watch_smoke.ps1 -SkipInstall                                   # link-up, list, launch, send only
  .\scripts\watch_smoke.ps1 -SendOnly                                      # one usage push (push_usage_watch.py)
  .\scripts\watch_smoke.ps1 -Uninstall -AppId com.claude.usage             # uninstall and exit
Exit code: 0 all steps passed, 1 a step failed (see the banner and the summary table).
#>
[CmdletBinding()]
param(
    [string]$Package,
    [string]$AppId = 'com.claude.usage',
    [string]$Addr = 'AA:BB:CC:DD:EE:FF',
    [string]$LaunchUri,
    [switch]$NoRepair,
    [switch]$SkipInstall,
    [switch]$Uninstall,
    [switch]$SendOnly,
    [int]$Timeout = 60,
    [string]$RepairScript = 'C:\Users\user\AppData\Local\Temp\claude\C--Users-rohan-Desktop-Work-STUFF-Projects-REA-Watch\885a1433-37cf-4c7c-ab26-1e3902cfd3ac\scratchpad\clean_ble\repair_ble.py'
)

if (-not $LaunchUri) { $LaunchUri = "prc:///user/apps/$AppId/app.prc" }
$Client = Join-Path $PSScriptRoot 'dfuture_client.py'
$Pusher = Join-Path $PSScriptRoot 'push_usage_watch.py'
$Noise = 'NotSpecified|CategoryInfo|FullyQualified|At line|~~~~|^\+'
$script:Results = New-Object System.Collections.ArrayList

function Banner([string]$Title) {
    Write-Host ''
    Write-Host ('=' * 78) -ForegroundColor Cyan
    Write-Host ("  $Title") -ForegroundColor Cyan
    Write-Host ('=' * 78) -ForegroundColor Cyan
}

function Add-Result([string]$Step, [string]$Status, [string]$Detail) {
    [void]$script:Results.Add([pscustomobject]@{ Step = $Step; Status = $Status; Detail = $Detail })
}

function Show-Summary {
    Banner 'Summary'
    $script:Results | Format-Table -AutoSize -Wrap | Out-String | Write-Host
}

# Run python; returns @{ Code; Text } with PowerShell's NativeCommandError noise stripped from merged stderr.
function Invoke-Py([string[]]$PyArgs) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $raw = & python @PyArgs 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    $lines = $raw -split "`r?`n" | Where-Object { $_ -notmatch $Noise } | ForEach-Object { $_ -replace '^python(\.exe)? : ', '' }
    $text = ($lines -join "`n").Trim()
    Write-Host $text
    return @{ Code = $code; Text = $text }
}

function Invoke-Client([string[]]$CmdArgs, [switch]$Write) {
    $full = @('-I', $Client) + $CmdArgs + @('--ble', '--timeout', "$Timeout")
    if ($Write) { $full += '--i-understand' }
    Write-Host ('> python ' + ($full -join ' ')) -ForegroundColor DarkGray
    return Invoke-Py $full
}

function Stop-Fail([string]$Step, [string]$Why, $Res) {
    Add-Result $Step 'FAIL' $Why
    Write-Host ''
    Write-Host "FAILED at step '$Step': $Why" -ForegroundColor Red
    if ($Res) { Write-Host "--- exact client output (exit $($Res.Code)) ---"; Write-Host $Res.Text }
    Show-Summary
    exit 1
}

function Step-Client([string]$Step, [string[]]$CmdArgs, [switch]$Write) {
    Banner $Step
    $r = Invoke-Client $CmdArgs -Write:$Write
    if ($r.Code -ne 0) { Stop-Fail $Step "client exit $($r.Code)" $r }
    Add-Result $Step 'OK' ''
}

# ---- (1) optional re-pair -------------------------------------------------------------------------------------
if ($NoRepair) {
    Add-Result '1 re-pair' 'SKIP' '-NoRepair'
} else {
    Banner '1 re-pair (refresh the Windows LE bond)'
    if (-not (Test-Path $RepairScript)) { Stop-Fail '1 re-pair' "repair script not found: $RepairScript" $null }
    $r = Invoke-Py @('-I', $RepairScript)
    if ($r.Code -ne 0 -or $r.Text -notmatch 'final paired=\s*True') { Stop-Fail '1 re-pair' "no 'final paired= True' (exit $($r.Code))" $r }
    Add-Result '1 re-pair' 'OK' 'final paired= True'
}

# ---- mode: -Uninstall ------------------------------------------------------------------------------------------
if ($Uninstall) {
    Step-Client "uninstall $AppId" @('uninstall', $Addr, $AppId) -Write
    Show-Summary
    exit 0
}

# ---- mode: -SendOnly -------------------------------------------------------------------------------------------
if ($SendOnly) {
    Banner 'send one usage payload (push_usage_watch.py)'
    $r = Invoke-Py @('-I', $Pusher, '--addr', $Addr, '--app', $AppId)
    if ($r.Code -ne 0) { Stop-Fail 'send usage' "push_usage_watch exit $($r.Code) (1 build, 2 unreachable, 3 refused)" $r }
    Add-Result 'send usage' 'OK' 'delivered (205)'
    Show-Summary
    exit 0
}

# ---- (2) link-up, (3) apps before -------------------------------------------------------------------------------
Step-Client '2 linkup' @('linkup', $Addr)
Step-Client '3 apps (before)' @('apps', $Addr)

# ---- (4) install -----------------------------------------------------------------------------------------------
if ($SkipInstall) {
    Add-Result '4 install' 'SKIP' '-SkipInstall'
} else {
    Banner "4 install $Package --launch"
    if (-not $Package) { Stop-Fail '4 install' '-Package is required unless -SkipInstall' $null }
    if (-not (Test-Path $Package -PathType Leaf)) { Stop-Fail '4 install' "package not found: $Package" $null }
    $pkg = (Resolve-Path $Package).Path
    $r = Invoke-Client @('install', $Addr, $pkg, '--launch') -Write
    $m = [regex]::Match($r.Text, 'user_app_install -> (-?\d+) \(([^)]*)\)')
    if (-not $m.Success) { Stop-Fail '4 install' "no 'user_app_install -> N' line (exit $($r.Code))" $r }
    $n = [int]$m.Groups[1].Value
    $meaning = $m.Groups[2].Value
    if ($n -ne 0) { Stop-Fail '4 install' "user_app_install -> $n ($meaning)" $r }
    if ($r.Code -ne 0) { Stop-Fail '4 install' "code 0 but client exit $($r.Code)" $r }
    Add-Result '4 install' 'OK' "user_app_install -> 0 ($meaning)"
}

# ---- (5) verify on the filesystem, (6) launch ------------------------------------------------------------------
Step-Client '5a ls /user/apps' @('ls', $Addr, '/user/apps')
Step-Client "5b ls /user/apps/$AppId" @('ls', $Addr, "/user/apps/$AppId")
Step-Client "6 launch $LaunchUri" @('launch', $Addr, $LaunchUri) -Write

# ---- (7) real usage payload, (8) synthetic fallback ------------------------------------------------------------
Banner '7 push real usage payload (push_usage_watch.py --want-reply)'
$r = Invoke-Py @('-I', $Pusher, '--addr', $Addr, '--app', $AppId, '--want-reply')
if ($r.Code -eq 0) {
    Add-Result '7 push usage' 'OK' 'delivered (205)'
    Add-Result '8 send synthetic' 'SKIP' 'step 7 passed'
} elseif ($r.Code -eq 2 -or $r.Code -eq 3) {
    Add-Result '7 push usage' 'WARN' "exit $($r.Code) (2 unreachable, 3 refused); trying fallback"
    Banner "8 send $AppId 30001 @synthetic.json (fallback)"
    $now = [int64][math]::Floor((Get-Date).ToUniversalTime().Subtract([datetime]'1970-01-01').TotalSeconds)
    $json = '{"v":1,"ts":' + $now + ',"day":' + (Get-Date -Format yyyyMMdd) + ',"act":1,' +
            '"today":{"tok":1,"in":0,"out":0,"cache":0,"sess":1},"week":{"tok":1,"sess":1,"days":[0,0,0,0,0,0,1]},' +
            '"month":{"tok":1},"model":"smoke","s":"watch_smoke synthetic"}'
    $tmp = Join-Path ([IO.Path]::GetTempPath()) 'watch_smoke_payload.json'
    [IO.File]::WriteAllText($tmp, $json, (New-Object System.Text.UTF8Encoding $false))   # no BOM: json.loads rejects it
    $s = Invoke-Client @('send', $Addr, $AppId, '30001', "@$tmp") -Write
    Remove-Item $tmp -ErrorAction SilentlyContinue
    if ($s.Code -ne 0) { Stop-Fail '8 send synthetic' "client exit $($s.Code)" $s }
    Write-Host '--- reply ---'; Write-Host $s.Text
    Add-Result '8 send synthetic' 'OK' 'reply printed above'
} else {
    Stop-Fail '7 push usage' "push_usage_watch exit $($r.Code) (1 = payload build failed)" $r
}

Show-Summary
exit 0
