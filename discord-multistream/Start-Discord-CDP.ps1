# Started at login by the "Discord" Run entry installed by install-autostart.ps1.
# Starts the Squad Stream helper, then Discord with the DevTools port so the
# Vencord SquadWall plugin can be driven by the SQUAD deck key.
param([int]$Port = 9333)

$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot

# ---- helper daemon (pythonw, hidden) ---------------------------------------
$stateDir = Join-Path $env:LOCALAPPDATA 'SquadStream'
$pidFile = Join-Path $stateDir 'helper.pid'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null
$pyw = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe'
$helper = Join-Path $root 'squad_helper.py'
$helperRunning = $false
if (Test-Path $pidFile) {
    try {
        $hp = [int](Get-Content $pidFile -Raw).Trim()
        if (Get-Process -Id $hp -ErrorAction SilentlyContinue) { $helperRunning = $true }
    } catch { }
}
if (-not $helperRunning -and (Test-Path $pyw) -and (Test-Path $helper)) {
    try {
        $proc = Start-Process -FilePath $pyw -ArgumentList @($helper) -WorkingDirectory $root -WindowStyle Hidden -PassThru
        $proc.Id | Set-Content $pidFile -Encoding ascii
    } catch { }
}

# ---- Discord with the debug port -------------------------------------------
$discordRoot = Join-Path $env:LOCALAPPDATA 'Discord'
$apps = Get-ChildItem $discordRoot -Directory -Filter 'app-*' -ErrorAction SilentlyContinue |
    Sort-Object { [version]($_.Name -replace '^app-', '') } -Descending
if (-not $apps) { exit 1 }
$exe = Join-Path $apps[0].FullName 'Discord.exe'
if (-not (Test-Path $exe)) { exit 1 }
Start-Process -FilePath $exe -ArgumentList @(
    "--remote-debugging-port=$Port",
    '--remote-allow-origins=*'
) -WorkingDirectory (Split-Path $exe -Parent) | Out-Null
