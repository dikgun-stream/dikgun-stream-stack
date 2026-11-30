#!/usr/bin/env python3
"""Repoint every browser/Link source in every TL scene at the CURRENT tunnel.

Quick tunnels rotate their hostname whenever cloudflared restarts, so every
Link source holds a dead URL and the TikTok overlays silently go black (a
dead hostname surfaces as Cloudflare error 1033 in the panel). This walks all
cloned scenes and re-creates each browser source with its URL host replaced by
the one in tiktok-overlays.json - cameras, game captures and their geometry are
untouched.

    python livestudio_repoint.py            # dry run: report dead URLs
    python livestudio_repoint.py --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lsclient as ls  # noqa: E402
from livestudio_dump_scenes import tl_scenes  # noqa: E402

S = ls.SERVICE
STATE = HERE / "tiktok-overlays.json"


def state_url() -> str:
    return (json.loads(STATE.read_text(encoding="utf-8-sig")) or {}).get("url", "")


def scene_sources() -> list[dict]:
    r = ls.run(f"const s = await {S}.source.getCurrentSceneSourceParamsSnapshot() || [];"
               f"return JSON.stringify(s.map(x => ({{id:x.id, n:x.name, t:x.type, tr:x.track,"
               f" v:x.visible, clip:x.clip, transform:x.transform, payload:x.payload}})));")
    return json.loads(r.get("value")) if isinstance(r.get("value"), str) else []


def switch(scene_id: str) -> bool:
    r = ls.run(f"try{{ await {S}.source.updateCurrScene({json.dumps(scene_id)}); return 'ok'; }}"
               f"catch(e){{ return String(e); }}")
    return str(r.get("value")) == "ok"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    new_url = state_url()
    print(f"  current tunnel: {new_url}")
    scenes = tl_scenes()
    total = touched = 0
    for scene in scenes:
        name = str(scene.get("name"))
        if name in ("Screen + Camera", "Full camera", "Blank",
                    "Screen + Camera (4:3)", "Wide camera", "Screen + Dual camera"):
            continue
        if not switch(str(scene.get("id"))):
            continue
        time.sleep(1.0)
        stale = [s for s in scene_sources()
                 if s.get("t") == "browser" and "trycloudflare.com" in str((s.get("payload") or {}).get("url", ""))
                 and new_url not in str((s.get("payload") or {}).get("url", ""))]
        total += len(stale)
        if not stale:
            continue
        for s in stale:
            old = str((s.get("payload") or {}).get("url", ""))
            # replace the host with the current one
            new = old
            start = old.find("//") + 2
            end = old.find("/", start)
            if 0 < start <= end:
                new = old[:start] + new_url.replace("https://", "").replace("http://", "") + old[end:]
            print(f"  {name:20} {s['n'].replace('DSH ', '')[:26]:28} {old[:44]} -> {new[:44]}")
            if not args.apply:
                continue
            ls.run(f"try{{ await {S}.source.removeSource({json.dumps(s['id'])}, 1); return 'ok'; }}"
                   f"catch(e){{ return String(e); }}")
            desc = {"name": s["n"], "type": "browser", "track": s["tr"],
                    "payload": {**s["payload"], "url": new},
                    "transform": s["transform"], "clip": s["clip"], "visible": s.get("v", True)}
            r = ls.run(f"const d={json.dumps(desc)}; try{{ const x = await {S}.source.addSource(d, {{recordHistory:false}});"
                       f" return JSON.stringify(x); }}catch(e){{ return 'ERR ' + String(e).slice(0,80); }}")
            touched += 1 if str(r.get("value")).startswith("{") else 0
        time.sleep(1.5)
    print(f"\n  {touched}/{total} Link source(s) repointed" + ("" if args.apply else "  (dry run - pass --apply)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
