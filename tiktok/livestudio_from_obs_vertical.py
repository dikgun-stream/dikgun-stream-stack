#!/usr/bin/env python3
"""Translate an OBS vertical canvas scene (V_<scene>) into the LIVE Studio scene.

The user's source of truth is the OBS Aitum vertical canvas (1080x1920): game
capture at (0,0) 1080x1300 with a 420px crop, facecam at (0,1297) 1080x623,
overlays full-frame, key overlay at (0,1300) 514x372. This reads those values
from OBS's own scene collection and rebuilds the matching LIVE Studio sources.

Conversion (measured on TL 1.41.2):
    K = preview_attr / canvas = 387/1080 = 688/1920 = 0.35833
    scale_x = (bounds_w * K) / crop_w          crop_w = native_w - crop_l - crop_r
    scale_y = (bounds_h * K) / crop_h
    translate_x = pos_x * K - crop_l * scale_x
    translate_y = pos_y * K - crop_t * scale_y
    transform.size = the source's native size

Notes:
  * TL sees OBS's *program* through OBS Virtual Camera, so the facecam source is
    the program clipped to the landscape camera rect (read live from OBS), not
    the physical webcam (OBS owns it).
  * browser sources are placed on the live tunnel (public HTTPS - TL cannot load
    127.0.0.1 links).
  * the camera device opens late; the source is re-added/nudged until it renders.

    python livestudio_from_obs_vertical.py --scene GAME_Tarkov --vertical V_GAME_Tarkov --apply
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
PW, PH = 387, 688
CANVAS = (1080, 1920)
K = PW / CANVAS[0]          # 0.35833 - equal to PH/CANVAS[1]

OBS_COLLECTION = Path(os.environ["APPDATA"]) / "obs-studio" / "basic" / "scenes" / "DikGun.json"
TUNNEL_STATE = HERE / "tiktok-overlays.json"
STORE = Path(os.environ["APPDATA"]) / "TikTok LIVE Studio" / "TTStore" / "services.json"


def eval_js(js: str, timeout: float = 60.0):
    r = ls.run(js, timeout)
    v = r.get("value")
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def get(obj, *keys, default=None):
    for k in keys:
        if not isinstance(obj, dict):
            return default
        obj = obj.get(k)
    return default if obj is None else obj


def read_obs_vertical(vertical_scene: str) -> list[dict]:
    """Items of the OBS vertical scene, in draw order (bottom first as OBS lists)."""
    d = json.loads(OBS_COLLECTION.read_text(encoding="utf-8-sig"))
    by_uuid = {s.get("uuid"): s for s in d.get("sources", [])}
    out = []
    for sc in d.get("sources", []):
        if sc.get("id") != "scene" or str(sc.get("name")) != vertical_scene:
            continue
        for it in sc["settings"].get("items", []):
            src = by_uuid.get(it.get("source_uuid")) or {}
            out.append({"item": it, "source": src, "kind": src.get("id"),
                        "name": it.get("name"), "settings": src.get("settings") or {}})
    return out


def obs_camera_rect(program_scene: str) -> dict | None:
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
        scene = (await c.request("GetCurrentProgramScene")).get("currentProgramSceneName") or program_scene
        items = await c.request("GetSceneItemList", {"sceneName": scene})
        out = None
        for it in items.get("sceneItems", []):
            if "cam" not in str(it.get("sourceName", "")).lower():
                continue
            tr = (await c.request("GetSceneItemTransform", {"sceneName": scene,
                                                            "sceneItemId": it.get("sceneItemId")})
                  ).get("sceneItemTransform") or {}
            if not it.get("sceneItemEnabled"):
                out = "HIDDEN"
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


def tunnel() -> tuple[str, str]:
    try:
        st = json.loads(TUNNEL_STATE.read_text(encoding="utf-8-sig"))
        return str(st.get("url") or "").rstrip("/"), str(st.get("token") or "")
    except Exception:  # noqa: BLE001
        return "", ""


def page_url(obs_url: str, base: str, token: str) -> str:
    """http://127.0.0.1:7475/overlay/<page>?<q> -> <base>/o/<token>/<page>?<q>"""
    tail = obs_url.split("/overlay/", 1)[-1]
    page, _, query = tail.partition("?")
    query = "&".join(p for p in query.split("&") if p and not p.startswith(("cb=", "v=")))
    url = f"{base}/o/{token}/{page}"
    return url + (f"?{query}" if query else "")


def geom(pos: tuple[float, float], size: tuple[float, float],
         native: tuple[float, float], crop: tuple[int, int, int, int]) -> dict:
    """OBS item -> TL transform/clip in TL's preview space."""
    l, t, r, b = crop
    cw = max(1.0, native[0] - l - r)
    ch = max(1.0, native[1] - t - b)
    sx = (size[0] * K) / cw
    sy = (size[1] * K) / ch
    tf = {"translateX": pos[0] * K - l * sx, "translateY": pos[1] * K - t * sy,
          "rotateAngle": 0, "scaleX": sx, "scaleY": sy,
          "flipH": False, "flipV": False,
          "size": {"cx": native[0], "cy": native[1]},
          "preview_cx": PW, "preview_cy": PH}
    clip = {"x": l, "y": t, "z": r, "w": b}
    return {"transform": tf, "clip": clip, "scale": (round(sx, 4), round(sy, 4))}


def snapshot() -> list[dict]:
    v = eval_js(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
                f"return JSON.stringify(s.map(x => ({{id:x.id, n:x.name, t:x.type}})));")
    return v if isinstance(v, list) else []


def remove(sid: str, track: int = 0) -> None:
    ls.run(f"try{{ await {S}.source.removeSource({json.dumps(sid)}, {track}); return 'ok'; }}"
           f"catch(e){{ return String(e); }}")


def add(desc: dict) -> str | None:
    v = eval_js(f"const d={json.dumps(desc)}; try{{ const x = await {S}.source.addSource(d, "
                f"{{recordHistory:false}}); return JSON.stringify(x); }}"
                f"catch(e){{ return JSON.stringify({{err: String(e).slice(0,140)}}); }}")
    if isinstance(v, dict) and v.get("result"):
        return v.get("id")
    print(f"    add failed: {json.dumps(v)[:150]}")
    return None


def switch_scene(scene_name: str) -> bool:
    try:
        scenes = json.loads(STORE.read_text(encoding="utf-8-sig"))["SourceService"]["state"]["scenes"]
    except Exception:  # noqa: BLE001
        return False
    for sc in scenes:
        if str(sc.get("name")) != scene_name:
            continue
        r = ls.run(f"try{{ await {S}.source.updateCurrScene({json.dumps(str(sc['id']))}); return 'ok'; }}"
                   f"catch(e){{ return String(e); }}")
        if str(r.get("value")) == "ok":
            return True
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="GAME_Tarkov")
    ap.add_argument("--vertical", default="V_GAME_Tarkov")
    ap.add_argument("--game-exe", default="EscapeFromTarkov.exe")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    items = read_obs_vertical(args.vertical)
    if not items:
        print(f"  {args.vertical} not found in the OBS collection")
        return 2
    print(f"  OBS {args.vertical}: {len(items)} item(s)")
    for it in items:
        i = it["item"]
        print(f"    {str(it['name'])[:28]:30} {str(it['kind']):16} pos=({i['pos']['x']:.0f},{i['pos']['y']:.0f}) "
              f"size=({i['bounds']['x']:.0f}x{i['bounds']['y']:.0f}) "
              f"crop=({i.get('crop_left',0)},{i.get('crop_top',0)},{i.get('crop_right',0)},{i.get('crop_bottom',0)})")
    base, token = tunnel()
    cam = obs_camera_rect(args.scene)
    print(f"  tunnel: {base or '(none)'}   program camera rect: {cam}")
    if not args.apply:
        print("  dry run - pass --apply to rebuild the TL scene")
        return 0
    if not switch_scene(args.scene):
        print(f"  could not switch TL to {args.scene}")
        return 2
    time.sleep(2)

    # clear the scene and rebuild in the OBS vertical order
    for s in snapshot():
        remove(s["id"], 0)

    # find the game window from TL's own list
    games = eval_js(f"try{{ const g = await {S}.source.enumGames(); return JSON.stringify(g); }}"
                    f"catch(e){{ return '[]'; }}")
    win = next((g for g in (games if isinstance(games, list) else [])
                if str(g.get("EXE", "")).lower() == args.game_exe.lower()), None)
    print(f"  game window: {win.get('TITLE') if win else 'NOT FOUND'}")

    for it in items:
        i, kind = it["item"], it["kind"]
        pos = (float(i["pos"]["x"]), float(i["pos"]["y"]))
        size = (float(i["bounds"]["x"]), float(i["bounds"]["y"]))
        crop = (int(i.get("crop_left", 0)), int(i.get("crop_top", 0)),
                int(i.get("crop_right", 0)), int(i.get("crop_bottom", 0)))
        if kind == "game_capture":
            if not win:
                continue
            native = (1920, 1080)
            g = geom(pos, size, native, crop)
            payload = {"captureMethod": "custom", "windowClass": win.get("CLASS"),
                       "exe": win.get("EXE"), "handle": win.get("WINDOW"), "pid": win.get("PID"),
                       "cx": 0, "cy": 0, "cpuFocus": False, "cursor": False, "fpsLimit": True,
                       "enableCompatiable": False, "errorReportTime": 5,
                       "gamecaptureImplVersion": 2, "captureType": "Texture"}
            sid = add({"name": f"DSH {it['name']}", "type": "game", "track": 0, "payload": payload,
                       "transform": g["transform"], "clip": g["clip"], "visible": True})
            print(f"  game  {str(it['name'])[:26]:28} -> {'ok' if sid else 'FAILED'} scale={g['scale']}")
        elif kind == "dshow_input":
            # TL cannot open the physical camera (OBS owns it): use the program's
            # camera rect through OBS Virtual Camera instead.
            if cam in (None, "HIDDEN"):
                print("  camera: OBS program camera missing/hidden - skipped")
                continue
            cx0, cy0, cw, ch = round(cam["x"]), round(cam["y"]), round(cam["w"]), round(cam["h"])
            prop_clip = (cx0, cy0, 1920 - cx0 - cw, 1080 - cy0 - ch)
            g = geom(pos, size, (1920, 1080), prop_clip)
            sid = add({"name": "DSH OBS Cam", "type": "camera", "track": 0,
                       "payload": {"deviceId": "OBS Virtual Camera", "name": "OBS Virtual Camera",
                                   "width": 1920, "height": 1080, "format": 3, "rate": 60},
                       "transform": g["transform"], "clip": g["clip"], "visible": True})
            print(f"  cam   {str(it['name'])[:26]:28} -> {'ok' if sid else 'FAILED'} "
                  f"clip={prop_clip} scale={g['scale']}")
            if sid:
                for _ in range(4):
                    time.sleep(2.0)
                    ls.run(f"try{{ await {S}.source.updateSourceTransform({json.dumps(sid)}, "
                           f"{json.dumps(g['transform'])}, true, false); return 'ok'; }}"
                           f"catch(e){{ return String(e); }}")
        elif kind == "browser_source":
            url = str((it.get("settings") or {}).get("url", ""))
            design = (int((it.get("settings") or {}).get("width") or 1080),
                      int((it.get("settings") or {}).get("height") or 1920))
            g = geom(pos, size, design, crop)
            payload = {"url": page_url(url, base, token), "cx": design[0], "cy": design[1],
                       "enableAudio": False, "enableCustomResolution": False, "zoom": 1}
            sid = add({"name": f"DSH {it['name']}", "type": "browser", "track": 0, "payload": payload,
                       "transform": g["transform"], "clip": g["clip"], "visible": True})
            print(f"  page  {str(it['name'])[:26]:28} -> {'ok' if sid else 'FAILED'} "
                  f"viewport={design[0]}x{design[1]} scale={g['scale']}")
        else:
            print(f"  skip  {str(it['name'])[:26]:28} kind={kind}")
    time.sleep(4)
    final = snapshot()
    print(f"  TL scene now: {[(s['n'], s['t']) for s in final]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
