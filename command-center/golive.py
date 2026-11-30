#!/usr/bin/env python3
"""Drive TikTok LIVE Studio's Go LIVE flow over CDP (the app's own UI).

LIVE Studio exposes no service method to start a live; the flow lives in the
studio UI. Measured in the current build (English UI, studio view):

    "Lets Go LIVE!<game name>"   top centre      opens the pre-live panel
    title field                  in that panel  optional
    "Go LIVE"                    bottom right   starts the broadcast

Every step is a REAL CDP click (Input.dispatchMouseEvent), the same way the
studio-view helper enters the UI. Text targets are re-located on every call, so
window sizes / languages that change the text do not break positionally, and a
step is never clicked blind: the element must be found first.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import urllib.request
import websockets
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tiktok"))
import lsclient as ls  # noqa: E402

CDP_PORT = 9222


def _target() -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=10) as r:
        pages = [t for t in json.loads(r.read().decode()) if t.get("type") == "page"]
    for t in pages:
        if "/html/main/index.html" in (t.get("url") or ""):
            return t
    raise RuntimeError("studio main window not found - is TL running with CDP?")


async def _click(x: float, y: float) -> None:
    t = _target()
    async with websockets.connect(t["webSocketDebuggerUrl"], open_timeout=15) as ws:
        async def send(method, params):
            await ws.send(json.dumps({"id": 1, "method": method, "params": params}))
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=25))
                if m.get("id") == 1:
                    return m

        base = {"x": x, "y": y, "button": "left", "clickCount": 1}
        await send("Input.dispatchMouseEvent", {**base, "type": "mouseMoved", "buttons": 0})
        await send("Input.dispatchMouseEvent", {**base, "type": "mousePressed", "buttons": 1})
        await send("Input.dispatchMouseEvent", {**base, "type": "mouseReleased", "buttons": 0})


def click(x: float, y: float) -> None:
    asyncio.run(_click(x, y))


def find_text(text: str, contains: bool = False, min_w: int = 24) -> list[dict]:
    """All visible elements whose trimmed text matches (exact or substring)."""
    probe = f"""(() => {{
      const out = [];
      for (const el of document.querySelectorAll('button, div, span, a, input, textarea')) {{
        const t = (el.textContent || '').trim();
        const hit = {json.dumps(text)} === t || ({json.dumps(contains)} && t.includes({json.dumps(text)}));
        if (!hit) continue;
        const r = el.getBoundingClientRect();
        if (r.width >= {min_w} && r.height > 0) {{
          out.push({{text: t.slice(0, 60), tag: el.tagName, x: Math.round(r.left + r.width/2),
                     y: Math.round(r.top + r.height/2), w: Math.round(r.width), h: Math.round(r.height)}});
        }}
      }}
      return out;
    }})()"""
    r = ls.eval_probe(probe)
    v = r.get("value")
    return v if isinstance(v, list) else (json.loads(v) if isinstance(v, str) else [])


def _enter_studio() -> None:
    # reuse the proven studio-view entry (real click on the home screen)
    try:
        import livestudio_rebuild as rebuild
        for _ in range(3):
            if rebuild.ensure_studio_view():
                return
            time.sleep(1.5)
    except Exception:
        pass


def prepare(title: str = "", timeout_s: float = 20.0) -> bool:
    """Open the pre-live panel (and set the title when given). Does NOT start."""
    _enter_studio()
    time.sleep(1.0)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for btn in find_text("Lets Go LIVE", contains=True):
            click(btn["x"], btn["y"])
            time.sleep(2.5)
            panel = find_text("Go LIVE", contains=False)
            if panel:
                if title:
                    _set_title(title)
                return True
        time.sleep(1.5)
    return False


def start(timeout_s: float = 20.0) -> bool:
    """Click the bottom-right GO LIVE button (starts the broadcast)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        buttons = [b for b in find_text("Go LIVE", contains=False)
                   if b.get("y", 0) > 400]  # the start button sits low in the panel
        if buttons:
            b = buttons[0]
            click(b["x"], b["y"])
            time.sleep(3.0)
            return True
        time.sleep(1.5)
    return False


def _set_title(title: str) -> None:
    """Type into the pre-live title field (locate input/textarea near the top of the panel)."""
    probe = """(() => {
      const out = [];
      for (const el of document.querySelectorAll('input[type=text], textarea, input:not([type])')) {
        const r = el.getBoundingClientRect();
        if (r.width > 120 && r.height > 10) out.push({tag: el.tagName, x: Math.round(r.left + r.width/2),
                                                       y: Math.round(r.top + r.height/2), w: Math.round(r.width)});
      }
      return out;
    })()"""
    r = ls.eval_probe(probe)
    v = r.get("value")
    fields = v if isinstance(v, list) else (json.loads(v) if isinstance(v, str) else [])
    if not fields:
        return
    field = fields[0]
    click(field["x"], field["y"])
    time.sleep(0.4)
    # select-all + replace via CDP key events is fragile; use the page's own
    # input by dispatching text through Runtime.evaluate on the focused element
    code = (f"(() => {{ const el = document.activeElement;"
            f"if (!el || !(el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) return 'no-field';"
            f"const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;"
            f"setter.call(el, {json.dumps(title)});"
            f"el.dispatchEvent(new Event('input', {{bubbles: true}}));"
            f"return 'set'; }})()")
    ls.eval_probe(code)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--start", action="store_true")
    ap.add_argument("--title", default="")
    args = ap.parse_args()
    if args.prepare:
        print(f"  prepare (title={args.title!r}):", prepare(args.title))
    elif args.start:
        print(f"  start:", start())
    else:
        print("  go-live targets visible right now:")
        for b in find_text("Go LIVE", contains=False):
            print(f"    exact 'Go LIVE' at {b}")
        for b in find_text("Lets Go LIVE", contains=True):
            print(f"    'Lets Go LIVE…' at {b}")
