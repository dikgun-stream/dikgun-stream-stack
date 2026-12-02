# Squad Stream - deck button entry point.
#
# Toggles the stream wall watcher:
#   * not running  -> start it hidden (pythonw, logs to %LOCALAPPDATA%\SquadStream)
#   * running      -> stop it and close the wall's popout windows
#
# The deck exe (deck\Squad-Stream.exe) runs this hidden; it is also safe to run
# from a terminal for testing.

[CmdletBinding()]
param(
    [switch]$StatusOnly,
    [switch]$StopOnly,
    [string]$Python = ''
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $PSCommandPath
$stateDir = Join-Path $env:LOCALAPPDATA 'SquadStream'
$pidFile = Join-Path $stateDir 'watch.pid'
$logFile = Join-Path $stateDir 'squad.log'
New-Item -ItemType Directory -Path $stateDir -Force | Out-Null

if (-not $Python) {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe')
    )
    $Python = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $Python) { throw 'Python 3.12 not found (expected under %LOCALAPPDATA%\Programs\Python\Python312)' }
$pyw = $Python -replace 'python\.exe$', 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $Python }
$tool = Join-Path $here 'wall.py'

function Get-WatchProcess {
    if (-not (Test-Path $pidFile)) { return $null }
    $watched = 0
    try { $watched = [int](Get-Content $pidFile -Raw).Trim() } catch { return $null }
    if ($watched -le 0) { return $null }
    $p = Get-Process -Id $watched -ErrorAction SilentlyContinue
    if ($p) { return $p }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    return $null
}

function Stop-Watch {
    $p = Get-WatchProcess
    # ask the watcher to clean up (closes popouts) and exit
    & $Python $tool stop 2>&1 | Out-Null
    if ($p) {
        $deadline = (Get-Date).AddSeconds(6)
        while (-not $p.HasExited -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 250 }
        if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

$running = Get-WatchProcess
if ($StatusOnly) {
    if ($running) { Write-Host "running (pid $($running.Id))" } else { Write-Host 'stopped' }
    exit 0
}

if ($running -or $StopOnly) {
    Stop-Watch
    Write-Host 'Squad Stream stopped.'
    exit 0
}

# Don't launch two watchers.
if (Test-Path $pidFile) { Remove-Item $pidFile -Force -ErrorAction SilentlyContinue }
$outLog = Join-Path $stateDir 'watch.out.log'
$errLog = Join-Path $stateDir 'watch.err.log'
$proc = Start-Process -FilePath $pyw -ArgumentList @($tool, 'watch') -WindowStyle Hidden `
    -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
$proc.Id | Set-Content $pidFile -Encoding ascii
Write-Host "Squad Stream started (pid $($proc.Id)). Log: $logFile"
