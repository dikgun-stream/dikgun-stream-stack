#!/usr/bin/env python3
"""Re-fit every cloned LIVE Studio scene against the live preview.

The clone tool places each source when its scene is created. If LIVE Studio's
preview element was a different size at that moment (window resizing, first
launch, a scene switch), the stored translate/scale belong to THAT preview and
the source renders offset - observed on the landscape input overlay: placed at
1360,761 where OBS wants 1460,817.

Now that scene IDs are readable (TTStore/services.json), this switches to each
scene by id and re-applies the geometry with livestudio_mirror.refit_all(), which
measures the CURRENT preview and matches sources back to their OBS item by
(name, clip).

    python livestudio_refit_all.py            # every cloned scene
    python livestudio_refit_all.py --only GAME_Tarkov,GAME_Apex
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
from livestudio_dump_scenes import obs_scenes, tl_scenes  # noqa: E402

S = ls.SERVICE


def switch_to(scene_id: str) -> str:
    r = ls.run(f"try{{ await {S}.source.updateCurrScene({json.dumps(scene_id)}); return 'ok'; }}"
               f"catch(e){{ return 'ERR ' + String(e&&e.message||e); }}")
    return str(r.get("value"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="comma list of scene names")
    args = ap.parse_args(argv)

    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    cloned = {name for name in obs_scenes()}
    scenes = [s for s in tl_scenes() if str(s.get("name")) in cloned]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        scenes = [s for s in scenes if str(s.get("name")) in wanted]
    print(f"  refitting {len(scenes)} scene(s)")

    failed = 0
    for i, scene in enumerate(scenes, 1):
        name, sid = str(scene.get("name")), str(scene.get("id"))
        state = switch_to(sid)
        if state != "ok":
            print(f"  [{i}/{len(scenes)}] {name:20} SWITCH FAILED: {state[:80]}")
            failed += 1
            continue
        time.sleep(1.2)                     # let the preview settle on the new scene
        fixed = mirror.refit_all()
        print(f"  [{i}/{len(scenes)}] {name:20} switched, refit {fixed} source(s)")

    print(f"\n  done: {len(scenes) - failed} scene(s) refitted, {failed} failed")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
