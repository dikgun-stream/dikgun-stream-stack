# Makes Discord always start with the DevTools port open (so the deck button
# works first try, even after a reboot or a Discord update restart).
#
# It replaces the HKCU Run entry "Discord" with a hidden PowerShell launcher that
# resolves the newest app-* directory and passes --remote-debugging-port.
#
#   powershell -File install-autostart.ps1 -DryRun     # show what would change
#   powershell -File install-autostart.ps1            # apply
#   powershell -File install-autostart.ps1 -Restore   # put the original back
#
# Note: Discord updates can rewrite its own Run entry; re-run the installer if
# `multistream.py doctor` says CDP is unreachable after an update.

[CmdletBinding()]
param(
    [int]$Port = 9333,
    [switch]$DryRun,
    [switch]$Restore
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSCommandPath
$stateDir = Join-Path $env:LOCALAPPDATA 'SquadStream'
$statePath = Join-Path $stateDir 'autostart.json'
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$launcher = Join-Path $here 'Start-Discord-CDP.ps1'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null

$current = $null
try {
    $props = Get-ItemProperty -Path $runKey -ErrorAction Stop
    $current = $props.'Discord'
} catch { }

if ($Restore) {
    if (-not (Test-Path $statePath)) { throw "nothing to restore (no $statePath)" }
    $saved = Get-Content $statePath -Raw | ConvertFrom-Json
    if ($saved.original) {
        Set-ItemProperty -Path $runKey -Name 'Discord' -Value $saved.original
        Write-Host "  restored HKCU Run Discord = $($saved.original)"
    } else {
        Remove-ItemProperty -Path $runKey -Name 'Discord' -ErrorAction SilentlyContinue
        Write-Host '  removed HKCU Run Discord (there was none before)'
    }
    Remove-Item $statePath -Force
    exit 0
}

if (-not (Test-Path $launcher)) { throw "launcher missing: $launcher" }
$newValue = 'powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $launcher + '"'

Write-Host ''
Write-Host '  Squad Stream autostart installer'
Write-Host '  ================================'
Write-Host "  current : $current"
Write-Host "  new     : $newValue"
Write-Host "  port    : $Port"
Write-Host ''

if ($DryRun) {
    Write-Host '  -DryRun: nothing written' -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path $statePath)) {
    [ordered]@{
        savedAt  = (Get-Date).ToUniversalTime().ToString('o')
        original = $current
    } | ConvertTo-Json | Set-Content -Path $statePath -Encoding utf8
}

Set-ItemProperty -Path $runKey -Name 'Discord' -Value $newValue
Write-Host '  HKCU Run Discord updated.' -ForegroundColor Green
Write-Host '  Next login (or next launch via this entry) starts Discord with CDP.'
Write-Host '  Revert with: powershell -File install-autostart.ps1 -Restore'
