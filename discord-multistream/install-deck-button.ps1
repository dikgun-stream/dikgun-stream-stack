# Adds (or removes) the SQUAD button on the installed DikGun Stream deck profile.
#
# The button is a native Stream Dock "Open" action pointing at
# deck\Squad-Stream.exe, which toggles the stream wall watcher hidden.
#
#   powershell -File install-deck-button.ps1 -WhatIf
#   powershell -File install-deck-button.ps1
#   powershell -File install-deck-button.ps1 -Remove
#
# A timestamped backup of the manifest is written next to it first. Restart
# Stream Dock (or switch profiles) after installing.

[CmdletBinding()]
param(
    [switch]$WhatIf,
    [switch]$Remove,
    [string]$Slot = '5,2'
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSCommandPath
$exe = Join-Path $here 'deck\Squad-Stream.exe'
if (-not $Remove -and -not (Test-Path $exe)) {
    throw "missing $exe - run deck\build-launcher.ps1 first"
}

$profilesDir = Join-Path $env:APPDATA 'HotSpot\StreamDock\profiles'
# The live profile, never one of the timestamped backups the deck installer makes.
$liveId = 'MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA'
$target = $null
$exact = Join-Path $profilesDir "$liveId.sdProfile"
if (Test-Path (Join-Path $exact 'manifest.json')) {
    $target = $exact
} else {
    $candidates = Get-ChildItem $profilesDir -Directory -Filter '*.sdProfile' -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notmatch '(?i)backup|\.bak' } |
        Sort-Object LastWriteTime -Descending
    foreach ($dir in $candidates) {
        $man = Join-Path $dir.FullName 'manifest.json'
        if (-not (Test-Path $man)) { continue }
        try {
            $json = Get-Content $man -Raw -Encoding UTF8 | ConvertFrom-Json
        } catch { continue }
        if ($json.Name -eq 'DikGun Stream' -and $json.Actions) { $target = $dir.FullName; break }
    }
}
if (-not $target) { throw 'DikGun Stream profile not found under ' + $profilesDir }
$manifestPath = Join-Path $target 'manifest.json'

Write-Host ''
Write-Host '  Squad Stream deck button'
Write-Host '  ========================'
Write-Host "  profile : $target"
Write-Host "  exe     : $exe"
Write-Host "  slot    : $Slot"
Write-Host ''

$json = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$slots = $json.Actions.PSObject.Properties.Name

if ($Remove) {
    if ($slots -notcontains $Slot) { Write-Host '  no SQUAD button on that slot'; exit 0 }
    if ($WhatIf) { Write-Host '  -WhatIf: would remove the button'; exit 0 }
    $backup = "$manifestPath.squad-before-remove-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
    Copy-Item $manifestPath $backup -Force
    $json.Actions.PSObject.Properties.Remove($Slot)
    $text = $json | ConvertTo-Json -Depth 100
    [System.IO.File]::WriteAllText($manifestPath, $text, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host '  removed. Restart Stream Dock or switch profiles.' -ForegroundColor Green
    exit 0
}

if ($slots -contains $Slot) {
    $existing = $json.Actions.$Slot
    if ($existing.Name -eq 'SQUAD') { Write-Host "  SQUAD already installed on slot $Slot"; exit 0 }
    throw "slot $Slot is already used by '$($existing.Name)' - choose another -Slot"
}

$action = [ordered]@{
    ActionID   = [guid]::NewGuid().ToString()
    Controller = ''
    Name       = 'SQUAD'
    Settings   = @{ path = $exe }
    State      = 0
    States     = @(@{ Title = 'SQUAD'; FontSize = 8; TitleAlignment = 'middle' })
    UUID       = 'com.hotspot.streamdock.system.open'
}

Write-Host '  adding action:'
Write-Host ("    uuid={0}" -f $action.UUID)
Write-Host ("    path={0}" -f $exe)
if ($WhatIf) {
    Write-Host '  -WhatIf: nothing written' -ForegroundColor Yellow
    exit 0
}

$backup = "$manifestPath.squad-backup-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
Copy-Item $manifestPath $backup -Force
Write-Host "  backed up manifest -> $(Split-Path -Leaf $backup)" -ForegroundColor DarkGray

$json.Actions | Add-Member -NotePropertyName $Slot -NotePropertyValue ([pscustomobject]$action) -Force
$text = $json | ConvertTo-Json -Depth 100
# No BOM: the Stream Dock JSON parser rejects a UTF-8 BOM.
[System.IO.File]::WriteAllText($manifestPath, $text, (New-Object System.Text.UTF8Encoding($false)))

# verify it still parses and the slot is there
$check = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$ok = $check.Actions.PSObject.Properties.Name -contains $Slot
Write-Host ("  manifest verified: {0} buttons, SQUAD present: {1}" -f `
    ($check.Actions.PSObject.Properties.Name.Count), $ok) -ForegroundColor Green
Write-Host '  Restart Stream Dock (tray -> Exit, then start it again) or switch profiles.'
