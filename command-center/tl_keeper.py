#!/usr/bin/env python3
"""TL keeper - run TikTok LIVE Studio headless-ish (debug) as a managed app.

The dashboard owns TL's lifecycle: launch with the debugging port, wait for CDP,
find scene ids from the persisted store, and refresh the cloudflared tunnel when
its quick-tunnel hostname expires (it does, roughly daily).

Launching needs UAC (TL runs elevated). When the dashboard runs elevated too
(Streamer-Mode does), the child inherits elevation and no prompt appears.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TIKTOK = REPO / "tiktok"
STATE = TIKTOK / "tiktok-overlays.json"
CDP = "http://127.0.0.1:9222"
LAUNCH_PS1 = TIKTOK / "launch-debug.ps1"
CLOUDFLARED = Path(os.environ.get("CLOUDFLARED", r"C:\Users\JR\rev\livestudio\cloudflared.exe"))


def cdp_up(timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{CDP}/json/version", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_running(timeout_s: float = 170.0) -> dict:
    """Make sure TL runs with the debug port; returns status."""
    if cdp_up():
        return {"ok": True, "already": True}
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(LAUNCH_PS1)], timeout=60)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if cdp_up():
            return {"ok": True, "already": False}
        time.sleep(3)
    return {"ok": False, "error": "TL did not expose CDP in time (UAC declined?)"}


def scene_id(name: str) -> str | None:
    store = os.path.join(os.environ["APPDATA"], "TikTok LIVE Studio", "TTStore", "services.json")
    try:
        d = json.loads(open(store, encoding="utf-8-sig").read())["SourceService"]["state"]
        for s in d.get("scenes", []):
            if str(s.get("name")) == name:
                return str(s.get("id"))
    except Exception:
        return None
    return None


def refresh_tunnel(timeout_s: float = 90.0) -> dict:
    """Kill the old quick tunnel and start a fresh one (HTTP/2)."""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force"],
                   timeout=30)
    time.sleep(2)
    log_path = os.path.join(os.environ["TEMP"], "cc_tunnel.log")
    err_path = os.path.join(os.environ["TEMP"], "cc_tunnel.err")
    for p in (log_path, err_path):
        try:
            os.remove(p)
        except OSError:
            pass
    with open(os.path.join(os.environ["TEMP"], "cc_tunnel.out"), "w") as fnull:
        subprocess.Popen([str(CLOUDFLARED), "tunnel", "--protocol", "http2",
                          "--url", "http://127.0.0.1:7480", "--no-autoupdate",
                          "--logfile", log_path],
                         stdout=fnull, stderr=subprocess.STDOUT)
    import re
    url = None
    deadline = time.time() + timeout_s
    while time.time() < deadline and not url:
        time.sleep(2)
        for p in (log_path, err_path):
            try:
                text = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", text)
            if m:
                url = m.group(0)
                break
    if not url:
        return {"ok": False, "error": "no tunnel URL after %ss" % timeout_s}
    try:
        st = json.loads(STATE.read_text(encoding="utf-8-sig"))
    except Exception:
        st = {}
    st["url"] = url
    STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")
    rev = Path(r"C:\Users\JR\rev\livestudio\tiktok-overlays.json")
    try:
        rev.write_text(json.dumps(st, indent=2), encoding="utf-8")
    except Exception:
        pass
    return {"ok": True, "url": url}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--relaunch", action="store_true")
    ap.add_argument("--tunnel", action="store_true")
    args = ap.parse_args()
    if args.tunnel:
        print(json.dumps(refresh_tunnel()))
    elif args.relaunch:
        print(json.dumps(ensure_running()))
    else:
        print(json.dumps({"cdp": cdp_up()}))
