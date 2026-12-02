# Patch the SQUAD button into the currently displayed Stream Dock page (and the
# two other pages), while the Stream Dock app is stopped so it cannot overwrite
# the manifests on exit/refresh.
$ErrorActionPreference = 'Stop'
$profiles = Join-Path $env:APPDATA 'HotSpot\StreamDock\profiles'
$liveId = 'MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA'
$root = Join-Path $profiles "$liveId.sdProfile"
$exe = Join-Path $PSScriptRoot 'deck\Squad-Stream.exe'
if (-not (Test-Path $exe)) { throw "missing $exe" }

$dockExe = 'C:\Program Files (x86)\Stream Dock AJAZZ Global\Stream Dock AJAZZ.exe'

# 1. stop the app hard so it cannot restore its in-memory layout over our edit
Get-Process -Name 'Stream Dock AJAZZ' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$patched = @()

function Patch-Manifest([string]$path, [string]$label) {
    if (-not (Test-Path $path)) { return }
    $json = Get-Content $path -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $json.Actions) { return }
    $slots = $json.Actions.PSObject.Properties.Name
    if ($slots -contains '5,2') {
        $existing = $json.Actions.'5,2'
        if ($existing.Name -eq 'SQUAD') { Write-Host "  $label : already installed"; return }
        return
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
    Copy-Item $path "$path.squad-bak-$stamp" -Force
    $json.Actions | Add-Member -NotePropertyName '5,2' -NotePropertyValue ([pscustomobject]$action) -Force
    [System.IO.File]::WriteAllText($path, ($json | ConvertTo-Json -Depth 100), $utf8)
    Write-Host "  $label : SQUAD added at 5,2"
    $script:patched += $path
}

Write-Host '  patching pages:'
# the page the deck is currently showing
$current = $null
$rootManifest = Join-Path $root 'manifest.json'
if (Test-Path $rootManifest) {
    $rm = Get-Content $rootManifest -Raw -Encoding UTF8 | ConvertFrom-Json
    $current = $rm.Pages.Current
}
if ($current) {
    $curManifest = Join-Path $root (Join-Path 'profiles' (Join-Path $current 'manifest.json'))
    Patch-Manifest $curManifest "current page ($current)"
}
Patch-Manifest $rootManifest 'page 1 (root)'

# other real pages (skip obvious backups)
Get-ChildItem (Join-Path $root 'profiles') -Directory -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Name -eq $current) { return }
    Patch-Manifest (Join-Path $_.FullName 'manifest.json') "page $($_.Name)"
}

Write-Host "  patched manifests: $($patched.Count)"
Start-Sleep -Milliseconds 500

# 2. start Stream Dock again
Start-Process -FilePath $dockExe -WorkingDirectory (Split-Path $dockExe -Parent) | Out-Null
Start-Sleep -Seconds 6

# 3. verify it did not strip the button
Write-Host '  verification after restart:'
$ok = 0
foreach ($p in @($rootManifest) + @(Get-ChildItem (Join-Path $root 'profiles') -Directory | ForEach-Object { Join-Path $_.FullName 'manifest.json' })) {
    if (-not (Test-Path $p)) { continue }
    try { $j = Get-Content $p -Raw -Encoding UTF8 | ConvertFrom-Json } catch { continue }
    $has = ($j.Actions.PSObject.Properties.Name -contains '5,2') -and ($j.Actions.'5,2'.Name -eq 'SQUAD')
    if ($has) { $ok++; Write-Host "    OK  $($j.Name)  $($p.Replace($profiles,''))" }
}
Write-Host "  pages with SQUAD: $ok"
if ($ok -eq 0) { Write-Host '  WARNING: Stream Dock may have rejected the action' -ForegroundColor Yellow }
