#!/usr/bin/env python3
"""Put the OBS facecam into the TikTok portrait scenes - one camera consumer.

OBS already owns the physical webcam, so TL cannot open it. OBS Virtual Camera
publishes the PROGRAM, and the facecam sits at a known place in that program
(landscape camera item). TL's camera sources support a clip, so a camera source
pointing at "OBS Virtual Camera" clipped to the landscape camera rectangle is
byte-for-byte the facecam - with no second webcam consumer, no second OBS
instance and no extra capture of the game.

Geometry comes from the OBS vertical canvas: camera slot (0,1297) 1080x623,
program camera at (1416,24) 480x270  ->  clip in 1920x1080 program space.

The camera is added FIRST and the browser overlays are re-created on top, so
overlay content still draws over the facecam (addSource appends to the top).

REQUIRES the landscape camera to be VISIBLE in the OBS program for that scene,
and OBS to be showing the MATCHING scene: the clip is fixed per TL scene, so if
OBS is on a different scene the camera box shows that other scene's pixels in
that rectangle. The dashboard's "Switch OBS+TL" keeps the two in sync.
Measured 2026-12-02: GAME_Tarkov hides its camera (and overlays) on the
landscape canvas - the program is game-only there - so that scene is skipped.
GAME_Apex / GAME_Deadlock / JC_Talking / SHOW_Ending do show it. The TikTok
intended layout (V_* canvas) always has the camera; the relay FEED path carries
it exactly, which is the alternative when scenes hide it.

    python livestudio_camera_from_obs.py            # dry run
    python livestudio_camera_from_obs.py --apply
    python livestudio_camera_from_obs.py --apply --remove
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

import lsclient as ls  # noqa: E402
import livestudio_mirror as mirror  # noqa: E402
from livestudio_dump_scenes import obs_scenes  # noqa: E402

S = ls.SERVICE
CAM_NAME = "DSH OBS Cam"
DEVICE = "OBS Virtual Camera"
PROGRAM_W, PROGRAM_H = 1920, 1080
# OBS V_* canvas camera slot (target in the portrait canvas)
SLOT_POS = (0.0, 1297.0)
SLOT_SIZE = (1080.0, 623.0)
PORTRAIT_CANVAS = (1080, 1920)


def scene_camera_rect(scene_name: str) -> tuple[int, int, int, int] | None:
    """The landscape camera item of an OBS scene as (l, t, r, b) crop in program space."""
    import os as _os
    p = Path(_os.environ["APPDATA"]) / "obs-studio" / "basic" / "scenes" / "DikGun.json"
    d = json.loads(p.read_text(encoding="utf-8-sig"))
    by = {s.get("uuid"): s for s in d["sources"]}
    for sc in d["sources"]:
        if sc.get("id") != "scene" or str(sc.get("name")) != scene_name:
            continue
        for it in sc["settings"]["items"]:
            src = by.get(it.get("source_uuid")) or {}
            if src.get("id") != "dshow_input":
                continue
            # the OBS Virtual Camera publishes the PROGRAM: a camera that is
            # hidden in the landscape scene is not in the program, so clipping
            # to its rectangle would capture whatever happens to be there.
            if not it.get("visible", True):
                return None
            x, y = float(it["pos"]["x"]), float(it["pos"]["y"])
            w, h = float(it["bounds"]["x"]), float(it["bounds"]["y"])
            if w < 2 or h < 2:
                return None
            return (int(x), int(y), int(PROGRAM_W - x - w), int(PROGRAM_H - y - h))
    return None


def store_scenes() -> list[dict]:
    store = os.path.join(os.environ["APPDATA"], "TikTok LIVE Studio", "TTStore", "services.json")
    return json.loads(open(store, encoding="utf-8-sig").read())["SourceService"]["state"]["scenes"]


def switch(scene_id: str) -> bool:
    r = ls.run(f"try{{ await {S}.source.updateCurrScene({json.dumps(scene_id)}); return 'ok'; }}"
               f"catch(e){{ return String(e); }}")
    return str(r.get("value")) == "ok"


def snapshot() -> list[dict]:
    r = ls.run(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
               f"return JSON.stringify(s.map(x => ({{id:x.id, n:x.name, t:x.type, tr:x.track,"
               f" v:x.visible, clip:x.clip, transform:x.transform, payload:x.payload}})));")
    return json.loads(r.get("value")) if isinstance(r.get("value"), str) else []


def camera_template() -> dict:
    """A valid TL camera payload copied from one of the app's own preset scenes."""
    for scene in store_scenes():
        entry = (json.loads(open(os.path.join(os.environ["APPDATA"], "TikTok LIVE Studio",
                                              "TTStore", "services.json"),
                                 encoding="utf-8-sig").read())["SourceService"]["state"]
                 .get("sceneSource") or {}).get(scene.get("id")) or {}
        for v in (entry.get("data") or {}).values():
            if v.get("type") == "camera" and v.get("payload"):
                return dict(v["payload"])
    return {}


def make_camera(template: dict, clip: tuple[int, int, int, int]) -> dict:
    # MINIMAL payload on purpose: the preset-derived payload carries the c922's
    # beauty effectComposerNodes, and TL then renders this virtual device black.
    # Measured: minimal payload -> camera slot lights up; preset payload -> black.
    payload = {"deviceId": DEVICE, "name": DEVICE,
               "width": PROGRAM_W, "height": PROGRAM_H, "format": 3, "rate": 60}
    desc = {"name": CAM_NAME, "type": "camera", "track": 0, "payload": payload,
            "transform": {"translateX": 0, "translateY": SLOT_POS[1], "rotateAngle": 0,
                          "scaleX": 1, "scaleY": 1, "flipH": False, "flipV": False,
                          "size": {"cx": PROGRAM_W, "cy": PROGRAM_H},
                          "preview_cx": PORTRAIT_CANVAS[0], "preview_cy": PORTRAIT_CANVAS[1]},
            "clip": {"x": clip[0], "y": clip[1], "z": clip[2], "w": clip[3]},
            "visible": True}
    return desc


def apply_scene(scene_name: str, scene_id: str, template: dict, remove: bool) -> tuple[bool, str]:
    if not switch(scene_id):
        return False, "stale id"
    time.sleep(1.0)
    snap = snapshot()
    existing = [s for s in snap if s["n"] == CAM_NAME]
    overlays = [s for s in snap if s["t"] == "browser"]
    if remove:
        for s in existing:
            ls.run(f"try{{ await {S}.source.removeSource({json.dumps(s['id'])}, 1); return 'ok'; }}"
                   f"catch(e){{ return String(e); }}")
        # overlays were never touched on the remove path - re-adding them here
        # duplicated every overlay on each run (measured: 4 -> 8 -> 16)
        return True, f"camera removed, {len(overlays)} overlay(s) untouched"
    if existing:
        for s in existing:
            ls.run(f"try{{ await {S}.source.removeSource({json.dumps(s['id'])}, 1); return 'ok'; }}"
                   f"catch(e){{ return String(e); }}")
    # camera FIRST (bottom of the stack), then overlays re-created on top
    for s in overlays:
        ls.run(f"try{{ await {S}.source.removeSource({json.dumps(s['id'])}, 1); return 'ok'; }}"
               f"catch(e){{ return String(e); }}")
    clip = scene_camera_rect(scene_name)
    if clip is None:
        # no VISIBLE landscape camera in this scene: leave it camera-less rather
        # than feed TikTok a black or wrong rectangle
        for s2 in overlays:
            _readd(s2)
        return True, "no visible landscape camera - skipped"
    desc = make_camera(template, clip)
    r = ls.run(f"const d={json.dumps(desc)}; try{{ const x = await {S}.source.addSource(d, {{recordHistory:false}});"
               f" return JSON.stringify(x); }}catch(e){{ return 'ERR ' + String(e).slice(0,90); }}")
    av = r.get("value")
    if not str(av).startswith("{"):
        return False, f"camera add failed: {str(av)[:80]}"
    cam_id = json.loads(av).get("id")
    item = {"name": CAM_NAME, "kind": "dshow_input", "pos": SLOT_POS, "bounds": SLOT_SIZE,
            "crop": clip, "settings": {}}
    # The virtual-camera device needs a moment to open; a transform written in
    # the same instant renders black until the source is touched again
    # (measured: single apply -> slot mean 1.5, re-apply -> 96.7).
    time.sleep(2.5)
    geo = mirror.apply_geometry(cam_id, item, PORTRAIT_CANVAS, native=(PROGRAM_W, PROGRAM_H))
    # The camera can stay black until the source is touched after the device
    # opened. Re-apply the SAME transform (recomputing it each pass lets the
    # preview size drift and the retry never converges - measured).
    tf = _current_transform(cam_id)
    for attempt in range(8):
        time.sleep(3)
        if tf:
            ls.run(f"try{{ await {S}.source.updateSourceTransform({json.dumps(cam_id)}, "
                   f"{json.dumps(tf)}, true, false); return 'ok'; }}catch(e){{ return String(e); }}")
        b = _slot_brightness()
        if b is not None and b > 40:
            break
    for s in overlays:
        _readd(s)
    time.sleep(4)
    slot = _slot_brightness()
    note = f"slot {slot:.0f}" if slot is not None else "slot n/a"
    return True, f"camera {geo}, {len(overlays)} overlay(s) on top, {note}"


def _current_transform(cam_id: str) -> dict | None:
    """The transform the geometry pass just wrote (locked in for the retries)."""
    r = ls.run(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
               f"const c = s.find(x => x.type === 'camera' && x.id === {json.dumps(cam_id)});"
               f"return c ? JSON.stringify(c.transform) : null;")
    v = r.get("value")
    if isinstance(v, str):
        try:
            tf = json.loads(v)
            tf.pop("fixed_edge", None)
            return tf
        except json.JSONDecodeError:
            return None
    return None


def _slot_brightness() -> float | None:
    """Mean brightness of the camera slot in the live TL preview (self-check)."""
    try:
        import asyncio as _a
        from pathlib import Path as _P
        import lsshot
        from PIL import Image
        import numpy as _np
        expr = ("(() => { const out=[]; for (const e of document.querySelectorAll('canvas')) {"
                "const b=e.getBoundingClientRect(); if (b.width>60&&b.height>60) out.push({x:Math.round(b.left),"
                "y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height)});} return out; })()")
        raw = ls.eval_probe(expr).get("value")
        rects = json.loads(raw) if isinstance(raw, str) else (raw or [])
        rect = next((x for x in rects if x["h"] > x["w"]), None)
        if not rect:
            return None
        p = _P(os.environ["TEMP"]) / "tl_cam_slot.png"
        if not _a.run(lsshot._capture(rect, p)):
            return None
        a = _np.asarray(Image.open(p).convert("RGB")).astype(float)
        h = a.shape[0]
        cam = a[int(h * SLOT_POS[1] / 1920):, :]
        return float(cam.mean())
    except Exception:
        return None


def _readd(s: dict) -> None:
    desc = {"name": s["n"], "type": "browser", "track": s["tr"], "payload": s["payload"],
            "transform": s["transform"], "clip": s["clip"], "visible": s.get("v", True)}
    ls.run(f"const d={json.dumps(desc)}; try{{ await {S}.source.addSource(d, {{recordHistory:false}});"
           f" return 'ok'; }}catch(e){{ return String(e); }}")


def vcam(on: bool) -> dict:
    sys.path.insert(0, str(HERE.parent / "overlay-server"))
    import obs_client
    import server as obs_server

    async def run():
        c = obs_client.OBSClient("ws://127.0.0.1:4455", password=obs_server.obs_password())
        t = asyncio.create_task(c.run())
        for _ in range(25):
            await asyncio.sleep(0.2)
            if c.connected:
                break
        if not c.connected:
            t.cancel()
            return {"ok": False, "error": "OBS not connected"}
        r = await c.request("StartVirtualCam" if on else "StopVirtualCam")
        t.cancel()
        return r

    return asyncio.run(run())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--no-vcam", action="store_true", help="do not touch OBS virtual camera")
    ap.add_argument("--only", default="", help="comma list of TL scene names")
    args = ap.parse_args(argv)
    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    if not args.remove and not args.no_vcam:
        print(f"  OBS virtual camera on: {vcam(True)}")
        time.sleep(2)

    template = {}

    cloned = set(obs_scenes())
    if args.only:
        want = {x.strip() for x in args.only.split(",") if x.strip()}
        cloned &= want
    seen: set[str] = set()
    ok = fail = 0
    for scene in store_scenes():
        name = str(scene.get("name"))
        sid = str(scene.get("id"))
        if name not in cloned or sid in seen:
            continue
        if not switch(sid):
            continue
        seen.add(sid)
        time.sleep(0.8)
        res, detail = apply_scene(name, sid, template, args.remove)
        print(f"  {'OK  ' if res else 'FAIL'} {name:20} {detail}")
        ok += res
        fail += (not res)
    if args.remove and not args.no_vcam:
        print(f"  OBS virtual camera off: {vcam(False)}")
    print(f"\n  {ok} scene(s) updated, {fail} failed")
    return 0 if not fail else 1


if __name__ == "__main__":
    raise SystemExit(main())
