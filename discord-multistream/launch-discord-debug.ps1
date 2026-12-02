# Starts Discord with the Chrome DevTools port open, then verifies it.
#
# The wall/Go-Live tool talks to Discord's renderer over CDP, so Discord must be
# started with --remote-debugging-port. This script:
#   1. resolves the newest app-* directory (Discord updates move it),
#   2. fully quits every Discord process (single-instance lock otherwise wins),
#   3. starts Discord directly with the flag, and
#   4. waits until http://127.0.0.1:$Port/json/version answers.
#
# Usage:
#   powershell -File launch-discord-debug.ps1            # restart if needed
#   powershell -File launch-discord-debug.ps1 -NoRestart # only start (assumes closed)
#   powershell -File launch-discord-debug.ps1 -Port 9333

[CmdletBinding()]
param(
    [int]$Port = 9333,
    [switch]$NoRestart
)

$ErrorActionPreference = 'Stop'

function Get-DiscordExe {
    $root = Join-Path $env:LOCALAPPDATA 'Discord'
    $apps = Get-ChildItem $root -Directory -Filter 'app-*' -ErrorAction SilentlyContinue |
        Sort-Object { [version]($_.Name -replace '^app-', '') } -Descending
    if (-not $apps) { throw "Discord install not found under $root" }
    $exe = Join-Path $apps[0].FullName 'Discord.exe'
    if (-not (Test-Path $exe)) { throw "Discord.exe not found at $exe" }
    return $exe
}

function Test-Cdp([int]$p) {
    try {
        $v = Invoke-RestMethod "http://127.0.0.1:$p/json/version" -TimeoutSec 3
        return $v
    } catch { return $null }
}

$exe = Get-DiscordExe
Write-Host "  Discord: $exe"

$alive = Get-Process -Name Discord -ErrorAction SilentlyContinue
if ($alive -and $NoRestart) {
    Write-Host "  Discord is already running and -NoRestart was given. Stop it first." -ForegroundColor Yellow
    exit 2
}

if ($alive -and -not $NoRestart) {
    Write-Host "  stopping Discord ($($alive.Count) processes) ..."
    foreach ($p in $alive | Where-Object { $_.MainWindowHandle -ne 0 }) {
        try { [void]$p.CloseMainWindow() } catch { }
    }
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Process -Name Discord -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 300
    }
    if (Get-Process -Name Discord -ErrorAction SilentlyContinue) {
        & taskkill.exe /F /T /IM Discord.exe 2>&1 | Out-Null
        Start-Sleep -Seconds 2
    }
}

$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) { throw "port $Port is already in use (pid $($busy.OwningProcess))" }

Write-Host "  launching with --remote-debugging-port=$Port ..."
Start-Process -FilePath $exe -ArgumentList @(
    "--remote-debugging-port=$Port",
    '--remote-allow-origins=*'
) -WorkingDirectory (Split-Path $exe -Parent) | Out-Null

$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 1
    $v = Test-Cdp $Port
    if ($v) {
        Write-Host "  CDP up: $($v.Browser)" -ForegroundColor Green
        exit 0
    }
}
Write-Host "  CDP did not come up on port $Port." -ForegroundColor Red
exit 1
