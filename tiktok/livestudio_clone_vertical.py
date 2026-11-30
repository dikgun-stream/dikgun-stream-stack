#!/usr/bin/env python3
"""Clone OBS's VERTICAL scenes into TikTok LIVE Studio as portrait-only scenes.

TikTok viewers watch vertical. A "dual" TL scene carries a landscape canvas that
nobody on TikTok ever sees, and it doubles the source count. This builds one
portrait-only TL scene per OBS scene, using the V_<name> scene as the source of
truth (the same items OBS shows in its vertical canvas).

    python livestudio_clone_vertical.py              # dry run
    python livestudio_clone_vertical.py --apply      # create the portrait scenes

Geometry comes from the same calibrated maths as the full clone (preview
backing-store space), so positions match the OBS vertical canvas 1:1.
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
from livestudio_clone_all import add_items, scene_pairs  # noqa: E402

S = ls.SERVICE


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="", help="comma list of scene names")
    ap.add_argument("--with-camera", action="store_true")
    ap.add_argument("--keep-dual", action="store_true",
                    help="do not wipe existing scenes first")
    args = ap.parse_args(argv)

    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    st = mirror.state()
    base, token = st.get("url") or "", st.get("token") or ""
    if not base or not token:
        print("  no tunnel state - overlays would have no URL")
        return 2

    land, vert = scene_pairs()
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        land = [n for n in land if n in wanted]
    # only scenes that actually have a vertical counterpart
    pairs = [(n, vert[n]) for n in land if n in vert]
    portrait_canvas = (1080, 1920)
    print(f"  {len(pairs)} scene(s) with a vertical counterpart; portrait canvas "
          f"{portrait_canvas[0]}x{portrait_canvas[1]}")

    if not args.apply:
        for name, vname in pairs:
            items = mirror.load_obs_scene(vname)["items"]
            usable = [i for i in items if i["kind"] in ("game_capture", "browser_source", "dshow_input")]
            print(f"    {name:20} <- {vname:22} {len(usable):2} item(s)")
        print("\n  dry run - pass --apply to create the portrait scenes")
        return 0

    try:
        import livestudio_rebuild as rebuild
        rebuild.ensure_studio_view()
    except Exception as exc:  # noqa: BLE001
        print(f"  studio view: {exc}")

    if not args.keep_dual:
        # delete OUR scenes by id: deleteAllScene leaves duplicates behind
        # (observed 26 store entries with the same names after a wipe)
        import os as _os
        store = _os.path.join(_os.environ["APPDATA"], "TikTok LIVE Studio", "TTStore", "services.json")
        st_scenes = json.loads(open(store, encoding="utf-8-sig").read())["SourceService"]["state"]["scenes"]
        ours = {n for n in land} | {v for _n, v in pairs}
        n = 0
        for sc in st_scenes:
            if str(sc.get("name")) not in ours:
                continue
            r = ls.run(f"try{{ await {S}.source.deleteScene({json.dumps(str(sc['id']))}); return 'ok'; }}"
                       f"catch(e){{ return String(e); }}")
            if str(r.get("value")) == "ok":
                n += 1
        print(f"  removed {n} existing scene(s) by id")
        time.sleep(2.5)

    total = 0
    for i, (name, vname) in enumerate(pairs, 1):
        print(f"\n[{i}/{len(pairs)}] {name}  <- {vname}")
        created = ls.run(f"try{{ const r = await {S}.source.createScene("
                         f"{json.dumps({'name': name, 'orientation': 'vertical'})}, true);"
                         f" return JSON.stringify(r); }}catch(e){{ return 'ERR ' + e.message; }}")
        print(f"    scene: {created.get('value')}")
        time.sleep(1.5)
        items = mirror.load_obs_scene(vname)["items"]
        # portrait track only: the landscape canvas stays empty, so the
        # scene is portrait-exclusive in practice and TikTok gets the
        # calibrated track-1 geometry.
        added, skipped = add_items(items, 0, portrait_canvas, base, token, args.with_camera)
        snap = ls.run(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
                      f"return JSON.stringify({{n: s.length, t0: s.filter(x=>x.track===0).length,"
                      f" t1: s.filter(x=>x.track===1).length}});")
        print(f"    added: {added}  skipped: {skipped}   scene now holds: {snap.get('value')}")
        total += added
    print(f"\n  done: {total} source(s) across {len(pairs)} portrait scene(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
