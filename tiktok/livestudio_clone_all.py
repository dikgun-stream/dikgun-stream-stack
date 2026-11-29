#!/usr/bin/env python3
"""Clone EVERY OBS scene into TikTok LIVE Studio - one TL scene per OBS scene.

Each OBS landscape scene (GAME_Tarkov, SHOW_BRB, ...) becomes a TL scene with
the landscape items on track 0 and, when a V_ counterpart exists, the vertical
items on track 1. Geometry (position, size, crop, visibility) is applied with
the transform maths measured during calibration - see livestudio_mirror.py.

Cameras are skipped: the webcam is single-access and OBS holds it while running.

    python livestudio_clone_all.py            # dry run: lists what would happen
    python livestudio_clone_all.py --apply    # create the scenes + sources
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lsclient as ls  # noqa: E402
import livestudio_mirror as mirror  # noqa: E402

S = ls.SERVICE


def scene_pairs() -> tuple[list[str], dict[str, str]]:
    """Landscape scene names (non-empty) and their V_* counterparts."""
    data = json.loads(mirror.OBS_COLLECTION.read_text(encoding="utf-8-sig"))
    names = {str(s.get("name")) for s in data["sources"] if s.get("id") == "scene"}
    land: list[str] = []
    for s in data["sources"]:
        if s.get("id") != "scene":
            continue
        name = str(s.get("name"))
        if name.startswith("V_"):
            continue
        if not (s.get("settings", {}).get("items") or []):
            continue
        land.append(name)
    land.sort(key=lambda n: (0 if n.startswith("GAME_") else 1, n))
    vert = {n: f"V_{n}" for n in land if f"V_{n}" in names}
    return land, vert


def add_items(items: list[dict], track: int, canvas: tuple[int, int],
              base: str, token: str, with_camera: bool = False) -> tuple[int, int]:
    """Add one track's items to the CURRENT TL scene; returns (added, skipped)."""
    mirror.canvas_w, mirror.canvas_h = canvas
    added = skipped = 0
    for item in items:
        if item["kind"] == "dshow_input" and not with_camera:
            print(f"      skip  camera {str(item['name'])[:22]} (--with-camera to clone via OBS Virtual Camera)")
            skipped += 1
            continue
        desc = mirror.build_descriptor(item, base, token)
        if not desc:
            print(f"      skip  {str(item['name'])[:26]} (unsupported kind {item['kind']})")
            skipped += 1
            continue
        desc["track"] = track
        w, h = item["bounds"]
        cl, ct, cr, cb = item["crop"]
        desc["transform"] = {
            "translateX": item["pos"][0], "translateY": item["pos"][1],
            "scaleX": 1, "scaleY": 1, "rotateAngle": 0,
            "flipH": False, "flipV": False,
            "size": {"cx": w, "cy": h},
            "preview_cx": canvas[0], "preview_cy": canvas[1],
        }
        desc["clip"] = {"x": cl, "y": ct, "z": cr, "w": cb}
        body = (f"const d={json.dumps(desc)};"
                f"try{{ const r = await {S}.source.addSource(d, {{recordHistory:false}});"
                f" return r; }}catch(e){{ return {{error:String(e&&e.message||e)}}; }}")
        res = ls.run(body)
        av = res.get("value") if isinstance(res, dict) else None
        sid = (av or {}).get("id")
        if sid and (av or {}).get("result"):
            mirror.apply_geometry(sid, item, canvas, native=mirror.native_size(item))
            added += 1
            print(f"      + {desc['type']:7} {str(item['name'])[:26]:28} "
                  f"{int(w)}x{int(h)} at ({int(item['pos'][0])},{int(item['pos'][1])})")
        else:
            print(f"      FAILED {str(item['name'])[:26]}: {json.dumps(av)[:120]}")
    return added, skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="", help="comma list of scene names to limit")
    ap.add_argument("--with-camera", action="store_true",
                    help="also clone camera sources (uses OBS Virtual Camera - enable it in OBS first)")
    args = ap.parse_args(argv)

    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    st = mirror.state()
    base, token = st.get("url") or "", st.get("token") or ""
    if not base or not token:
        print("  no tunnel state - Link sources would have no URL; run start-tiktok-overlays.ps1")
        return 2
    print(f"  tunnel: {base}")

    canvas = mirror.canvas_sizes()
    print(f"  canvases: landscape {canvas[0][0]}x{canvas[0][1]}  portrait {canvas[1][0]}x{canvas[1][1]}")

    land, vert = scene_pairs()
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        land = [n for n in land if n in wanted]
    print(f"  {len(land)} OBS scene(s); {len(vert)} have a vertical counterpart\n")

    if not args.apply:
        for name in land:
            print(f"  {name:20} landscape={len(mirror.load_obs_scene(name)['items'])} items"
                  + (f"  portrait={len(mirror.load_obs_scene(vert[name])['items'])} items" if name in vert else "  (no vertical)"))
        print("\n  dry run - pass --apply to create them")
        return 0

    # Studo view + an active scene are prerequisites for addSource/createScene.
    try:
        import livestudio_rebuild as rebuild
        ok = rebuild.ensure_studio_view()
        print(f"  studio view: {'ready' if ok else 'NOT entered'}")
    except Exception as exc:  # noqa: BLE001
        print(f"  studio view check failed: {exc}")

    total = 0
    for i, name in enumerate(land, 1):
        print(f"\n[{i}/{len(land)}] {name}")
        created = ls.run(
            f"try{{ const r = await {S}.source.createScene("
            f"{json.dumps({'name': name, 'orientation': 'dual'})}, true);"
            f" return JSON.stringify(r); }}catch(e){{ return 'ERR ' + e.message; }}")
        cv = created.get("value")
        print(f"    scene: {cv}")
        time.sleep(1.5)
        a0, _s0 = add_items(mirror.load_obs_scene(name)["items"], 0, canvas[0], base, token, args.with_camera)
        a1 = 0
        if name in vert:
            a1, _s1 = add_items(mirror.load_obs_scene(vert[name])["items"], 1, canvas[1], base, token, args.with_camera)
        snap = ls.run(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
                      f"return JSON.stringify({{n: s.length, t0: s.filter(x=>x.track===0).length, t1: s.filter(x=>x.track===1).length}});")
        print(f"    added: landscape={a0} portrait={a1}   scene now holds: {snap.get('value')}")
        total += a0 + a1
    print(f"\n  done: {total} source(s) across {len(land)} TL scene(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
