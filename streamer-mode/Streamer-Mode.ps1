<#
.SYNOPSIS
    Streamer Mode for DikGun. Puts the machine into a clean streaming desktop and
    tiles the streaming apps onto the HP monitor (the streaming screen).

.DESCRIPTION
    -Mode stream  : hides desktop icons, auto-hides the taskbar, launches + tiles
                    OBS, dashboard, chat and Stream Dock on the HP monitor.
    -Mode dev     : same tiling, but ALSO Streamer.bot + DeepSeek Harness, and
                    nothing is hidden (a dev box should stay usable).
    -Restore      : undo (taskbar + icons back to how they were).
    -DryRun       : print every planned rect / flag, touch nothing.

    Built on verified behaviour for Windows 11 build 26200 (25H2):
      * ABM_SETSTATE(3) flips taskbar auto-hide on all monitors instantly, with no
        explorer restart, and is exactly reversible.
      * Desktop icons are a ShowWindow on the SysListView32 named 'FolderView'.
        Non-persistent by design -- it self-heals on reboot / explorer restart.
      * All three monitors are 96 DPI, so pixel maths is exact. DPI awareness is
        still set first, because an unaware process gets virtualised coordinates.
      * The monitors are not at non-negative coords (the HP sits at Y = -900 and
        the Hisense at Y = -193). Nothing here may assume non-negative coords.
#>

[CmdletBinding()]
param(
    [ValidateSet('stream', 'dev')]
    [string]$Mode = 'stream',
    [switch]$Restore,
    [switch]$DryRun,
    # TikTok goes out through TikTok LIVE Studio, which needs the read-only shim
    # and a tunnel for its overlay Link sources. On by default in stream mode.
    [switch]$NoTikTok,
    # keep the LIVE Studio window visible instead of minimising it
    [switch]$ShowTikTok
)

$ErrorActionPreference = 'Stop'

# --------------------------------------------------------------------------- setup
$StateDir = Join-Path $env:LOCALAPPDATA 'StreamerMode'
$StatePath = Join-Path $StateDir 'state.json'
$LogPath = Join-Path $StateDir 'last-run.log'
New-Item -ItemType Directory -Path $StateDir -Force | Out-Null

$script:Warnings = @()
function Write-Log([string]$msg) {
    $line = "{0}  {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg
    Add-Content -Path $LogPath -Value $line -Encoding utf8
    Write-Host $line
}
function Warn([string]$msg) {
    $script:Warnings += $msg
    Write-Log "WARN  $msg"
}

# DPI awareness must be the first thing we do.
Add-Type @'
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class W
{
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool SetProcessDPIAware();

    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern IntPtr FindWindow(string cls, string title);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls, string title);

    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);

    // Visible bounds, excluding the invisible DWM resize border. Tiling with
    // GetWindowRect alone makes adjacent windows look overlapped by ~7-8px.
    [DllImport("dwmapi.dll")]
    public static extern int DwmGetWindowAttribute(IntPtr hwnd, int attr, out RECT rect, int size);

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    public struct APPBARDATA {
        public int cbSize;
        public IntPtr hWnd;
        public uint uCallbackMessage;
        public uint uEdge;
        public RECT rc;
        public IntPtr lParam;
    }

    [DllImport("shell32.dll")]
    public static extern IntPtr SHAppBarMessage(uint msg, ref APPBARDATA data);
}
'@

try {
    if (-not [W]::SetProcessDpiAwarenessContext([IntPtr](-4))) { [W]::SetProcessDPIAware() | Out-Null }
} catch { [W]::SetProcessDPIAware() | Out-Null }

# ------------------------------------------------------------------- constants
# The streaming screen is the HP P204: 1600x900 at (182,-900) - full height
# because auto-hide is on. (After the Dec-27 cable swap the displays are:
#   \\.\DISPLAY1 Hisense 1920x1080@60 at (1920,-193), \\.\DISPLAY2 ZOWIE primary
#   1920x1080@240 at (0,0), \\.\DISPLAY3 HP P204 1600x900@60 at (182,-900).)
$MON_X = 182
$MON_Y = -900
$MON_W = 1600
$MON_H = 900

$SWP_FLAGS = 0x0114 + 0x4000      # NOZORDER|NOACTIVATE|NOCOPYBITS + ASYNCWINDOWPOS
$ABM_SETSTATE = 0x0A
$ABS_AUTOHIDE = 3                 # ABS_AUTOHIDE(1) | ABS_ALWAYSONTOP(2)
$ABS_NORMAL = 2

$OBS_EXE = 'C:\Program Files\obs-studio\bin\64bit\obs64.exe'
$OBS_DIR = 'C:\Program Files\obs-studio\bin\64bit'
$DOCK_EXE = 'C:\Program Files (x86)\Stream Dock AJAZZ Global\Stream Dock AJAZZ.exe'
$SB_EXE = "$env:USERPROFILE\Apps\Streamer.bot\Streamer.bot.exe"
$DSH_EXE = "$env:LOCALAPPDATA\Programs\DeepSeek Harness\DeepSeek Harness.exe"
$DASH_URL = 'http://127.0.0.1:7475/'
# TikTok LIVE Studio integration (see <repo>\tiktok\README.md)
$TIKTOK_DIR = Join-Path (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)) 'tiktok'
# LIVE Studio auto-updates itself into a new version folder (1.40.2 -> 1.41.2 ...),
# so resolve the newest installed version instead of pinning one.
$LS_DIR = 'C:\Program Files\TikTok LIVE Studio'
$LS_EXE = Get-ChildItem $LS_DIR -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^\d+(\.\d+)+$' } |
    Sort-Object { try { [version]$_.Name } catch { [version]'0.0' } } -Descending |
    ForEach-Object { Join-Path $_.FullName 'TikTok LIVE Studio.exe' } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $LS_EXE) { $LS_EXE = Join-Path $LS_DIR '1.41.2\TikTok LIVE Studio.exe' }
$lsPred = { param($p) $p.ProcessName -eq 'TikTok LIVE Studio' }
$CHAT_URL = 'http://127.0.0.1:7475/chatroom'

# ------------------------------------------------------------------- primitives
function Test-Port([string]$HostName = '127.0.0.1', [int]$Port, [int]$TimeoutMs = 250) {
    $c = [System.Net.Sockets.TcpClient]::new()
    try { return $c.ConnectAsync($HostName, $Port).Wait($TimeoutMs) } finally { $c.Dispose() }
}

function Get-AncestorPids {
    # Never close the process chain that is running this script -- if OBS or a
    # terminal or the harness spawned us, killing it would be self-destructive.
    $out = @()
    $cur = $PID
    for ($i = 0; $i -lt 10; $i++) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$cur" -ErrorAction SilentlyContinue
        if (-not $proc) { break }
        $parent = [int]$proc.ParentProcessId
        if ($parent -le 0 -or $parent -eq $cur) { break }
        $out += $parent
        $cur = $parent
    }
    return $out
}

function Get-DesktopListView {
    $pm = [W]::FindWindow('Progman', 'Program Manager')
    if ($pm -ne [IntPtr]::Zero) {
        $dv = [W]::FindWindowEx($pm, [IntPtr]::Zero, 'SHELLDLL_DefView', $null)
        if ($dv -ne [IntPtr]::Zero) {
            $lv = [W]::FindWindowEx($dv, [IntPtr]::Zero, 'SysListView32', 'FolderView')
            if ($lv -ne [IntPtr]::Zero) { return $lv }
        }
    }
    # 24H2+ may parent SHELLDLL_DefView under WorkerW -- enumerate, never assume.
    $worker = [IntPtr]::Zero
    do {
        $worker = [W]::FindWindowEx([IntPtr]::Zero, $worker, 'WorkerW', $null)
        if ($worker -ne [IntPtr]::Zero) {
            $dv = [W]::FindWindowEx($worker, [IntPtr]::Zero, 'SHELLDLL_DefView', $null)
            if ($dv -ne [IntPtr]::Zero) {
                $lv = [W]::FindWindowEx($dv, [IntPtr]::Zero, 'SysListView32', 'FolderView')
                if ($lv -ne [IntPtr]::Zero) { return $lv }
            }
        }
    } while ($worker -ne [IntPtr]::Zero)
    return [IntPtr]::Zero
}

function Set-TaskbarAutohide([bool]$On) {
    $abd = New-Object W+APPBARDATA
    $abd.cbSize = [Runtime.InteropServices.Marshal]::SizeOf([type]'W+APPBARDATA')
    $abd.hWnd = [W]::FindWindow('Shell_TrayWnd', $null)
    $abd.lParam = [IntPtr]($(if ($On) { $ABS_AUTOHIDE } else { $ABS_NORMAL }))
    if ($DryRun) { Write-Log "DRY   would ABM_SETSTATE -> $($abd.lParam)"; return }
    [void][W]::SHAppBarMessage([uint32]$ABM_SETSTATE, [ref]$abd)
    Start-Sleep -Milliseconds 250
}

function Set-DesktopIcons([bool]$Visible) {
    $lv = Get-DesktopListView
    if ($lv -eq [IntPtr]::Zero) { Warn 'desktop icon window not found'; return }
    if ($DryRun) { Write-Log "DRY   would ShowWindow icons -> visible=$Visible"; return }
    [void][W]::ShowWindow($lv, $(if ($Visible) { 5 } else { 0 }))
}

function Wait-WindowHandle {
    param(
        [scriptblock]$Predicate,       # param($proc) -> bool
        [int]$TimeoutSec = 45
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    do {
        foreach ($p in (Get-Process -ErrorAction SilentlyContinue)) {
            try { $p.Refresh() } catch { continue }
            if ($p.MainWindowHandle -eq [IntPtr]::Zero) { continue }
            if ($Predicate.Invoke($p)) { return $p.MainWindowHandle }
        }
        Start-Sleep -Milliseconds 300
    } while ((Get-Date) -lt $deadline)
    return [IntPtr]::Zero
}

function Get-VisibleRect([IntPtr]$Handle) {
    # DWM reports the frame the user actually sees; GetWindowRect includes the
    # invisible ~7px resize border, which is what makes tiled windows LOOK
    # overlapped even when the maths is right.
    $r = New-Object W+RECT
    $hr = [W]::DwmGetWindowAttribute($Handle, 9, [ref]$r, [Runtime.InteropServices.Marshal]::SizeOf($r))
    if ($hr -ne 0) { [void][W]::GetWindowRect($Handle, [ref]$r) }
    return $r
}

function Place-Window {
    param([IntPtr]$Handle, [int]$X, [int]$Y, [int]$W, [int]$H, [string]$Label)
    if ($Handle -eq [IntPtr]::Zero) { Warn "$Label : no window handle"; return }
    if ($DryRun) { Write-Log ("DRY   {0,-14} -> ({1},{2}) {3}x{4}" -f $Label, $X, $Y, $W, $H); return }

    [void][W]::ShowWindow($Handle, 9)          # SW_RESTORE: maximised windows ignore resize
    Start-Sleep -Milliseconds 150

    # Border compensation: grow the requested window rect so the VISIBLE rect
    # lands exactly on the target tile.
    $vis = Get-VisibleRect $Handle
    $win = New-Object W+RECT
    [void][W]::GetWindowRect($Handle, [ref]$win)
    $dl = $win.Left - $vis.Left
    $dt = $win.Top - $vis.Top
    $dr = $win.Right - $vis.Right
    $db = $win.Bottom - $vis.Bottom

    $tx = $X + $dl
    $ty = $Y + $dt
    $tw = $W + $dr - $dl
    $th = $H + $db - $dt

    for ($attempt = 1; $attempt -le 3; $attempt++) {
        [void][W]::SetWindowPos($Handle, [IntPtr]::Zero, $tx, $ty, $tw, $th, [uint32]$SWP_FLAGS)
        Start-Sleep -Milliseconds 300
        $v = Get-VisibleRect $Handle
        $dx = [Math]::Abs($v.Left - $X); $dy = [Math]::Abs($v.Top - $Y)
        $dw = [Math]::Abs(($v.Right - $v.Left) - $W); $dh = [Math]::Abs(($v.Bottom - $v.Top) - $H)
        if ($dx -le 2 -and $dy -le 2 -and $dw -le 2 -and $dh -le 2) {
            Write-Log ("OK    {0,-14} visible ({1},{2}) {3}x{4}  (frame +{5},+{6})" -f $Label, $X, $Y, $W, $H, $dl, $dt)
            return
        }
        if ($attempt -lt 3) { Start-Sleep -Milliseconds 250 }
    }
    Warn "$Label : PLACEMENT_FAILED visible=$($v.Left),$($v.Top) $($v.Right-$v.Left)x$($v.Bottom-$v.Top) want=$X,$Y ${W}x${H}"
}

function Start-IfNeeded {
    param([string]$Label, [string]$Exe, [string]$WorkDir, [string[]]$Arguments, [scriptblock]$Predicate)
    if (-not (Test-Path $Exe)) { Warn "$Label : exe not found ($Exe)"; return }
    $existing = Wait-WindowHandle -Predicate $Predicate -TimeoutSec 2
    if ($existing -ne [IntPtr]::Zero) { Write-Log "FOUND $Label already running"; return }
    if ($DryRun) { Write-Log "DRY   would launch $Label"; return }
    $params = @{ FilePath = $Exe }
    if ($WorkDir) { $params.WorkingDirectory = $WorkDir }
    if ($Arguments) { $params.ArgumentList = $Arguments }
    Start-Process @params | Out-Null
    Write-Log "START $Label"
}

function Get-BrowserExe {
    foreach ($c in @(
        @{ N = 'brave.exe';  P = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe' },
        @{ N = 'chrome.exe'; P = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe' },
        @{ N = 'msedge.exe'; P = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe' }
    )) {
        try { $v = (Get-ItemProperty $c.P -ErrorAction Stop).'(default)'; if ($v -and (Test-Path $v)) { return $v } } catch { }
    }
    return $null
}
$BrowserExe = Get-BrowserExe

# ---------------------------------------------------------------------- restore
if ($Restore) {
    Write-Log '=== RESTORE ==='
    $prior = $null
    if (Test-Path $StatePath) { try { $prior = Get-Content $StatePath -Raw | ConvertFrom-Json } catch { } }

    # default to a healthy normal state if we have no record
    $wantAutohide = $false
    $wantIcons = $true
    if ($prior) {
        if ($null -ne $prior.taskbar.autohideBefore) { $wantAutohide = [bool]$prior.taskbar.autohideBefore }
        if ($null -ne $prior.icons.wasVisible) { $wantIcons = [bool]$prior.icons.wasVisible }
    }
    Set-TaskbarAutohide (-not $wantAutohide)
    Set-TaskbarAutohide ($wantAutohide)     # settle to the recorded value
    Set-DesktopIcons $wantIcons

    # Tear down the TikTok overlay tunnel: the tunnel URL is public, so leaving it
    # running after a stream is not something to do by accident. LIVE Studio and
    # the overlay server are left alone -- only the public path is removed.
    if (-not $NoTikTok) {
        $stopped = @()
        foreach ($name in @('cloudflared')) {
            Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object {
                if ($DryRun) { Write-Log "DRY   would stop $name (pid $($_.Id))" }
                else { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue; $stopped += $name }
            }
        }
        # the shim is a python process; match it by command line
        Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine -like '*public_shim.py*' } |
            ForEach-Object {
                if ($DryRun) { Write-Log "DRY   would stop the overlay shim (pid $($_.ProcessId))" }
                else { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $stopped += 'shim' }
            }
        if ($stopped) { Write-Log ("tiktok tunnel torn down: " + ($stopped -join ', ')) }
        else { Write-Log 'tiktok tunnel: nothing running' }
    }
    if (-not $DryRun -and (Test-Path $StatePath)) { Remove-Item $StatePath -Force }
    Write-Log ("restored: autohide={0} iconsVisible={1}" -f $wantAutohide, $wantIcons)
    if ($script:Warnings.Count) { Write-Log ("warnings: " + ($script:Warnings -join '; ')) }
    return
}

# ------------------------------------------------------------------------ apply
Write-Log "=== STREAMER MODE ($Mode) ==="

# --- record prior state (write-ahead, so a crash is still recoverable)
$iconsLv = Get-DesktopListView
$iconsVisible = ($iconsLv -ne [IntPtr]::Zero) -and [W]::IsWindowVisible($iconsLv)

# Preserve the TRUE baseline across repeated runs. On a second run the desktop is
# already hidden, so naively recording "wasVisible = false" would make -Restore
# restore the machine to a hidden state instead of the original.
$priorBaseline = $null
if (Test-Path $StatePath) {
    try { $priorBaseline = Get-Content $StatePath -Raw | ConvertFrom-Json } catch { }
}
$baseIconsVisible = if ($priorBaseline -and $null -ne $priorBaseline.icons.wasVisible) {
    [bool]$priorBaseline.icons.wasVisible
} else { $iconsVisible }
$baseAutohide = if ($priorBaseline -and $null -ne $priorBaseline.taskbar.autohideBefore) {
    [bool]$priorBaseline.taskbar.autohideBefore
} else { $false }

$state = [ordered]@{
    sessionId   = [guid]::NewGuid().ToString()
    startedUtc  = (Get-Date).ToUniversalTime().ToString('o')
    mode        = $Mode
    icons       = @{ wasVisible = $baseIconsVisible }
    taskbar     = @{ autohideBefore = $baseAutohide; method = 'ABM_SETSTATE' }
    browser     = $BrowserExe
    warnings    = @()
}
if (-not $DryRun) { $state | ConvertTo-Json -Depth 6 | Set-Content $StatePath -Encoding utf8 }

# --- 1. taskbar auto-hide (global, instant, reversible)
if ($Mode -eq 'stream') {
    Set-TaskbarAutohide $true
} else {
    Write-Log 'dev mode: leaving taskbar alone'
}

# --- 2. serve the dashboard if it is not already up
if (-not (Test-Port -Port 7475)) {
    Write-Log 'dashboard server not listening - starting it'
    if (-not $DryRun) {
        $py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
        $srv = Join-Path (Split-Path -Parent $PSScriptRoot) 'overlay-server'
        if (Test-Path $py) {
            Start-Process -FilePath $py `
                -ArgumentList '-m', 'uvicorn', 'server:app', '--host', '127.0.0.1', '--port', '7475', '--log-level', 'warning' `
                -WorkingDirectory $srv -WindowStyle Hidden `
                -RedirectStandardOutput (Join-Path $StateDir 'uvicorn.out.log') `
                -RedirectStandardError  (Join-Path $StateDir 'uvicorn.err.log')
        }
        $deadline = (Get-Date).AddSeconds(30)
        while (-not (Test-Port -Port 7475) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 400 }
    }
    if (Test-Port -Port 7475) { Write-Log 'dashboard server up' } else { Warn 'dashboard server did not come up' }
} else {
    Write-Log 'dashboard server already listening'
}

# --- 2b. TikTok overlay pipeline (shim + tunnel + repoint LIVE Studio sources)
# LIVE Studio's Link sources need a public HTTPS URL, so the overlay server is
# fronted by the read-only shim and a cloudflared tunnel. The tunnel hostname
# changes every run, so the script also rewrites the URLs inside LIVE Studio.
# Failures here must never stop the OBS side of a stream from coming up.
if ($Mode -eq 'stream' -and -not $NoTikTok) {
    $prep = Join-Path $TIKTOK_DIR 'start-tiktok-overlays.ps1'
    if (Test-Path $prep) {
        if ($DryRun) {
            Write-Log "DRY   would run $prep (TikTok overlays: shim + tunnel + repoint)"
        } else {
            Write-Log 'TikTok overlays: starting shim + tunnel (detached) ...'
            # Run detached, never capture. The first version captured the child's
            # output synchronously ($out = & powershell ... 2>&1); launched from a
            # GUI parent with no console that pipe deadlocks and the whole stream
            # mode hangs here forever. Detached + log files = unblockable.
            try {
                Start-Process -FilePath 'powershell' `
                    -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $prep `
                    -WindowStyle Hidden `
                    -RedirectStandardOutput (Join-Path $StateDir 'tiktok-prep.out.log') `
                    -RedirectStandardError  (Join-Path $StateDir 'tiktok-prep.err.log')
                Write-Log 'TikTok overlay prep launched in the background'
            } catch {
                Warn "TikTok overlay prep failed to launch: $($_.Exception.Message)"
            }
        }
    } else {
        Warn "TikTok prep script missing: $prep"
    }
}

# --- 3. launch apps
$obsPred  = { param($p) $p.ProcessName -eq 'obs64' }
$dockPred = { param($p) $p.ProcessName -like 'Stream Dock AJAZZ*' }
$sbPred   = { param($p) $p.ProcessName -eq 'Streamer.bot' }
$dshPred  = { param($p) $p.ProcessName -eq 'DeepSeek Harness' }

Start-IfNeeded -Label 'OBS' -Exe $OBS_EXE -WorkDir $OBS_DIR `
    -Arguments @('--disable-shutdown-check', '--profile', 'Untitled', '--collection', 'DikGun') -Predicate $obsPred

# Command Center - the one-page dashboard on :7477. It is a console-less python
# process (no window to find), so it is deduped by its port instead of a
# predicate. Running from Streamer-Mode (elevated) also lets its TL keep-alive
# relaunch LIVE Studio without a UAC prompt.
$ccListening = Get-NetTCPConnection -LocalPort 7477 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $ccListening) {
    $ccPy = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (-not (Test-Path $ccPy)) { $ccPy = 'python' }
    if ($DryRun) { Write-Log 'DRY   would launch Command Center (http://127.0.0.1:7477/)' }
    else {
        $ccDir = Join-Path (Split-Path -Parent $PSScriptRoot) 'command-center'
        if (Test-Path (Join-Path $ccDir 'cc.py')) {
            Start-Process -FilePath $ccPy -ArgumentList 'cc.py' -WorkingDirectory $ccDir -WindowStyle Hidden | Out-Null
            Write-Log 'START Command Center (http://127.0.0.1:7477/)'
        } else { Warn 'Command Center: cc.py not found' }
    }
} else { Write-Log 'FOUND Command Center already running' }
Start-IfNeeded -Label 'Stream Dock' -Exe $DOCK_EXE -Predicate $dockPred

# browser tiles: separate profiles => separate processes => unambiguous handles
$browserJobs = @(
    @{ Key = 'dashboard'; Url = $DASH_URL; Profile = 'dashboard' }
    @{ Key = 'chat';      Url = $CHAT_URL; Profile = 'chat' }
)
foreach ($b in $browserJobs) {
    if (-not $BrowserExe) { Warn 'no Chromium browser found'; continue }
    $profileDir = Join-Path $StateDir ('browser\' + $b.Profile)
    $pred = {
        param($p)
        $p.ProcessName -in @('brave', 'chrome', 'msedge') -and $p.MainWindowTitle -notmatch 'DevTools'
    }
    $already = Get-CimInstance Win32_Process -Filter "Name='$([IO.Path]::GetFileName($BrowserExe))'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($profileDir) } |
        Select-Object -First 1
    if ($already) {
        Write-Log "FOUND $($b.Key) browser already running"
    } elseif ($DryRun) {
        Write-Log "DRY   would launch $($b.Key) browser ($($b.Url))"
    } else {
        Start-Process -FilePath $BrowserExe -ArgumentList @(
            "--user-data-dir=$profileDir", '--profile-directory=Default', "--app=$($b.Url)",
            '--no-first-run', '--no-default-browser-check',
            '--disable-features=Translate', '--disable-session-crashed-bubble'
        ) | Out-Null
        Write-Log "START $($b.Key) browser"
    }
}

if ($Mode -eq 'stream' -and -not $NoTikTok) {
    # TikTok LIVE Studio is the TikTok encoder AND has to be drivable by the
    # Command Center (scene switching, GO LIVE from the backend), so it must be
    # started with its debug port. Opening the plain exe gives a TL the dashboard
    # can see but not control - launch-debug.ps1 adds --remote-debugging-port.
    # Streamer-Mode already runs elevated, so the child inherits it (no UAC).
    if (Test-Path $LS_EXE) {
        $launchDebug = Join-Path $TIKTOK_DIR 'launch-debug.ps1'
        $lsProc = Get-Process -Name 'TikTok LIVE Studio' -ErrorAction SilentlyContinue | Select-Object -First 1
        $cdpUp = $false
        try { $null = Invoke-RestMethod 'http://127.0.0.1:9222/json/version' -TimeoutSec 2; $cdpUp = $true } catch { }
        if ($lsProc -and $cdpUp) {
            Write-Log 'FOUND TikTok LIVE Studio (debug port up)'
        } elseif ($lsProc) {
            if ($DryRun) { Write-Log 'DRY   would relaunch TikTok LIVE Studio with the debug port' }
            elseif (Test-Path $launchDebug) {
                Write-Log 'TikTok LIVE Studio running without CDP - relaunching for the Command Center'
                Start-Process -FilePath 'powershell' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File', "`"$launchDebug`"") -WindowStyle Hidden | Out-Null
            }
        } else {
            if ($DryRun) { Write-Log 'DRY   would launch TikTok LIVE Studio with the debug port' }
            elseif (Test-Path $launchDebug) {
                Start-Process -FilePath 'powershell' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File', "`"$launchDebug`"", '-NoRestart') -WindowStyle Hidden | Out-Null
                Write-Log 'START TikTok LIVE Studio (debug/CDP)'
            } else {
                Start-IfNeeded -Label 'TikTok LIVE Studio' -Exe $LS_EXE -Predicate $lsPred
            }
        }
    } else {
        Warn "TikTok LIVE Studio not found at $LS_EXE"
    }
}

if ($Mode -eq 'dev') {
    Start-IfNeeded -Label 'DeepSeek Harness' -Exe $DSH_EXE -Predicate $dshPred
}

# Streamer.bot runs in BOTH modes: it sources the follow/sub alerts, so leaving
# it closed in stream mode silently breaks them. It is launched here but only
# tiled in dev mode -- in stream mode its window is minimised instead.
Start-IfNeeded -Label 'Streamer.bot' -Exe $SB_EXE -Predicate $sbPred

# --- 4. tile
$obsH = Wait-WindowHandle -Predicate $obsPred -TimeoutSec 45
$dockH = Wait-WindowHandle -Predicate $dockPred -TimeoutSec 30
$lsH = [IntPtr]::Zero
if ($Mode -eq 'stream' -and -not $NoTikTok) {
    $lsH = Wait-WindowHandle -Predicate $lsPred -TimeoutSec 30
}

function Get-BrowserWindow([string]$profileLeaf) {
    # In a dry run we never launched it, so do not sit here waiting for one.
    if ($DryRun) { return [IntPtr]::Zero }
    $full = Join-Path $StateDir ('browser\' + $profileLeaf)
    $deadline = (Get-Date).AddSeconds(20)
    do {
        $proc = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine.Contains($full) -and $_.CommandLine -notmatch '--type=' } |
            Select-Object -First 1
        if ($proc) {
            $gp = Get-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue
            if ($gp) { $gp.Refresh(); if ($gp.MainWindowHandle -ne [IntPtr]::Zero) { return $gp.MainWindowHandle } }
        }
        Start-Sleep -Milliseconds 300
    } while ((Get-Date) -lt $deadline)
    return [IntPtr]::Zero
}

$dashH = Get-BrowserWindow 'dashboard'
$chatH = Get-BrowserWindow 'chat'
# A dry run never launches it, so do not sit waiting for a window that will not
# appear -- that added 30s of dead time to every dry run.
$sbH = if ($DryRun) { [IntPtr]::Zero } else { Wait-WindowHandle -Predicate $sbPred -TimeoutSec 30 }
$dshH = if ($Mode -eq 'dev' -and -not $DryRun) { Wait-WindowHandle -Predicate $dshPred -TimeoutSec 30 } else { [IntPtr]::Zero }

# Measured minimum window sizes on this machine (probe: request 300x300, read back).
# Tiles smaller than these are silently clamped by the app and then overlap.
#   OBS 1241x496 | Stream Dock 1202x832 | Streamer.bot 720x640
#   DeepSeek Harness 522x601 | Chromium app window 286x193
# Monitor geometry after the Dec-27 cable swap (verified in the console session).
$HISENSE = @{ X = 1920; Y = -193; W = 1920; H = 1080 }
$HP      = @{ X = 182;  Y = -900; W = 1600; H = 900 }
$ZOWIE   = @{ X = 0;    Y = 0;    W = 1920; H = 1080 }

$OBS_MIN_W = 1241
$DOCK_MIN_W = 1202
$DOCK_MIN_H = 832

# Tiling target is the HP now (1600x900) - the streaming tiles moved off the
# Hisense. OBS takes its minimum width on the left; the remaining 359px column
# holds dashboard over chat, split evenly down the 900px height.
$STREAM = $HP
Place-Window $obsH $STREAM.X $STREAM.Y $OBS_MIN_W $STREAM.H 'OBS'
$colX = $STREAM.X + $OBS_MIN_W          # 1423
$colW = $STREAM.W - $OBS_MIN_W          # 359
$half = [int]($STREAM.H / 2)            # 450
Place-Window $dashH $colX $STREAM.Y               $colW $half               'dashboard'
Place-Window $chatH $colX ($STREAM.Y + $half)     $colW ($STREAM.H - $half) 'chat'

# TikTok LIVE Studio is the TikTok encoder and nothing more in this workflow:
# our deck keys and the overlay server drive it. Minimise it so it never takes a
# slot in the layout (pass -ShowTikTok to keep it visible).
if ($lsH -ne [IntPtr]::Zero) {
    if ($DryRun) { Write-Log 'DRY   would minimise TikTok LIVE Studio' }
    elseif ($ShowTikTok) { Write-Log 'SHOW  TikTok LIVE Studio (kept visible)' }
    else { [void][W]::ShowWindow($lsH, 6); Write-Log 'MIN   TikTok LIVE Studio' }
}

# Stream Dock's 1202x832 floor makes it impossible to tile beside OBS, and it is
# a control surface rather than something you watch. Minimise it instead.
if ($dockH -ne [IntPtr]::Zero) {
    if ($DryRun) { Write-Log 'DRY   would minimise Stream Dock' }
    else { [void][W]::ShowWindow($dockH, 6); Write-Log 'MIN   stream dock' }
}

if ($Mode -eq 'dev') {
    # Dev tools go on the primary display; dev mode does not hide anything.
    Place-Window $sbH  $ZOWIE.X                $ZOWIE.Y 960 640 'Streamer.bot'
    Place-Window $dshH ($ZOWIE.X + 960)        $ZOWIE.Y 900 640 'DeepSeek Harness'
} elseif ($sbH -ne [IntPtr]::Zero) {
    # Stream mode: Streamer.bot is a background service, not something you
    # watch. Minimise so it cannot sit over the layout.
    if ($DryRun) { Write-Log 'DRY   would minimise Streamer.bot' }
    else { [void][W]::ShowWindow($sbH, 6); Write-Log 'MIN   Streamer.bot' }
}

# --- 4b. close everything that is not part of this mode
# Streamer mode should leave only the apps the layout actually uses. Anything
# else with a visible window is closed: graceful WM_CLOSE first, force after a
# grace period. Never touch the shell, or our own process ancestry.
$keepProcs = @('explorer','ShellExperienceHost','SearchHost','TextInputHost',
               'ApplicationFrameHost','StartMenuExperienceHost','LockApp',
               'dwm','RuntimeBroker','sihost','ctfmon',
               # Streamer.bot is a background service that sources the follow
               # alerts, not a window you look at. Killing it in stream mode
               # would silently break follow alerts. Remove this line if you
               # want it closed with everything else.
               'Streamer.bot')
if ($Mode -eq 'stream' -and -not $NoTikTok) {
    # TikTok LIVE Studio is the TikTok encoder and cloudflared carries its
    # overlays; closing either mid-setup leaves TikTok with a blank canvas or
    # dead Link sources.
    $keepProcs += @('TikTok LIVE Studio', 'cloudflared')
}

# Games are NEVER "foreign programs": entering stream mode must not close the
# game you have open. The static list covers the known library; the data file
# is appended by the launch scripts (Launch-EFT.ps1, Launch-Deadlock.ps1) and
# can be edited by hand for anything new. Names are Get-Process names (no .exe).
$GameKeepFile = Join-Path $StateDir 'game-keep.txt'
$keepGames = @(
    'EscapeFromTarkov', 'r5apex', 'project8', 'deadlock',
    'HuntGame', 'RainbowSix', 'HLL_Win64_Shipping', 'REPO',
    'TheFinals', 'Discovery', 'FortniteClient-Win64-Shipping'
)
if (Test-Path $GameKeepFile) {
    try {
        $keepGames += (Get-Content $GameKeepFile -ErrorAction Stop |
            Where-Object { $_ -and $_.Trim() } | ForEach-Object { $_.Trim() })
    } catch { }
}
$keepGames = @($keepGames | Select-Object -Unique)
$keepProcs += $keepGames
$keepHandles = @($obsH, $dashH, $chatH, $dockH) | Where-Object { $_ -ne [IntPtr]::Zero }
if ($Mode -eq 'dev') {
    $keepHandles += @($sbH, $dshH) | Where-Object { $_ -ne [IntPtr]::Zero }
}

$ancestors = @(Get-AncestorPids) + $PID

# The overlay server is a python process with no window, but it is usually a
# child of a shell -- and here it is a background job of DeepSeek Harness. When
# stream mode force-closed the harness, the job object took the server with it
# and every overlay went blank. Protecting only the server is not enough: its
# parent has to survive too.
#
# Matching is deliberately narrow. An earlier version matched any process whose
# command line merely CONTAINED 'uvicorn server:app', which swept in the shells
# and the harness by accident.
$servicePatterns = @(
    'uvicorn\s+server:app',
    'server\.py',
    'discord-bot[\\/]bot\.py',
    'public_shim\.py'
)
$servicePids = @()
try {
    foreach ($p in (Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) {
        if (-not $p.CommandLine) { continue }
        if ($p.Name -notmatch '^pythonw?\.exe$') { continue }
        foreach ($pat in $servicePatterns) {
            if ($p.CommandLine -match $pat) {
                $servicePids += [int]$p.ProcessId
                Write-Log "KEEP  $($p.Name) pid $($p.ProcessId)  (streaming service)"
                break
            }
        }
    }
} catch { }

# walk up from each service so its launcher is spared as well
foreach ($svcPid in $servicePids) {
    $cur = $svcPid
    for ($i = 0; $i -lt 8; $i++) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$cur" -ErrorAction SilentlyContinue
        if (-not $proc) { break }
        $parent = [int]$proc.ParentProcessId
        if ($parent -le 0 -or $parent -eq $cur) { break }
        if ($ancestors -notcontains $parent) {
            $ancestors += $parent
            $pp = Get-Process -Id $parent -ErrorAction SilentlyContinue
            if ($pp) { Write-Log "KEEP  $($pp.ProcessName) pid $parent  (ancestor of the overlay server)" }
        }
        $cur = $parent
    }
}

foreach ($b in @('dashboard', 'chat')) {
    $dir = Join-Path $StateDir ('browser\' + $b)
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains($dir) } |
        ForEach-Object { $ancestors += [int]$_.ProcessId }
}

$toClose = @()
foreach ($proc in (Get-Process -ErrorAction SilentlyContinue)) {
    try { $proc.Refresh() } catch { continue }
    $h = $proc.MainWindowHandle
    if ($h -eq [IntPtr]::Zero) { continue }
    if ($keepHandles -contains $h) { continue }
    if ($keepProcs -contains $proc.ProcessName) { continue }
    if ($ancestors -contains $proc.Id) { continue }
    if (-not $proc.MainWindowTitle) { continue }
    if (-not [W]::IsWindowVisible($h)) { continue }
    $toClose += $proc
}

if ($DryRun) {
    Write-Log ("DRY   would close {0} program(s)" -f $toClose.Count)
    $toClose | ForEach-Object { Write-Log ("        - {0}  ({1})" -f $_.ProcessName, $_.MainWindowTitle) }
} elseif ($toClose.Count -eq 0) {
    Write-Log 'no foreign programs to close'
} else {
    foreach ($proc in $toClose) {
        $name = $proc.ProcessName
        $title = $proc.MainWindowTitle
        $closed = $false
        try {
            [void]$proc.CloseMainWindow()
            $closed = $proc.WaitForExit(4000)
        } catch { }
        if ($closed) {
            Write-Log "CLOSE $name (graceful)  $title"
        } else {
            try { Stop-Process -Id $proc.Id -Force; Write-Log "CLOSE $name (forced)  $title" }
            catch { Warn "could not close $name" }
        }
    }
}

# --- 4b. stage the stream: OBS + LIVE Studio scenes, overlays, facecam -------
# Stream mode should leave the user one button away from going live. The
# Command Center does the staging (it owns the OBS/TL/tunnel knowledge); this
# script only waits for it and reports the checklist.
if ($Mode -eq 'stream' -and -not $DryRun) {
    $stageOk = $false
    for ($i = 0; $i -lt 15 -and -not $stageOk; $i++) {
        try {
            $null = Invoke-RestMethod -Uri 'http://127.0.0.1:7477/api/status' -TimeoutSec 3
            $stageOk = $true
        } catch { Start-Sleep -Seconds 2 }
    }
    if ($stageOk) {
        try {
            $body = @{ camera = $true; launch = $true } | ConvertTo-Json
            $stage = Invoke-RestMethod -Uri 'http://127.0.0.1:7477/api/streammode/start' -Method Post `
                -Body $body -ContentType 'application/json' -TimeoutSec 600
            foreach ($s in $stage.steps) {
                $tag = if ($s.ok) { 'OK  ' } else { 'FAIL' }
                Write-Log ("STAGE {0} {1}  {2}" -f $tag, $s.name, $s.detail)
            }
            if ($stage.ready) { Write-Log 'STREAM MODE staged: only GO LIVE remains' }
            else { Warn 'STREAM MODE staged with failures - check the STAGE lines above' }
        } catch { Warn ("stream staging failed: " + $_.Exception.Message) }
    } else {
        Warn 'Command Center did not answer - skipped the staging step'
    }
}

# --- 5. icons last (least important, most likely to be re-shown)
if ($Mode -eq 'stream') { Set-DesktopIcons $false }
else { Write-Log 'dev mode: leaving desktop icons alone' }

$state.warnings = @($script:Warnings)
if (-not $DryRun) { $state | ConvertTo-Json -Depth 6 | Set-Content $StatePath -Encoding utf8 }

Write-Log ("done. {0} warning(s). Restore with: -Restore" -f $script:Warnings.Count)
