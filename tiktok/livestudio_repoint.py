#!/usr/bin/env python3
"""Repoint every browser/Link source in every TL scene at a new URL.

Quick tunnels rotate their hostname whenever cloudflared restarts, so every
Link source holds a dead URL and the TikTok overlays silently go black (a dead
hostname surfaces as Cloudflare error 1033 in the panel).

    python livestudio_repoint.py                      # dry run (tunnel host swap)
    python livestudio_repoint.py --apply              # swap host to the current tunnel
    python livestudio_repoint.py --apply --to-tunnel  # convert localhost URLs back
                                                      # to the current tunnel

MEASURED 2026-12-02: LIVE Studio does NOT load http://127.0.0.1 Link sources.
The portrait input-overlay region measured 0.00% lit with localhost URLs and
4.23% lit after converting the same sources to the tunnel, so public HTTPS is a
hard requirement. --localhost exists only as a diagnostic switch.

The running app's scene ids can differ from TTStore/services.json (the file
lags and accumulates deleted scenes), so every scene is addressed by PROBING
its stored id with updateCurrScene and only live matches are touched.
Cameras, game captures and geometry are untouched.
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
PRESETS = {"Screen + Camera", "Full camera", "Blank",
           "Screen + Camera (4:3)", "Wide camera", "Screen + Dual camera"}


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


def store_scenes() -> list[dict]:
    store = os.path.join(os.environ["APPDATA"], "TikTok LIVE Studio", "TTStore", "services.json")
    try:
        return json.loads(open(store, encoding="utf-8-sig").read())["SourceService"]["state"]["scenes"]
    except Exception:
        return [s for s in tl_scenes()]


def collect_work(args) -> list[dict]:
    """Walk store entries, probe-switch each, and return the stale browser
    sources of every LIVE scene as a flat work list."""
    new_url = state_url()
    work: list[dict] = []
    seen_ids: set[str] = set()
    for scene in store_scenes():
        name = str(scene.get("name"))
        if name in PRESETS:
            continue
        sid = str(scene.get("id"))
        if sid in seen_ids or not switch(sid):
            continue
        seen_ids.add(sid)
        time.sleep(0.9)
        for s in scene_sources():
            if s.get("t") != "browser":
                continue
            url = str((s.get("payload") or {}).get("url", ""))
            if args.localhost:
                stale = "/o/" in url
            elif args.to_tunnel:
                stale = "127.0.0.1:7475/overlay/" in url
            else:
                stale = "trycloudflare.com" in url and new_url not in url
            if stale:
                work.append({"scene": name, "source": s, "live_id": sid})
    return work


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--localhost", action="store_true",
                    help="repoint overlay pages at http://127.0.0.1:7475/overlay/... (no tunnel)")
    ap.add_argument("--to-tunnel", action="store_true",
                    help="convert localhost overlay URLs back to the current tunnel URL")
    args = ap.parse_args(argv)
    try:
        ls.main_target()
    except Exception as exc:  # noqa: BLE001
        print(f"  no studio target: {exc}")
        return 2

    new_url = state_url()
    print(f"  current tunnel: {new_url}")
    print(f"  mode: {'localhost (overlay server)' if args.localhost else 'tunnel host swap'}")

    # the store flushes a few seconds after scene changes - retry until we see
    # live scenes, then collect everything that needs repointing
    work = []
    for attempt in range(6):
        work = collect_work(args)
        if work:
            break
        print(f"  (no live scenes with stale URLs yet - attempt {attempt + 1}/6, waiting)")
        time.sleep(5)

    # CRITICAL: addSource lands in the ACTIVE scene. Group the work by scene and
    # switch back before re-adding, or every source piles into one scene
    # (observed: SHOW_StartingSoon swallowed 31 sources from every scene).
    by_scene: dict[str, list[dict]] = {}
    for w in work:
        by_scene.setdefault(w["scene"], []).append(w)
    touched = 0
    for name, items in by_scene.items():
        live_id = next((w["live_id"] for w in items if w.get("live_id")), None)
        if live_id and not switch(live_id):
            print(f"  {name}: switch failed, skipping {len(items)} source(s)")
            continue
        time.sleep(1.0)
        for w in items:
            s = w["source"]
            old = str((s.get("payload") or {}).get("url", ""))
            if args.localhost:
                path_q = old.split("/o/", 1)[-1]
                parts = path_q.split("/", 1)
                page_q = parts[1] if len(parts) > 1 else parts[0]
                new = f"http://127.0.0.1:7475/overlay/{page_q}"
            elif args.to_tunnel:
                # http://127.0.0.1:7475/overlay/<page>?<q>  ->  <tunnel>/o/<token>/<page>?<q>
                st = json.loads(STATE.read_text(encoding="utf-8-sig"))
                token = st.get("token", "")
                page_q = old.split("/overlay/", 1)[-1]
                new = f"{new_url}/o/{token}/{page_q}"
            else:
                new = old
                start = old.find("//") + 2
                end = old.find("/", start)
                if 0 < start <= end:
                    new = old[:start] + new_url.replace("https://", "").replace("http://", "") + old[end:]
            print(f"  {name:20} {s['n'].replace('DSH ', '')[:26]:28} {old[:48]} -> {new[:52]}")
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
    print(f"\n  {touched}/{len(work)} Link source(s) repointed" + ("" if args.apply else "  (dry run - pass --apply)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
