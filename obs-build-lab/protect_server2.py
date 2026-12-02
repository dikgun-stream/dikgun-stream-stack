"""Make the keep rule precise, and protect the whole ancestry.

The first attempt matched any process whose command line merely contained
'uvicorn server:app', which caught the harness and the shells that spawned it.
That happened to protect the server but by accident, and it would also protect
anything else that merely mentions the string.

The server runs as a managed background job of DeepSeek Harness. Stream mode
force-closed the harness, the job object took the server with it, and every
overlay went blank. So the thing to protect is the server's whole ancestor chain,
not just its own process.

This rewrites the block to:
  * identify only python processes whose command line names our scripts
  * walk up their parent chain and protect that too
  * log exactly what was spared and why
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace",
    "streamer-mode", "Streamer-Mode.ps1")

s = io.open(P, encoding="utf-8").read()

start = s.index("$ancestors = @(Get-AncestorPids) + $PID")
end = s.index("foreach ($b in @('dashboard', 'chat')) {", start)

BLOCK = '''$ancestors = @(Get-AncestorPids) + $PID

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
    'uvicorn\\s+server:app',
    'server\\.py',
    'discord-bot[\\\\/]bot\\.py'
)
$servicePids = @()
try {
    foreach ($p in (Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) {
        if (-not $p.CommandLine) { continue }
        if ($p.Name -notmatch '^pythonw?\\.exe$') { continue }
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

'''

s = s[:start] + BLOCK + s[end:]
io.open(P, "w", encoding="utf-8", newline="\n").write(s)

print("keep block rewritten")
print("  narrow python match:", "pythonw?\\\\.exe$" in s or "pythonw?" in s)
print("  ancestry walk      :", "ancestor of the overlay server" in s)
