# Squad Stream Wall

One-button Discord stream wall for playing Tarkov with the squad.

Press **SQUAD** (AKP153E slot 5,2) or run `wall`:

1. **Starts your Go Live stream** if you are not streaming (Share Your Screen →
   **EscapeFromTarkov** card → **Go Live**).
2. **Pops out every friend's stream** into its own live window (stream tile
   Options → **Pop Out Stream**), skipping your own stream.
3. **Tiles the windows** in a 16:9 grid on the wall monitor (Hisense by default).
4. **Mutes the popped-out streams' media**, leaving voice chat untouched.
5. `watch` keeps re-syncing while people join/leave/start/stop streaming.

The live UI was calibrated against Discord 1.0.9270 on 2026-11-29: call view
detection, stream tiles (`Call tile, stream, <user>`), the "Pop Out Stream" menu
item, per-stream popout windows titled `<user>'s Stream`, the Go Live app picker
(`Share Screen EscapeFromTarkov`), and Win32 window tiling were all verified by
hand in a real call with two live Tarkov streams.

## Status / what still needs one check

- Popouts + tiling: verified live (both streams opened as live 1280x720 windows
  and tiled side by side).
- Own-stream auto-start: the Go Live modal and the EscapeFromTarkov card are
  verified; the final "Go Live" click is wired but was not exercised because the
  squad's streams ended before the one-button test.
- Mute: popout `<video>` elements are muted and the tool forces muted/volume=0;
  if Discord still makes stream audio audible it is mixed through the voice
  engine (this build exposes no separate stream-volume slider), in which case
  tell me and we'll add a different lever.
- The SQUAD key only appears after restarting Stream Dock (tray → Exit → start).

## Install (already done on this machine)

```powershell
powershell -File launch-discord-debug.ps1      # Discord with the debug port
powershell -File install-autostart.ps1         # keep it that way; -Restore undoes
powershell -File deck\build-launcher.ps1
powershell -File install-deck-button.ps1       # -Remove takes it off
```

## Usage

```powershell
python wall.py status     # in voice? call view? who is streaming? popouts?
python wall.py wall       # one shot: start own stream + wall
python wall.py wall --no-start-stream
python wall.py watch      # keep it in sync (this is what the deck key runs)
python wall.py stop       # return popouts + stop the watcher
python multistream.py calibrate   # deep DOM dump for debugging selectors
```

Logs: `%LOCALAPPDATA%\SquadStream\squad.log`. Config:
`%LOCALAPPDATA%\SquadStream\config.json` (see `config.example.json`).

## How it works

- `wall.py` drives Discord's real UI through CDP: opens the call view by clicking
  the Voice Connected panel, reads stream tiles and your own tile (avatar id from
  the account panel), pops out streams through their tile menu, and injects
  mute into each popout.
- `win32.py` enumerates the frameless popout windows by title (`<user>'s Stream`)
  and places them with DWM visible-frame compensation.
- `cdp.py` is the DevTools client (same pattern as `rev/livestudio/lsclient.py`).
- `multistream.py` and `probe_*.py` / `scratch/` / `research/` are the
  reverse-engineering workbench used to find all of this; not needed at runtime.

## Notes

- The debug port lets any local process drive Discord. Loopback only; revert with
  `install-autostart.ps1 -Restore` and restart Discord without the flag.
- Discord updates can rewrite its Run entry; re-run `install-autostart.ps1` if
  `wall.py status` says CDP is unreachable.


## Gamma match for the Discord stream (2026-12-29)

RivaTuner's Night / Gamma 1 / Gamma 2 profiles are a GPU gamma ramp on the
BenQ — a capture never sees them, and Discord has no colour filter of its own.
So the SQUAD flow routes Go Live through OBS's filtered Program output:

1. `gamma_match.py` reads the primary display's gamma ramp and recognises the
   active RivaTuner preset (Night / Gamma 1 / Gamma 2).
2. It starts OBS (if needed, `--profile Untitled --collection DikGun`), sets
   the `RT Gamma` color_filter_v2 filter on every game_capture source to the
   screen-match values (the same table DikGun Studio's Display tab uses:
   Night γ .55 / c .04 / s .08 · Gamma 1 γ .35 / c .06 / s .10 · Gamma 2
   γ .42 / c .05 / s .09), and opens a windowed Program projector via
   obs-websocket `OpenVideoMixProjector` (monitorIndex -1).
3. The SquadWall plugin's Go Live picker (`streamMatch`, default "Projector")
   picks the `Projector - Program` window instead of the raw game window, so
   the Discord stream shows the gamma-corrected game (the program scene is
   GAME_Tarkov with only the game capture enabled — no camera/overlays).
4. The helper keeps the filter in sync on each resync (preset changes are
   picked up) and closes the projector when the wall stops.
   OBS is left running (its main window is sent to the back).

Files: `gamma_match.py` (new), `squad_helper.py` (prepare on SQUAD start,
sync on resync, close on stop), `vencord-plugin/squadWall/index.tsx` (the
`streamMatch` preference — deployed to %APPDATA%\Vencord\dist).

CLI: `python gamma_match.py status | prepare | sync | close`.
