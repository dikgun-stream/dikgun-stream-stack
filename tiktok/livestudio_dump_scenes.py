#!/usr/bin/env python3
"""Dump TikTok LIVE Studio's scene structure - every scene, every source, positions.

LIVE Studio persists its whole scene graph to TTStore/services.json:

    SourceService.state.scenes[]            scene list (id, name, orientation, canvasInfo)
    SourceService.state.sceneSource[<id>]   { order: [sourceIds], data: {sourceId: visual} }

so this reads exactly what the app's own debug view shows, without switching
scenes. Each visual carries name, type, track, visible, payload, clip and
transform. Positions are printed in CANVAS pixels (the space OBS uses), derived
from the preview-space transform, so they compare 1:1 with the OBS scene.

    python livestudio_dump_scenes.py                        # every scene, summary
    python livestudio_dump_scenes.py --scene GAME_Tarkov    # one scene, full table
    python livestudio_dump_scenes.py --compare              # diff each cloned scene vs OBS
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

OBS_COLLECTION = Path(os.environ["APPDATA"]) / "obs-studio" / "basic" / "scenes" / "DikGun.json"
TL_STORE = Path(os.environ["APPDATA"]) / "TikTok LIVE Studio" / "TTStore" / "services.json"
AITUM_CANVAS = "c70dca39-1325-4243-9e11-14d60cb38f29"

CANVAS_BY_TRACK = {0: (1920.0, 1080.0), 1: (1080.0, 1920.0)}


def load_state() -> dict:
    data = json.loads(TL_STORE.read_text(encoding="utf-8-sig"))
    return data["SourceService"]["state"]


def tl_scenes() -> list[dict]:
    state = load_state()
    scenes = []
    for scene in state["scenes"]:
        entry = (state.get("sceneSource") or {}).get(scene.get("id")) or {}
        data = entry.get("data") or {}
        order = entry.get("order") or list(data)
        visuals = [data[sid] for sid in order if sid in data]
        scenes.append({**scene, "visuals": visuals})
    return scenes


def rect_of(v: dict) -> dict:
    """Canvas-space rect for one visual, from its preview-space transform."""
    track = int(v.get("track") or 0)
    canvas = CANVAS_BY_TRACK.get(track, CANVAS_BY_TRACK[0])
    tf = v.get("transform") or {}
    size = tf.get("size") or {}
    clip = v.get("clip") or {}
    scale_x = float(tf.get("scaleX") or 0)
    scale_y = float(tf.get("scaleY") or 0)
    native_w = float(size.get("cx") or 0)
    native_h = float(size.get("cy") or 0)
    preview_w = float(tf.get("preview_cx") or canvas[0])
    preview_h = float(tf.get("preview_cy") or canvas[1])
    kx = canvas[0] / (preview_w or canvas[0])
    ky = canvas[1] / (preview_h or canvas[1])
    crop = (clip.get("x") or 0, clip.get("y") or 0, clip.get("z") or 0, clip.get("w") or 0)
    vis_w = max(0.0, native_w - crop[0] - crop[2]) * scale_x * kx
    vis_h = max(0.0, native_h - crop[1] - crop[3]) * scale_y * ky
    x = (float(tf.get("translateX") or 0) + crop[0] * scale_x) * kx
    y = (float(tf.get("translateY") or 0) + crop[1] * scale_y) * ky
    return {"x": x, "y": y, "w": vis_w, "h": vis_h, "track": track,
            "clip": crop, "preview": (preview_w, preview_h)}


def obs_scenes() -> dict[str, list[dict]]:
    data = json.loads(OBS_COLLECTION.read_text(encoding="utf-8-sig"))
    by_uuid = {s.get("uuid"): s for s in data["sources"]}
    out: dict[str, list[dict]] = {}
    for s in data["sources"]:
        if s.get("id") != "scene":
            continue
        items = []
        for it in s.get("settings", {}).get("items", []):
            src = by_uuid.get(it.get("source_uuid")) or {}
            bw, bh = float(it["bounds"]["x"]), float(it["bounds"]["y"])
            if bw == 0 and bh == 0:
                if src.get("id") == "game_capture":
                    bw, bh = 1920.0, 1080.0
                elif src.get("id") == "browser_source":
                    bw = float((src.get("settings") or {}).get("width") or 1920)
                    bh = float((src.get("settings") or {}).get("height") or 1080)
            items.append({
                "name": str(it.get("name")), "kind": src.get("id"),
                "x": float(it["pos"]["x"]), "y": float(it["pos"]["y"]), "w": bw, "h": bh,
                "crop": (int(it.get("crop_left", 0)), int(it.get("crop_top", 0)),
                         int(it.get("crop_right", 0)), int(it.get("crop_bottom", 0))),
                "vertical": str(s.get("canvas_uuid") or "") == AITUM_CANVAS,
            })
        out[str(s.get("name"))] = items
    return out


def show_scene(scene: dict) -> None:
    visuals = scene.get("visuals") or []
    print(f"\n  {str(scene.get('name')):22} orientation={scene.get('orientation')!s:11} "
          f"{len(visuals)} source(s)")
    print(f"    {'track':>5} {'source':28} {'kind':9} {'x':>7} {'y':>7} {'w':>7} {'h':>7}  clip")
    for v in visuals:
        r = rect_of(v)
        clip = r["clip"]
        name = str(v.get("name")).replace("DSH ", "")
        print(f"    {r['track']:>5} {name[:28]:28} {str(v.get('type')):9} "
              f"{r['x']:7.1f} {r['y']:7.1f} {r['w']:7.1f} {r['h']:7.1f}"
              + ("" if clip == (0, 0, 0, 0) else f"  {clip}"))


def compare(scenes: list[dict], obs: dict[str, list[dict]]) -> int:
    print(f"\n  {'scene':20} {'source':26} {'tr':>2} {'TL x,y':>15} {'OBS x,y':>15} {'d':>12}")
    bad = total = 0
    for scene in scenes:
        name = str(scene.get("name"))
        if name not in obs:
            continue
        for track, obs_name in ((0, name), (1, f"V_{name}")):
            obs_items = [i for i in (obs.get(obs_name) or [])
                         if (i["vertical"] and track == 1) or (not i["vertical"] and track == 0)]
            tl_items = [v for v in (scene.get("visuals") or []) if int(v.get("track") or 0) == track]
            remaining = list(tl_items)
            for oi in obs_items:
                total += 1
                if oi["kind"] == "dshow_input":
                    continue                      # cameras are intentionally not cloned
                if oi["kind"] not in ("game_capture", "browser_source"):
                    continue                      # display/window captures have no TL equivalent
                want = (oi["name"], tuple(oi["crop"]))
                match = None
                for tv in remaining:
                    clip = rect_of(tv)["clip"]
                    if (str(tv.get("name")).replace("DSH ", ""), tuple(clip)) == want:
                        match = tv
                        break
                if not match:
                    print(f"  {name:20} {oi['name'][:26]:26} {track:>2} {'MISSING':>15}")
                    bad += 1
                    continue
                remaining.remove(match)
                r = rect_of(match)
                # compare CENTRES: full-frame sources are deliberately over-scanned
                # (1.2%) so their top-left sits a few px negative by design
                dcx = (r["x"] + r["w"] / 2) - (oi["x"] + oi["w"] / 2)
                dcy = (r["y"] + r["h"] / 2) - (oi["y"] + oi["h"] / 2)
                dw, dh = r["w"] - oi["w"], r["h"] - oi["h"]
                full_frame = oi["w"] >= 1000 or oi["h"] >= 1000
                tol_c = 16.0 if full_frame else 3.0        # overscan shifts the centre a bit
                tol_s = max(3.0, 0.03 * max(oi["w"], oi["h"]))
                dx, dy = dcx, dcy
                flag = "" if (abs(dcx) <= tol_c and abs(dcy) <= tol_c
                              and abs(dw) <= tol_s and abs(dh) <= tol_s) else "  <-- OFF"
                if flag:
                    bad += 1
                print(f"  {name:20} {oi['name'][:26]:26} {track:>2} "
                      f"{r['x']:7.1f},{r['y']:7.1f} {oi['x']:7.1f},{oi['y']:7.1f} "
                      f"{dx:+5.1f},{dy:+5.1f}{flag}")
    print(f"\n  checked {total} placement(s), mismatches: {bad}")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="", help="one scene by name")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--cloned-only", action="store_true")
    args = ap.parse_args(argv)

    scenes = tl_scenes()
    obs = obs_scenes()
    if args.cloned_only:
        scenes = [s for s in scenes if str(s.get("name")) in obs]

    if args.scene:
        for s in scenes:
            if str(s.get("name")) == args.scene:
                show_scene(s)
                return 0
        print(f"  scene not found: {args.scene}")
        return 2

    print(f"  {len(scenes)} TL scene(s):")
    for s in scenes:
        print(f"    {str(s.get('name')):24} {str(s.get('orientation')):11} "
              f"{len(s.get('visuals') or []):2d} source(s)")
    if args.compare:
        return 1 if compare(scenes, obs) else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
