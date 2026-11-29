# Stream Dock (AJAZZ) — zero-script layout

Every key uses the dock's **built-in** actions. There are no `.bat`, `.ps1`,
`.exe` or `.lnk` launchers on the deck anymore, which is exactly what stops
Windows from showing the "Open File - Security Warning" prompt.

## How it works

- **Built-in Hotkey action** sends `Ctrl+Alt+Shift+F1..F12` (page 1) and
  `Ctrl+Alt+Shift+1..2` (page 2 extras).
- The overlay server's input watcher already polls F1-F12, digits and the
  modifier keys for the input overlay (GetAsyncKeyState polling - deliberately
  no keyboard hooks, anti-cheat safe), so the same poller detects the combos.
- `server.py::_deck_run` then performs the exact actions the old Deck-Action.ps1
  called: same endpoints, same bodies. Streamer-Mode invocations are spawned
  detached with DEVNULL handles (the pattern that avoids the old pipe deadlock).

## Key map

| Key (Ctrl+Alt+Shift+) | Action                          |
|-----------------------|---------------------------------|
| F1                    | GO LIVE (prep + TikTok arm)     |
| F2                    | STOP everything                 |
| F3                    | PREP pipeline                   |
| F4                    | STREAM MODE                     |
| F5                    | PANIC                           |
| F6                    | MIC toggle                      |
| F7                    | HINT reveal                     |
| F8                    | DASH (dashboard app window)     |
| F9                    | CHAT (chatroom app window)      |
| F10                   | TIKTOK arm                      |
| F11                   | TIKTOK GO                       |
| F12                   | TIKTOK STOP                     |
| 1                     | DEV MODE                        |
| 2                     | RESTORE                         |

Page 2 keeps the built-in hotkey scene switches (F13-F21 in OBS), and the OBS
plugin keys (LIVE/REC/CLIP/VCAM/NEXT/PREV/STATS) are StreamDock's OBS plugin
actions.

## Rebuilding the profile

Close the Stream Dock AJAZZ app first (it overwrites the manifests on exit),
then:

```
python obs-build\build_streamdeck_profile.py
```

Reopen the app. The profile GUID is fixed, so no re-registration is needed.

The deck only sends key combos; if a button does nothing, check that the overlay
server (port 7475) is running - it is the bridge.
