#!/usr/bin/env python3
"""Apply OBS's colour lift inside LIVE Studio so TikTok matches the OBS look.

OBS renders the 'RT Gamma' color-correction filter into its own output, but the
TikTok clone captures the GAME directly - so the filter never reaches TikTok and
the game looks far darker there. LIVE Studio has its own per-source filter stack
(advancedFilters, VISUAL_FILTER_COLOR_ADJUST = 4) which is the equivalent knob.

    python livestudio_apply_gamma.py --status
    python livestudio_apply_gamma.py --apply --gamma 40 --saturation 10
    python livestudio_apply_gamma.py --remove

Values are TL's own scale: gamma/brightness/contrast -100..100, saturation
-100..100, opacity 0..100. These correspond to the OBS filter
(gamma 0.35, contrast 0.06, saturation 0.10, brightness 0) in spirit, not by
exact formula - tune with --apply until the TL preview matches OBS.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lsclient as ls  # noqa: E402
from livestudio_dump_scenes import obs_scenes, tl_scenes  # noqa: E402

S = ls.SERVICE
FILTER_NAME = "Color Adjust"
FILTER_TYPE_COLOR_ADJUST = 4


def make_filter(gamma: float, brightness: float, contrast: float, saturation: float) -> dict:
    return {
        "id": str(uuid.uuid4()), "name": FILTER_NAME,
        "type": FILTER_TYPE_COLOR_ADJUST, "enable": True,
        "info": {"enable": True,
                 "colorAdjustFilter": {"gamma": gamma, "brightness": brightness,
                                       "contrast": contrast, "saturation": saturation,
                                       "hueShift": 0, "opacity": 100,
                                       "addColor": 0, "mulColor": 16777215}},
    }


def switch_to(scene_id: str) -> bool:
    r = ls.run(f"try{{ await {S}.source.updateCurrScene({json.dumps(scene_id)}); return 'ok'; }}"
               f"catch(e){{ return 'ERR ' + String(e&&e.message||e); }}")
    return str(r.get("value")) == "ok"


def scene_sources() -> list[dict]:
    r = ls.run(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
               f"return JSON.stringify(s.map(x => ({{id:x.id, n:x.name, t:x.type, tr:x.track,"
               f" f:(x.advancedFilters||[]).map(z => ({{id:z.id, name:z.name, type:z.type,"
               f" g:(z.info&&z.info.colorAdjustFilter)?z.info.colorAdjustFilter.gamma:null,"
               f" s:(z.info&&z.info.colorAdjustFilter)?z.info.colorAdjustFilter.saturation:null}}))}})));")
    v = r.get("value")
    return json.loads(v) if isinstance(v, str) else (v or [])


def apply_to_current(kind: str, values: dict, remove: bool) -> tuple[int, int]:
    added = skipped = 0
    for src in scene_sources():
        if src.get("t") != kind:
            continue
        has = any((f.get("name") == FILTER_NAME) for f in (src.get("f") or []))
        if remove:
            for f in (src.get("f") or []):
                if f.get("name") == FILTER_NAME:
                    ls.run(f"try{{ await {S}.source.removeAdvancedFilter("
                           f"{{sourceId: {json.dumps(src['id'])}, filterId: {json.dumps(f.get('id'))}}});"
                           f" return 'ok'; }}catch(e){{ return String(e); }}")
                    added += 1
            continue
        if has:
            if not remove:
                existing = next(f for f in (src.get("f") or []) if f.get("name") == FILTER_NAME)
                filt = make_filter(**values)
                filt["id"] = existing.get("id")
                r = ls.run(f"try{{ const x = await {S}.source.updateAdvancedFilter("
                           f"{{sourceId: {json.dumps(src['id'])}, filter: {json.dumps(filt)}}});"
                           f" return JSON.stringify(x); }}catch(e){{ return 'ERR ' + String(e&&e.message||e).slice(0,80); }}")
                if "result" in str(r.get("value")):
                    added += 1
                else:
                    print(f"      FAILED update {str(src.get('n'))[:24]}: {str(r.get('value'))[:80]}")
                continue
            skipped += 1
            continue
        r = ls.run(f"try{{ const x = await {S}.source.addAdvancedFilter("
                   f"{{sourceId: {json.dumps(src['id'])}, filter: {json.dumps(make_filter(**values))}}});"
                   f" return JSON.stringify(x); }}catch(e){{ return 'ERR ' + String(e&&e.message||e).slice(0,80); }}")
        if "result" in str(r.get("value")):
            added += 1
        else:
            print(f"      FAILED {str(src.get('n'))[:24]}: {str(r.get('value'))[:90]}")
    return added, skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--gamma", type=float, default=0.35)
    ap.add_argument("--brightness", type=float, default=0.0)
    ap.add_argument("--contrast", type=float, default=0.0)
    ap.add_argument("--saturation", type=float, default=1.0,
                    help="MULTIPLIER: 1.0 = unchanged, 1.1 = +10%% saturated")
    ap.add_argument("--only", default="", help="comma list of scene names")
    args = ap.parse_args(argv)

    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    cloned = set(obs_scenes())
    scenes = [s for s in tl_scenes() if str(s.get("name")) in cloned]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        scenes = [s for s in scenes if str(s.get("name")) in wanted]

    if args.status:
        cur = scene_sources()
        games = [s for s in cur if s.get("t") == "game"]
        print(f"  active scene game sources: {len(games)}")
        for g in games:
            print(f"    {str(g.get('n')).replace('DSH ', '')[:26]:28} track={g.get('tr')} filters={g.get('f')}")
        return 0

    values = {"gamma": args.gamma, "brightness": args.brightness,
              "contrast": args.contrast, "saturation": args.saturation}
    print(f"  {'removing' if args.remove else 'applying'} colour filter on game captures "
          f"across {len(scenes)} scene(s)  values={values}")

    total_added = total_skipped = 0
    for i, scene in enumerate(scenes, 1):
        name, sid = str(scene.get("name")), str(scene.get("id"))
        if not switch_to(sid):
            print(f"  [{i}/{len(scenes)}] {name:20} SWITCH FAILED")
            continue
        time.sleep(1.2)
        added, skipped = apply_to_current("game", values, args.remove)
        total_added += added
        total_skipped += skipped
        print(f"  [{i}/{len(scenes)}] {name:20} {'removed' if args.remove else 'filtered'} {added}"
              + (f"  (already had {skipped})" if skipped else ""))

    print(f"\n  done: {total_added} source(s) updated, {total_skipped} already had the filter")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
