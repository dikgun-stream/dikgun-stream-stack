#!/usr/bin/env python3
"""Stage a TikTok portrait scene in LIVE Studio from the OBS program.

TikTok rejects relayed video ("non-allowed content"), so LIVE Studio has to
compose the portrait canvas itself: game capture + facecam + overlays. This tool
does that against the LIVE scene, using only the app's own service API.

Measured recipe for TikTok LIVE Studio 1.41.2 (2026-12-03):

  * game capture needs the TL-shaped payload: captureMethod "custom",
    windowClass/exe/handle/pid of the game window, captureType "Texture".
    (A capture without `handle`/`pid` adds fine but renders nothing.)
  * addSource normalises the descriptor: clip is interpreted in the source's
    native pixels when transform.size equals the native size; the scale is
    derived from the clip width. So bake the geometry into the ADD descriptor -
    updateSourceTransform() on a game source is accepted but silently resets.
  * a camera source (OBS Virtual Camera, minimal payload) needs the device
    warm-up: re-apply its transform a few times until the slot renders.
  * TL can turn its own preview off ("LIVE preview ... turned off"), which makes
    the whole canvas look black - this tool turns it back on.

Layout (1080x1920 canvas): game band fills the top 1300px, facecam sits in the
bottom 1080x607 strip, overlays are full-frame browser sources on the live
tunnel.

    python livestudio_stage_scene.py --scene GAME_Tarkov --game EscapeFromTarkov.exe
    python livestudio_stage_scene.py --scene GAME_Tarkov --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "overlay-server"))

import lsclient as ls  # noqa: E402

S = ls.SERVICE
PW, PH = 387, 688          # TL preview attribute space measured in studio view
CANVAS_W, CANVAS_H = 1080, 1920
# addSource() divides the descriptor transform by (PW / CANVAS_W): pass canvas-space
# numbers and they must be pre-multiplied by this factor to land where intended.
DESC_FACTOR = CANVAS_W / PW
GAME_BAND_H = 1300          # same split as the OBS vertical canvas
STORE = Path(os.environ["APPDATA"]) / "TikTok LIVE Studio" / "TTStore" / "services.json"
STATE_FILE = HERE / "tiktok-overlays.json"

GAMES = {
    "EscapeFromTarkov.exe": "GAME_Tarkov",
    "Deadlock.exe": "GAME_Deadlock",
    "r5apex.exe": "GAME_Apex",
}


def eval_js(js: str, timeout: float = 30.0):
    r = ls.run(js, timeout)
    v = r.get("value")
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def snapshot() -> list[dict]:
    v = eval_js(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
                f"return JSON.stringify(s.map(x => ({{id:x.id, n:x.name, t:x.type, clip:x.clip,"
                f" tf:x.transform, u:(x.payload||{{}}).url||null, p:x.payload}})));")
    return v if isinstance(v, list) else []


def remove_source(sid: str, track: int = 0) -> None:
    ls.run(f"try{{ await {S}.source.removeSource({json.dumps(sid)}, {track}); return 'ok'; }}"
           f"catch(e){{ return String(e); }}")


def add_source(desc: dict) -> str | None:
    v = eval_js(f"const d={json.dumps(desc)}; try{{ const x = await {S}.source.addSource(d, "
                f"{{recordHistory:false}}); return JSON.stringify(x); }}"
                f"catch(e){{ return JSON.stringify({{err: String(e).slice(0,140)}}); }}")
    if isinstance(v, dict) and v.get("result"):
        return v.get("id")
    print(f"    add failed: {json.dumps(v)[:160]}")
    return None


def tunnel_base() -> tuple[str, str]:
    """Current public tunnel url + token (from the CC state file)."""
    try:
        st = json.loads(STATE_FILE.read_text(encoding="utf-8-sig"))
        base = str(st.get("url") or "").rstrip("/")
        token = str(st.get("token") or "")
        if base and token:
            return base, token
    except Exception:  # noqa: BLE001
        pass
    return "", ""


def ensure_preview_on() -> bool:
    """TL's own preview toggle makes the canvas look black when off."""
    try:
        import golive as gl
    except Exception:  # noqa: BLE001
        return False
    txt = str(eval_js("(() => (document.body.innerText||'').slice(0,4000))()") or "")
    if "preview and volume level display turned off" not in txt:
        return True
    btns = [b for b in gl.find_text("Turn on", contains=False, max_w=400)
            if str(b.get("tag", "")).upper() == "BUTTON"]
    if not btns:
        return False
    gl.click(btns[0]["x"], btns[0]["y"])
    time.sleep(3)
    return True


def game_window(exe: str) -> dict | None:
    """The live game window from LIVE Studio's own capturable-window list."""
    v = eval_js(f"try{{ const g = await {S}.source.enumGames(); return JSON.stringify(g); }}"
                f"catch(e){{ return '[]'; }}")
    rows = v if isinstance(v, list) else []
    for g in rows:
        if str(g.get("EXE", "")).lower() == exe.lower():
            return g
    return None


def obs_camera_rect() -> dict | None:
    """The camera's displayed rect inside the OBS program."""
    try:
        import obs_client
        import server as obs_server
    except Exception:  # noqa: BLE001
        return None

    async def run():
        c = obs_client.OBSClient("ws://127.0.0.1:4455", password=obs_server.obs_password())
        task = asyncio.create_task(c.run())
        for _ in range(25):
            await asyncio.sleep(0.2)
            if c.connected:
                break
        if not c.connected:
            task.cancel()
            return None
        scene = (await c.request("GetCurrentProgramScene")).get("currentProgramSceneName")
        items = await c.request("GetSceneItemList", {"sceneName": scene})
        out = None
        for it in items.get("sceneItems", []):
            if "cam" not in str(it.get("sourceName", "")).lower():
                continue
            tr = (await c.request("GetSceneItemTransform", {"sceneName": scene,
                                                            "sceneItemId": it.get("sceneItemId")})
                  ).get("sceneItemTransform") or {}
            if not it.get("sceneItemEnabled"):
                out = None
                break
            w = float(tr.get("width") or 0)
            h = float(tr.get("height") or 0)
            sx = float(tr.get("scaleX") or 1)
            sy = float(tr.get("scaleY") or 1)
            if tr.get("boundsType") not in (None, "OBS_BOUNDS_NONE"):
                w = float(tr.get("boundsWidth") or w)
                h = float(tr.get("boundsHeight") or h)
                sx = sy = 1.0
            out = {"x": float(tr.get("positionX") or 0), "y": float(tr.get("positionY") or 0),
                   "w": w * sx, "h": h * sy}
            break
        task.cancel()
        return out

    return asyncio.run(run())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="GAME_Tarkov")
    ap.add_argument("--game", default="EscapeFromTarkov.exe")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    win = game_window(args.game)
    if not win:
        print(f"  {args.game} is not in LIVE Studio's capturable list - is the game running?")
        return 2
    print(f"  game window: {win.get('TITLE')} pid={win.get('PID')} class={win.get('CLASS')} "
          f"{win.get('CX')}x{win.get('CY')}")
    cam = obs_camera_rect()
    print(f"  OBS camera rect: {cam}")
    base, token = tunnel_base()
    print(f"  tunnel: {base or '(none)'}")

    srcs = snapshot()
    print(f"  scene sources before: {[x['n'] for x in srcs]}")
    if args.dry_run:
        return 0

    # NEVER rebuild a scene that already has a working capture: the user's own
    # arrangement (restored from backup) must survive a STREAM MODE press. A
    # "working" game source is one with the TL Texture payload.
    working = [x for x in srcs
               if x["t"] == "game" and str((x.get("p") or {}).get("captureType")) == "Texture"]
    if working:
        print(f"  already staged ({working[0]['n']}) - leaving the scene untouched")
        fixed = 0
        for x in srcs:
            if x["t"] != "browser" or not base or not token:
                continue
            url = str(x.get("u") or "")
            if "/o/" not in url:
                continue
            page = url.split("/o/", 1)[1].split("/", 1)[-1]
            new = f"{base}/o/{token}/{page}"
            if new == url:
                continue
            q = dict(x.get("p") or {})
            q["url"] = new
            js = ("try{ const r = await " + S + ".source.updateSource(" + json.dumps(x["id"]) +
                  ", {payload: " + json.dumps(q) + "}); return JSON.stringify(r); }"
                  "catch(e){ return '{\"result\":false}'; }")
            v = eval_js(js)
            if isinstance(v, dict) and v.get("result"):
                fixed += 1
        print(f"  overlay hosts refreshed: {fixed}")
        print("  preview on:", ensure_preview_on())
        return 0

    # ---- overlays: fix their host in place (keep the pages loaded) ----------
    for x in srcs:
        if x["t"] != "browser":
            continue
        url = str(x.get("u") or "")
        if "/feed" in url or "feed" in str(x["n"]).lower():
            remove_source(x["id"], 0)
            print(f"  removed feed source {x['n']}")
            continue
        if not base or not token:
            continue
        page = url.split("/o/", 1)[-1]
        page = page.split("/", 1)[1] if "/" in page else page
        new = f"{base}/o/{token}/{page}"
        if new != url:
            p = dict(x.get("p") or {})
            p["url"] = new
            js = ("try{ const r = await " + S + ".source.updateSource(" + json.dumps(x["id"]) +
                  ", {payload: " + json.dumps(p) + "}); return JSON.stringify(r); }"
                  "catch(e){ return '{\"result\":false}'; }")
            v = eval_js(js)
            print(f"  overlay {x['n']}: url fixed ({'ok' if isinstance(v, dict) and v.get('result') else 'refused'})")

    # ---- game capture ------------------------------------------------------
    for x in srcs:
        if x["t"] == "game" or "capture" in str(x["n"]).lower():
            remove_source(x["id"], 0)
    # portrait band: crop the 1920 frame to the 1080x1300 aspect, fill 1080x1300
    crop_w = round(1080 * (1080 / GAME_BAND_H))          # 897 px wide slice
    crop_lr = round((1920 - crop_w) / 2)                  # centred
    scale = CANVAS_W / crop_w          # canvas units: fill the portrait width
    tf = {"translateX": -crop_lr * scale * DESC_FACTOR, "translateY": 0, "rotateAngle": 0,
          "scaleX": scale * DESC_FACTOR, "scaleY": scale * DESC_FACTOR,
          "flipH": False, "flipV": False,
          "size": {"cx": 1920, "cy": 1080}, "preview_cx": PW, "preview_cy": PH}
    clip = {"x": crop_lr, "y": 0, "z": 1920 - crop_lr - crop_w, "w": 0}
    payload = {"captureMethod": "custom", "windowClass": win.get("CLASS"),
               "exe": win.get("EXE"), "handle": win.get("WINDOW"), "pid": win.get("PID"),
               "cx": 0, "cy": 0, "cpuFocus": False, "cursor": False, "fpsLimit": True,
               "enableCompatiable": False, "errorReportTime": 5,
               "gamecaptureImplVersion": 2, "captureType": "Texture"}
    gid = add_source({"name": "DSH Game", "type": "game", "track": 0, "payload": payload,
                      "transform": tf, "clip": clip, "visible": True})
    print(f"  game capture: {'ok' if gid else 'FAILED'} (crop {crop_w}px, scale {scale:.3f})")

    # ---- facecam -----------------------------------------------------------
    if cam and cam.get("w", 0) > 1:
        for x in snapshot():
            if x["t"] == "camera":
                remove_source(x["id"], 0)
        cx0, cy0 = round(cam["x"]), round(cam["y"])
        cw, ch = round(cam["w"]), round(cam["h"])
        cscale = CANVAS_W / cw
        ty = (CANVAS_H - ch * cscale) - cy0 * cscale      # bottom-aligned
        ctf = {"translateX": -cx0 * cscale * DESC_FACTOR, "translateY": ty * DESC_FACTOR,
               "rotateAngle": 0, "scaleX": cscale * DESC_FACTOR, "scaleY": cscale * DESC_FACTOR,
               "flipH": False, "flipV": False,
               "size": {"cx": 1920, "cy": 1080}, "preview_cx": PW, "preview_cy": PH}
        cclip = {"x": cx0, "y": cy0, "z": 1920 - cx0 - cw, "w": 1080 - cy0 - ch}
        # The virtual-camera device opens late. NEVER touch the transform to
        # warm it up: updateSourceTransform() on a camera source is accepted and
        # then silently RESETS its clip (measured: clip 1416,24,24,786 -> 0,0,0,0,
        # scale 0.81 -> 1), which makes the camera cover the whole canvas with the
        # OBS program - that is why TL looked like a full-screen inventory.
        # Re-ADD the source instead; the descriptor geometry sticks.
        cid = None
        for attempt in range(3):
            for x in snapshot():
                if x["t"] == "camera":
                    remove_source(x["id"], 0)
            cid = add_source({"name": "DSH OBS Cam", "type": "camera", "track": 0,
                              "payload": {"deviceId": "OBS Virtual Camera",
                                          "name": "OBS Virtual Camera",
                                          "width": 1920, "height": 1080, "format": 3, "rate": 60},
                              "transform": ctf, "clip": cclip, "visible": True})
            if not cid:
                break
            # give the device time to open, then verify the geometry survived
            for _ in range(4):
                time.sleep(2.0)
                cur = next((x for x in snapshot() if x["t"] == "camera"), None)
                if cur and (cur.get("clip") or {}).get("x", 0) > 0:
                    break
        cur = next((x for x in snapshot() if x["t"] == "camera"), None)
        kept = bool(cur and (cur.get("clip") or {}).get("x", 0) > 0)
        print(f"  facecam: {'ok' if cid and kept else 'FAILED'} (clip {cw}x{ch}, geometry kept={kept})")
    else:
        print("  facecam: no visible camera in the OBS program")

    # ---- preview + report --------------------------------------------------
    print("  preview on:", ensure_preview_on())
    time.sleep(2)
    after = snapshot()
    print(f"  scene sources after: {[x['n'] for x in after]}")
    game = next((x for x in after if x["t"] == "game"), None)
    cam_src = next((x for x in after if x["t"] == "camera"), None)
    print(f"  game clip={json.dumps(game.get('clip')) if game else None} "
          f"scale={round((game or {}).get('tf', {}).get('scaleX', 0), 3)}")
    print(f"  camera clip={json.dumps(cam_src.get('clip')) if cam_src else None}")
    return 0 if game else 1


if __name__ == "__main__":
    raise SystemExit(main())
