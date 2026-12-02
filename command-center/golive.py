#!/usr/bin/env python3
"""Drive TikTok LIVE Studio's Go LIVE flow over CDP (the app's own UI).

LIVE Studio exposes no service method to start a live; the flow lives in the
studio UI. Measured in the current build (English UI, studio view, 1580x900
window) on 2026-12-02:

    "Lets Go LIVE!<game>"        top centre      opens the pre-live panel
    textarea[placeholder="Add title"]            title field in that panel
    "Go LIVE" <button class=tt-live-ButtonV4 live-btn-*>   bottom right
    "Save" / "Cancel"                             the panel's own buttons

IMPORTANT: "Go LIVE" and "Lets Go LIVE" strings also exist in HIDDEN DOM nodes
(upgraded header widgets), so every target check walks ancestors for
display:none / visibility:hidden / opacity:0 - a naive rect check matches the
hidden nodes and reports success without the panel ever opening.

Every step is a REAL CDP click (Input.dispatchMouseEvent). Targets are
re-located on each call and nothing is clicked blind.
"""

from __future__ import annotations

import argparse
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
TITLE_JS = "textarea[placeholder='Add title'], textarea"

# shared JS: visible = has area, on screen, and no ancestor hides it
_VIS = """
const vis = (e) => {
  if (!e) return false;
  const r = e.getBoundingClientRect();
  if (r.width < 2 || r.height < 2) return false;
  if (r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return false;
  let p = e;
  while (p && p !== document.body) {
    const s = getComputedStyle(p);
    if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity || 1) < 0.05) return false;
    p = p.parentElement;
  }
  return true;
};
"""


def _eval(expr: str):
    r = ls.eval_probe(expr)
    v = r.get("value")
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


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


def find_text(text: str, contains: bool = False, min_w: int = 24,
              bottom_half: bool = False, max_w: int = 0) -> list[dict]:
    """Visible elements whose trimmed text matches (exact or substring)."""
    extra = "if (r.top + r.height / 2 < innerHeight * 0.5) continue;" if bottom_half else ""
    probe = f"""(() => {{
      {_VIS}
      const out = [];
      for (const el of document.querySelectorAll('button, div, span, a')) {{
        if (!vis(el)) continue;
        const t = (el.textContent || '').trim();
        const hit = {json.dumps(text)} === t || ({json.dumps(contains)} && t.includes({json.dumps(text)}));
        if (!hit) continue;
        const r = el.getBoundingClientRect();
        {extra}
        if (r.width >= {min_w} && r.height > 0{(" && r.width <= " + str(max_w)) if max_w else ""}) {{
          out.push({{text: t.slice(0, 60), tag: el.tagName, x: Math.round(r.left + r.width/2),
                     y: Math.round(r.top + r.height/2), w: Math.round(r.width), h: Math.round(r.height)}});
        }}
      }}
      return out;
    }})()"""
    v = _eval(probe)
    return v if isinstance(v, list) else []


def panel_open() -> bool:
    """The pre-live panel is open (its title textarea is visible)."""
    v = _eval(f"""(() => {{ {_VIS}
      for (const el of document.querySelectorAll({json.dumps(TITLE_JS)})) {{
        if (vis(el)) return true;
      }}
      return false;
    }})()""")
    return bool(v)


def _wait_panel(timeout_s: float = 20.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if panel_open():
            return True
        time.sleep(0.7)
    return False


def panel_snapshot() -> dict:
    """What the pre-live panel currently shows (safe read, no clicks)."""
    probe = f"""(() => {{ {_VIS}
      const out = {{title: null, go_live: null, close: null}};
      for (const el of document.querySelectorAll({json.dumps(TITLE_JS)})) {{
        if (!vis(el)) continue;
        const r = el.getBoundingClientRect();
        out.title = {{value: (el.value || '').slice(0, 120),
                      max: el.getAttribute('maxlength') || '',
                      x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2)}};
        break;
      }}
      for (const el of document.querySelectorAll('button')) {{
        if (!vis(el)) continue;
        const t = (el.textContent || '').trim();
        const r = el.getBoundingClientRect();
        if (/^go live$/i.test(t) && r.top > innerHeight * 0.5) {{
          out.go_live = {{x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2),
                          w: Math.round(r.width), h: Math.round(r.height), disabled: !!el.disabled}};
        }}
        if (/^cancel$/i.test(t)) {{
          out.close = {{x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2)}};
        }}
      }}
      return out;
    }})()"""
    v = _eval(probe)
    return v if isinstance(v, dict) else {}


def _enter_studio() -> None:
    try:
        import livestudio_rebuild as rebuild
        for _ in range(3):
            if rebuild.ensure_studio_view():
                return
            time.sleep(1.5)
    except Exception:
        pass


def prepare(title: str = "", timeout_s: float = 25.0) -> bool:
    """Open the pre-live panel and optionally set the title. NEVER goes live."""
    _enter_studio()
    time.sleep(0.8)
    if not panel_open():
        raw = find_text("Lets Go LIVE", contains=True, max_w=520)
        # wrapper containers inherit the text, so prefer real BUTTON elements
        # and the tightest match (a page-sized div would click the canvas)
        buttons = [b for b in raw if str(b.get("tag", "")).upper() == "BUTTON" and b.get("w", 0) >= 60]
        if not buttons:
            buttons = [b for b in raw if 60 <= b.get("w", 0) <= 520]
        if not buttons:
            return False
        b = min(buttons, key=lambda x: x.get("w", 0))
        click(b["x"], b["y"])
    if not _wait_panel(timeout_s):
        return False
    if title:
        return set_title(title)
    return True


def set_title(title: str) -> bool:
    """Set the pre-live title on the real textarea; verifies the read-back."""
    fields = _eval(f"""(() => {{ {_VIS}
      const out = [];
      for (const el of document.querySelectorAll({json.dumps(TITLE_JS)})) {{
        if (!vis(el)) continue;
        const r = el.getBoundingClientRect();
        out.push({{tag: el.tagName, x: Math.round(r.left + r.width/2),
                   y: Math.round(r.top + r.height/2), w: Math.round(r.width)}});
      }}
      return out;
    }})()""")
    if not isinstance(fields, list) or not fields:
        return False
    f = fields[0]
    click(f["x"], f["y"])
    time.sleep(0.4)
    title = title[:32]   # the panel's textarea is maxlength=32
    code = (f"(() => {{ const el = document.activeElement;"
            f"if (!el || el.tagName !== 'TEXTAREA') {{ const t = document.querySelector({json.dumps(TITLE_JS)});"
            f"if (!t) return 'no-field'; t.focus(); }}"
            f"const el2 = document.activeElement;"
            f"const proto = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value');"
            f"proto.set.call(el2, {json.dumps(title)});"
            f"el2.dispatchEvent(new Event('input', {{bubbles: true}}));"
            f"el2.dispatchEvent(new Event('change', {{bubbles: true}}));"
            f"return el2.value; }})()")
    got = _eval(code)
    return isinstance(got, str) and got.strip() == title.strip()


def close() -> bool:
    """Close the pre-live panel without starting anything."""
    if not panel_open():
        return True
    snap = panel_snapshot()
    candidates = []
    if snap.get("close"):
        candidates.append(snap["close"])
    for b in find_text("Cancel", contains=False):
        candidates.append({"x": b["x"], "y": b["y"]})
    for c in candidates:
        click(c["x"], c["y"])
        time.sleep(1.5)
        if not panel_open():
            return True
    return not panel_open()


def start(timeout_s: float = 20.0) -> bool:
    """Click the panel's own GO LIVE button (this really starts the broadcast)."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        snap = panel_snapshot()
        btn = snap.get("go_live")
        if btn:
            if btn.get("disabled"):
                time.sleep(1.0)
                continue
            click(btn["x"], btn["y"])
            time.sleep(4.0)
            return True
        time.sleep(1.0)
    return False


def status() -> dict:
    return {"panel_open": panel_open(), "snapshot": panel_snapshot()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--start", action="store_true")
    ap.add_argument("--close", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--title", default="")
    args = ap.parse_args()
    if args.prepare:
        print(f"  prepare (title={args.title!r}):", prepare(args.title))
        print(f"  status: {json.dumps(status())}")
    elif args.close:
        print("  close:", close())
    elif args.start:
        print("  start:", start())
    else:
        print(json.dumps(status(), indent=2))
