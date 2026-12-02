#!/usr/bin/env python3
"""Minimal Chrome DevTools Protocol client for the Discord desktop renderer.

Same pattern this machine already uses to drive TikTok LIVE Studio
(rev/livestudio/lsclient.py): HTTP /json/list for targets, one websocket per
call, Runtime.evaluate on the page. Discord is an Electron app, so every popout
window is its own CDP target, which is exactly what the stream wall needs.

Discord must be started with --remote-debugging-port (launch-discord-debug.ps1
puts the flag on the process; install-cdp-autostart.ps1 makes that permanent).
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.request
from pathlib import Path

DEFAULT_PORT = int(os.environ.get("DISCORD_CDP_PORT", "9333"))
APP_MARKER = "discord.com/app"


def _devtools_active_port() -> int | None:
    """Port chosen by Chromium when launched with --remote-debugging-port=0."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    p = Path(appdata) / "discord" / "DevToolsActivePort"
    try:
        first = p.read_text(encoding="utf-8").splitlines()[0].strip()
        return int(first)
    except Exception:
        return None


def port() -> int:
    """CDP port: env override, else DevToolsActivePort, else the default."""
    if os.environ.get("DISCORD_CDP_PORT"):
        return int(os.environ["DISCORD_CDP_PORT"])
    return _devtools_active_port() or DEFAULT_PORT


def targets(p: int | None = None) -> list[dict]:
    p = p or port()
    with urllib.request.urlopen(f"http://127.0.0.1:{p}/json/list", timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def pages(p: int | None = None) -> list[dict]:
    return [t for t in targets(p) if t.get("type") == "page"]


def main_target(p: int | None = None) -> dict:
    """The main Discord window (not a popout, not a devtools target)."""
    candidates = [t for t in pages(p) if "popout" not in (t.get("url") or "")]
    for t in candidates:
        if "discord.com/channels" in (t.get("url") or "") or APP_MARKER in (t.get("url") or ""):
            return t
    if len(candidates) == 1:
        return candidates[0]
    raise RuntimeError("Discord main window not found - is Discord running with CDP?")


def popout_targets(p: int | None = None) -> list[dict]:
    return [t for t in pages(p) if "popout" in (t.get("url") or "")]


async def _send(ws_url: str, method: str, params: dict | None, timeout: float) -> dict:
    import websockets

    async with websockets.connect(
        ws_url, max_size=64 * 1024 * 1024, open_timeout=timeout,
        ping_interval=None,
    ) as ws:
        await ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
            if msg.get("id") == 1:
                return msg


def screenshot(page: dict, path: str, timeout: float = 30.0) -> str:
    """Capture a PNG of a page target (same as devtools' screenshot)."""
    import base64
    from pathlib import Path as _Path

    msg = asyncio.run(_send(page["webSocketDebuggerUrl"], "Page.captureScreenshot",
                            {"format": "png"}, timeout))
    data = msg.get("result", {}).get("data")
    if not data:
        raise RuntimeError(f"screenshot failed: {msg.get('error')}")
    out = _Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(base64.b64decode(data))
    return str(out)


async def _evaluate(ws_url: str, expression: str, timeout: float) -> dict:
    import websockets

    async with websockets.connect(
        ws_url, max_size=64 * 1024 * 1024, open_timeout=timeout,
        ping_interval=None,
    ) as ws:
        await ws.send(json.dumps({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
                "timeout": int(timeout * 1000),
            },
        }))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
            if msg.get("id") != 1:
                continue
            res = msg.get("result", {})
            if "exceptionDetails" in res:
                det = res["exceptionDetails"]
                desc = ""
                try:
                    desc = det.get("exception", {}).get("description", "")
                except Exception:
                    pass
                return {"ok": False, "stage": "js",
                        "error": f"{det.get('text')} {desc}"[:600]}
            r = res.get("result", {})
            return {"ok": True, "value": r.get("value", r.get("description"))}


def js(body: str) -> str:
    """Wrap a statement body (use `return`) in an async IIFE with error capture."""
    return ("(async()=>{try{const r=await (async()=>{" + body + "})();"
            "return JSON.stringify({ok:true,v:r===undefined?null:r});"
            "}catch(e){return JSON.stringify({ok:false,error:String(e&&e.message||e).slice(0,600)})}})()")


async def call_async(page: dict, body: str, timeout: float = 45.0) -> dict:
    raw = await _evaluate(page["webSocketDebuggerUrl"], js(body), timeout)
    if not raw.get("ok"):
        return raw
    val = raw.get("value")
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
        except json.JSONDecodeError:
            return {"ok": True, "value": val}
        if isinstance(parsed, dict) and "v" in parsed and "value" not in parsed:
            parsed["value"] = parsed.pop("v")
        return parsed
    return {"ok": True, "value": val}


def call(body: str, page: dict | None = None, timeout: float = 45.0) -> dict:
    return asyncio.run(call_async(page or main_target(), body, timeout))


def run_expression(expr: str, page: dict | None = None, timeout: float = 30.0) -> dict:
    """Evaluate a raw expression (sync) in the page."""
    return asyncio.run(_evaluate((page or main_target())["webSocketDebuggerUrl"], expr, timeout))


def _browser_ws(p: int | None = None) -> str:
    p = p or port()
    with urllib.request.urlopen(f"http://127.0.0.1:{p}/json/version", timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))["webSocketDebuggerUrl"]


async def _send_browser(method: str, params: dict | None, timeout: float, p: int | None = None) -> dict:
    import websockets

    async with websockets.connect(
        _browser_ws(p), max_size=64 * 1024 * 1024, open_timeout=timeout,
        ping_interval=None,
    ) as ws:
        await ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
            if msg.get("id") == 1:
                return msg


def browser(method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
    """Call a browser-level CDP method on a page target."""
    msg = asyncio.run(_send_browser(method, params, timeout))
    if "error" in msg:
        raise RuntimeError(f"{method}: {msg['error'].get('message', msg['error'])}")
    return msg.get("result", {})


def window_for_target(target_id: str) -> dict:
    """Browser.getWindowForTarget -> {windowId, bounds}."""
    return browser("Browser.getWindowForTarget", {"targetId": target_id})


def set_window_bounds(window_id: int, left: int, top: int, width: int, height: int) -> None:
    browser("Browser.setWindowBounds", {
        "windowId": window_id,
        "bounds": {"left": left, "top": top, "width": width, "height": height,
                   "windowState": "normal"},
    })


def close_target(target_id: str) -> None:
    try:
        browser("Target.closeTarget", {"targetId": target_id})
    except Exception:
        pass


def page_key(target: dict) -> str:
    """The DISCORD_* popout key travels in the window name."""
    try:
        res = run_expression("window.name", page=target, timeout=10)
        return (res.get("result", {}) or {}).get("value") or ""
    except Exception:
        return ""


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: cdp.py targets | eval <expression>")
        return 1
    cmd = sys.argv[1]
    if cmd == "targets":
        for t in targets():
            print(f"[{t.get('type'):8}] {t.get('title','')[:60]!r} {t.get('url','')[:90]}")
        return 0
    if cmd == "eval" and len(sys.argv) > 2:
        print(json.dumps(run_expression(sys.argv[2]), indent=2)[:6000])
        return 0
    print("unknown command")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
