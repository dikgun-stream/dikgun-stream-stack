# DikGun Command Center

One page that runs the whole stream stack: **OBS · TikTok LIVE Studio · relay ·
tunnel · overlay server · deck**, with a single unified **GO LIVE** button.

```
python command-center\cc.py          ->  http://127.0.0.1:7477/
```

## What it manages

| Component | How | Controls |
|---|---|---|
| OBS | obs-websocket :4455 | scene switch, per-service streams, virtual camera |
| TikTok LIVE Studio | CDP :9222 (debug build) | relaunch/keep-alive, scene switch, **Go LIVE on TikTok** |
| mediamtx relay | API :9997 | start (via stack), live path list |
| cloudflared tunnel | process + state file | refresh (quick tunnels expire ~daily) |
| overlay server | :7475 | start via stack, health |
| shim | :7480 | start via stack, health |
| deck | process presence | status |

## GO LIVE panel

Services are **checkboxes**, each endpoint with the orientations it supports:

- **Twitch** — Horizontal / Vertical (started as the matching OBS RTMP output)
- **YouTube** — Horizontal / Vertical
- **TikTok** — vertical only, started by driving LIVE Studio's own UI over CDP
  (the app exposes no service method for going live; the dashboard clicks
  "Lets Go LIVE!" then "Go LIVE", same flow as the GUI)

The flow runs as background steps (`/api/golive/status` shows progress), so a
failed step (e.g. OBS down) marks that step red and the rest continue.

## API

```
GET  /api/status                 everything in one shot
POST /api/obs/scene              {name}
POST /api/obs/stream             {service:"Twitch"|"YouTube", start:true|false}
POST /api/obs/vcam               {on:true|false}
POST /api/tl/scene               {name}
POST /api/tl/relaunch            relaunch LIVE Studio with the debug port
POST /api/tl/golive/prepare      {title?}   open the pre-live panel
POST /api/tl/golive/start        click GO LIVE
POST /api/golive                 {obs_scene, tl_scene, title,
                                  twitch:{h,v}, youtube:{h,v}, tiktok:bool}
GET  /api/golive/status          step progress
POST /api/golive/stop-all        stop every active OBS RTMP output
POST /api/stack/start            overlay server + relay + shim + tunnel
POST /api/tunnel/refresh         new cloudflared quick tunnel
```

## Facecam on TikTok (OBS Virtual Camera)

OBS owns the physical webcam, so TL cannot open it. `tiktok\livestudio_camera_from_obs.py`
puts a TL camera source in each TikTok scene that points at **OBS Virtual Camera**
and clips the program's landscape camera rectangle into the portrait slot
(0,1297 1080x623). One camera consumer, no second OBS instance.

- Dashboard: TL card -> **Enable facecam** / **Remove facecam**; GO LIVE has a
  facecam checkbox that prepares the camera for the selected TikTok scene.
- Enable the OBS Virtual Camera first (OBS -> Start Virtual Camera); readiness
  warns if the scenes use the camera but the vcam is off.
- Each scene's clip matches THAT scene's landscape camera position, so the
  TikTok camera is only correct while OBS shows the same scene - use
  **Switch OBS+TL** rather than switching them independently.
- Scenes whose landscape camera is hidden (GAME_Tarkov, screen-only scenes)
  are skipped by design.
- The virtual camera device opens slowly: the tool re-applies the locked
  transform and verifies the slot until it renders (black first few seconds is
  normal).

## One-command acceptance check

    python tools\verify_stack.py          # full run (includes a camera screenshot)
    python tools\verify_stack.py --quick  # skip the screenshot

Checks the live stack, not mocks: Command Center + aggregated status, readiness
without blockers, the unified GO LIVE dry-run (polls the async runner and lists
every step), deck key handling, portrait clones carrying the camera, OBS virtual
camera + the facecam actually rendering in TL's preview, follow-OBS scene sync,
and the clip toolchain. Exit code 0 only when nothing failed. Last run: 16 pass,
0 fail, 4 info.

## Overlay hosting: the tunnel is required

MEASURED 2026-12-02: TikTok LIVE Studio does **not** load `http://127.0.0.1`
Link sources (portrait input-overlay region: 0.00% lit on localhost vs 4.23%
lit on the tunnel). Overlays must be served over public HTTPS:
`python tiktok\livestudio_repoint.py --apply --to-tunnel` after a tunnel
rotation, `--apply` to host-swap. The supervisor self-heals a dead tunnel and
readiness blocks when sources still point at localhost or at a dead tunnel.

## Notes

- `tl_keeper.py` owns LIVE Studio's lifecycle (launch-debug.ps1 needs UAC; the
  Command Center inherits elevation when started from Streamer-Mode).
- `golive.py` never clicks blind: every button is re-located by text on each
  call, so window sizes and UI language changes do not break the flow.
- OBS output names are resolved by alias (`Twitch`, `YouTube`, `YouTube V`, ...)
  with a contains-fallback; unknown endpoints surface as a red step, not silence.
- The mediamtx binary lives at `tiktok/tools/mediamtx/` (not committed; fetch a
  release from github.com/bluenviron/mediamtx and drop it there).

## Going live for real (the one manual step)

Everything up to the last click is verified end to end (dry-run, virtual cam,
scene switches, filters, deck presses). The single remaining acceptance test is
firing a REAL GO LIVE, which starts your actual broadcasts - do it from the
desk:

1. Open http://127.0.0.1:7477/
2. GO LIVE card: tick the services + orientations you want, pick scenes/title
3. Click the GO LIVE button - watch the step list go green (OBS scene ->
   Twitch H -> YouTube H -> YouTube V -> TikTok scene -> TikTok pre-live panel
   -> GO LIVE)
4. Confirm on TikTok (LIVE Studio may show one final confirm dialog) and that
   Twitch/YouTube are live in OBS.
5. To end: STOP EVERYTHING (stops OBS RTMP outputs); TikTok end-live happens
   in LIVE Studio itself.

Notes:
- Twitch = OBS main stream (simple output). YouTube H/V ride it via the Aitum
  plugins - enable those outputs in their panels first; the dashboard reports
  their state.
- TikTok saturation is a MULTIPLIER (1.0 = unchanged) and gamma is 0-5; OBS
  colour filter uses gamma 0-1. The Picture/Gamma card exposes both scales.

