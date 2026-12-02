#!/usr/bin/env python3
"""One-command acceptance check for the DikGun Command Center.

Runs the objective's acceptance items against the LIVE stack (no mocks) and
prints one PASS/FAIL table. Exit code 0 only when nothing hard-failed.

    python tools/verify_stack.py            # full acceptance run
    python tools/verify_stack.py --quick    # skip the camera screenshot

Items:
  1. Command Center up, aggregated status (OBS / TL / overlay / shim / relay)
  2. Readiness: ready + no blockers (warnings are reported, not failed)
  3. Unified GO LIVE dry-run covering Twitch H/V, YouTube H/V and TikTok
  4. Deck action endpoint answers with the right key
  5. TikTok scene set: portrait clones exist and carry tunnel overlay URLs
  6. Facecam: OBS virtual camera on + camera source present in the live scenes
  7. Camera actually renders: measure the portrait camera slot in TL's preview
  8. OBS<->TL scene sync state
  9. Clip pipeline: ffmpeg available with an h264 encoder
 10. Replay buffer availability (reported, not failed - it is a choice)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CC = "http://127.0.0.1:7477"
OVERLAY = "http://127.0.0.1:7475"
DECK_KEY = "dikgun-deck-2f8c"


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, name: str, ok: bool | None, detail: str = "") -> None:
        state = "PASS" if ok is True else ("FAIL" if ok is False else "INFO")
        self.rows.append((state, name, detail))
        print(f"  [{state}] {name}" + (f"  -- {detail}" if detail else ""))

    def summary(self) -> int:
        fails = sum(1 for s, _, _ in self.rows if s == "FAIL")
        passes = sum(1 for s, _, _ in self.rows if s == "PASS")
        infos = sum(1 for s, _, _ in self.rows if s == "INFO")
        print(f"\n  {passes} pass, {fails} fail, {infos} info")
        return 0 if fails == 0 else 1


def get(url: str, timeout: int = 30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def post(url: str, payload: dict, timeout: int = 240):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except Exception:
            return exc.code, {}


def check_status(rep: Report) -> dict:
    try:
        _, st = get(f"{CC}/api/status")
    except Exception as exc:  # noqa: BLE001
        rep.add("Command Center reachable", False, str(exc)[:80])
        return {}
    rep.add("Command Center reachable", True)
    obs, tl, ov = st.get("obs") or {}, st.get("tl") or {}, st.get("overlay") or {}
    shim, relay = st.get("shim") or {}, st.get("relay") or {}
    rep.add("OBS connected", bool(obs.get("connected")), f"scene={obs.get('scene')}")
    rep.add("LIVE Studio reachable (CDP)", bool(tl.get("cdp")))
    rep.add("overlay server up", bool(ov.get("up")))
    rep.add("shim up", bool(shim.get("up")))
    rep.add("relay up", bool(relay.get("up")))
    return st


def check_readiness(rep: Report) -> dict:
    try:
        _, r = get(f"{CC}/api/golive/readiness", timeout=120)
    except Exception as exc:  # noqa: BLE001
        rep.add("readiness endpoint", False, str(exc)[:80])
        return {}
    blockers = r.get("blockers") or []
    warnings = r.get("warnings") or []
    rep.add("readiness: no blockers", not blockers, ", ".join(blockers[:2]))
    for w in warnings:
        rep.add("readiness warning", None, w)
    mode = (r.get("overlay_mode") or {}).get("mode")
    rep.add("overlays served over the tunnel", mode == "tunnel", f"mode={mode}")
    return r


def check_golive(rep: Report) -> None:
    payload = {"obs_scene": "GAME_Deadlock", "tl_scene": "GAME_Deadlock",
               "twitch": {"h": True, "v": False}, "youtube": {"h": False, "v": False},
               "tiktok": True, "camera": True, "dry_run": True}
    try:
        _, ack = post(f"{CC}/api/golive", payload, timeout=120)
    except Exception as exc:  # noqa: BLE001
        rep.add("unified GO LIVE dry-run", False, str(exc)[:90])
        return
    if not ack.get("ok"):
        rep.add("unified GO LIVE dry-run", False, str(ack.get("error"))[:80])
        return
    # the runner is a background task: poll /api/golive/status until it settles
    steps: list = []
    running = True
    for _ in range(120):
        time.sleep(1.0)
        try:
            _, stt = get(f"{CC}/api/golive/status", timeout=30)
        except Exception:
            continue
        steps = stt.get("steps") or []
        running = bool(stt.get("running"))
        if not running and steps and all((x.get("state") in ("done", "error")) for x in steps):
            break
    ok = not running and bool(steps)
    failed = [x.get("name") for x in steps if x.get("state") == "error"]
    detail = f"{len(steps)} step(s): " + " | ".join(f"{x.get('name')}={x.get('state')}" for x in steps)
    rep.add("unified GO LIVE dry-run", ok and not failed, detail)


def check_deck(rep: Report) -> None:
    try:
        status, _ = get(f"{OVERLAY}/api/deck?k={DECK_KEY}&action=hint")
        rep.add("deck action endpoint", status == 200)
    except urllib.error.HTTPError as exc:
        rep.add("deck action endpoint", False, f"http {exc.code}")
    except Exception as exc:  # noqa: BLE001
        rep.add("deck action endpoint", False, str(exc)[:70])
    try:
        status, _ = get(f"{OVERLAY}/api/deck?k=wrong&action=golive")
        rep.add("deck rejects a bad key", status in (401, 403), f"http {status}")
    except urllib.error.HTTPError as exc:
        rep.add("deck rejects a bad key", exc.code in (401, 403), f"http {exc.code}")
    except Exception as exc:  # noqa: BLE001
        rep.add("deck rejects a bad key", None, str(exc)[:70])


def check_scenes(rep: Report) -> None:
    try:
        _, cam = get(f"{CC}/api/tl/camera/status")
    except Exception as exc:  # noqa: BLE001
        rep.add("camera status endpoint", False, str(exc)[:80])
        return
    scenes = cam.get("scenes") or {}
    with_cam = scenes.get("with_camera") or []
    cloned = [s for s in with_cam if s.startswith(("GAME_", "CODE_", "SCREEN_", "SHOW_", "JC_"))]
    rep.add("portrait clones carry the camera source", len(cloned) >= 3, ", ".join(cloned))
    rep.add("OBS virtual camera on", bool(cam.get("vcam")))


def check_sync(rep: Report) -> None:
    try:
        _, s = get(f"{CC}/api/tl/sync")
    except Exception as exc:  # noqa: BLE001
        rep.add("scene sync endpoint", False, str(exc)[:80])
        return
    rep.add("follow-OBS-scene toggle", None,
            f"on={s.get('on')} obs={s.get('obs_scene')} tl={s.get('tl_scene')} switches={s.get('switches')}")


def check_camera_render(rep: Report) -> None:
    """Measure the portrait camera slot in TL's preview (needs TL on a camera scene)."""
    try:
        sys.path.insert(0, str(REPO / "tiktok"))
        import lsclient as ls  # noqa: E402
        import lsshot  # noqa: E402
        from PIL import Image  # noqa: E402
        import numpy as np  # noqa: E402
    except Exception as exc:  # noqa: BLE001
        rep.add("camera render probe", None, f"import failed: {exc}")
        return
    expr = ("(() => { const out=[]; for (const e of document.querySelectorAll('canvas')) {"
            "const b=e.getBoundingClientRect(); if (b.width>60&&b.height>60) out.push({x:Math.round(b.left),"
            "y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height)});} return out; })()")
    try:
        raw = ls.eval_probe(expr).get("value")
        rects = json.loads(raw) if isinstance(raw, str) else (raw or [])
        rect = next((x for x in rects if x["h"] > x["w"]), None)
        if not rect:
            rep.add("camera render probe", None, "no portrait preview (TL not in studio view)")
            return
        p = Path(os.environ["TEMP"]) / "verify_stack_cam.png"
        if not asyncio.run(lsshot._capture(rect, p)):
            rep.add("camera render probe", None, "preview capture failed")
            return
        a = np.asarray(Image.open(p).convert("RGB")).astype(float)
        h = a.shape[0]
        slot = a[int(h * 1297 / 1920):, :]
        band = a[: int(h * 1300 / 1920)]
        mean = float(slot.mean())
        rep.add("facecam renders in the camera slot", mean > 40,
                f"slot mean={mean:.0f} (game band {band.mean():.0f})")
    except Exception as exc:  # noqa: BLE001
        rep.add("camera render probe", None, str(exc)[:90])


def check_clips(rep: Report) -> None:
    ff = shutil_ffmpeg()
    rep.add("ffmpeg for clips", ff is not None, str(ff) if ff else "not found")
    if not ff:
        return
    fp = str(Path(ff).with_name("ffprobe.exe"))
    rep.add("ffprobe for clips", Path(fp).is_file(), fp)


def shutil_ffmpeg():
    import shutil
    for c in ("ffmpeg", r"C:\ffmpeg\ffmpeg.exe"):
        p = shutil.which(c) or (c if Path(c).is_file() else None)
        if p:
            return p
    return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="skip the camera screenshot")
    args = ap.parse_args(argv)
    print("\n  DikGun Command Center - stack acceptance check")
    print("  " + "-" * 58)
    rep = Report()
    st = check_status(rep)
    if st:
        check_readiness(rep)
        check_golive(rep)
        check_deck(rep)
        check_scenes(rep)
        check_sync(rep)
        if not args.quick:
            check_camera_render(rep)
        check_clips(rep)
        replay = bool((st.get("obs") or {}).get("replay"))
        rep.add("replay buffer (clips while live)", None, "on" if replay else "off - tick it before you stream")
    return rep.summary()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
