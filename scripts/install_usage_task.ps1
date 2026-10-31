<#
.SYNOPSIS
  Register / update / remove the Windows Scheduled Task "REA_Watch_push_usage", which runs
  scripts\push_usage_watch.py every 15 minutes (PC -> watch app com.claude.usage over BLE).

.DESCRIPTION
  Mirrors REA_Watch_publish_usage (same user, Interactive logon, Limited run level, "python -I <script>"),
  with three differences: pythonw.exe is used when present so no console window flashes every 15 minutes,
  it may start on battery (it is a laptop), and each run is capped at 10 minutes.
  Idempotent: re-running replaces the task definition in place (Register-ScheduledTask -Force).
  Interactive logon is deliberate: Windows BLE (WinRT) needs the user's session, so the task runs only while
  the owner is logged on. push_usage_watch.py exits non-zero when the watch is asleep; Task Scheduler just
  records the last result, and the next run 15 minutes later tries again.

.PARAMETER Remove
  Unregister the task and exit.

.PARAMETER Minutes
  Repetition interval (default 15).

.PARAMETER Python
  Interpreter to use. Default: pythonw.exe next to the "python" on PATH, else python.exe.

.PARAMETER ExtraArgs
  Extra arguments for push_usage_watch.py, e.g. "--attempts 2 --want-reply".

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install_usage_task.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install_usage_task.ps1 -Remove
  Get-ScheduledTaskInfo -TaskName REA_Watch_push_usage      # last run time / result
#>
[CmdletBinding()]
param(
    [switch]$Remove,
    [ValidateRange(5, 1440)][int]$Minutes = 15,
    [string]$Python = "",
    [string]$ExtraArgs = ""
)

$ErrorActionPreference = "Stop"
$TaskName = "REA_Watch_push_usage"
$Script = Join-Path $PSScriptRoot "push_usage_watch.py"
$Repo = Split-Path $PSScriptRoot -Parent

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

if ($Remove) {
    if ($existing) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Output "removed scheduled task $TaskName"
    } else {
        Write-Output "scheduled task $TaskName not present; nothing to remove"
    }
    return
}

if (-not (Test-Path $Script)) { throw "missing $Script" }

if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "python not found on PATH; pass -Python C:\path\to\python.exe" }
    $py = $cmd.Source
    $pyw = Join-Path (Split-Path $py -Parent) "pythonw.exe"
    if (Test-Path $pyw) { $Python = $pyw } else { $Python = $py }
}
if (-not (Test-Path $Python)) { throw "interpreter not found: $Python" }

$argLine = "-I `"$Script`""
if ($ExtraArgs) { $argLine = "$argLine $ExtraArgs" }

$action = New-ScheduledTaskAction -Execute $Python -Argument $argLine -WorkingDirectory $Repo
# Start a minute from now, repeat every $Minutes indefinitely (no -RepetitionDuration = no end on Win10/11).
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force `
    -Description "REA_Watch: push Claude usage to the watch app com.claude.usage over BLE every $Minutes min (scripts\push_usage_watch.py; log: logs\push_usage_watch.log)" | Out-Null

$verb = "registered"
if ($existing) { $verb = "updated" }
Write-Output "$verb scheduled task $TaskName"
Write-Output "  every $Minutes min: $Python $argLine"
Write-Output "  working dir: $Repo"
Write-Output "  log: $(Join-Path $Repo 'logs\push_usage_watch.log')"
Write-Output "  remove with: powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Remove"
