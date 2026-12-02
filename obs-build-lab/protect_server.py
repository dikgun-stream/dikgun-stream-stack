"""Stop stream mode from killing the overlay server and the Discord bot.

Streamer-Mode.ps1 closes "every foreign program with a visible window" so the
desktop stays clean. That is the intent, but it took the overlay server with it:
the server was launched from a terminal, the terminal got force-closed, and the
child python died with it. Every overlay, the dashboard and the clip player went
blank at once.

The existing keep-list matches ProcessName only, and both the server and the bot
are `python`, so name matching is both too broad (protects unrelated pythons)
and not specific enough. This adds a command-line keep-list, which identifies
exactly the two services.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace",
    "streamer-mode", "Streamer-Mode.ps1")

s = io.open(P, encoding="utf-8").read()
before = s

OLD = """$ancestors = @(Get-AncestorPids) + $PID
foreach ($b in @('dashboard', 'chat')) {"""

NEW = """$ancestors = @(Get-AncestorPids) + $PID

# The overlay server and the Discord bot are python.exe with no window, but they
# are frequently started FROM a terminal that this script will close. Killing the
# terminal takes them with it, which blanks every overlay at once. Protect them
# by command line: ProcessName alone would protect every unrelated python too.
$keepCmdlines = @(
    'uvicorn server:app',
    'server.py',
    'discord-bot\\\\bot.py',
    'bot.py'
)
try {
    foreach ($p in (Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) {
        if (-not $p.CommandLine) { continue }
        foreach ($pat in $keepCmdlines) {
            if ($p.CommandLine -like "*$pat*") {
                $ancestors += [int]$p.ProcessId
                Write-Log "KEEP  $($p.Name) pid $($p.ProcessId)  (matches '$pat')"
                break
            }
        }
    }
} catch { }

foreach ($b in @('dashboard', 'chat')) {"""

if OLD not in s:
    raise SystemExit("anchor not found - stream mode may have changed")

s = s.replace(OLD, NEW, 1)

if s == before:
    raise SystemExit("nothing changed")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched Streamer-Mode.ps1")
print("  keep-list added:", "keepCmdlines" in s)
