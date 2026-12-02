#!/usr/bin/env python3
"""Open the Discord call popout via its own action API, inspect it, screenshot it."""
from __future__ import annotations

import json
import time
from pathlib import Path

import cdp

OUT = Path(__file__).resolve().parent / "scratch" / "popout-live"

OPEN_JS = r"""
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return { err: String(e) }; }

// locate the popout dispatch API module by its stable strings, and instantiate
// it directly (the module cache is not reliable for direct requires here).
let apiId = null;
for (const id of Object.keys(req.m || {})) {
  let s = '';
  try { s = String(req.m[id]); } catch { continue; }
  if (s.includes('CHANNEL_CALL_POPOUT_WINDOW_OPEN') && s.includes('POPOUT_WINDOW_CLOSE')) { apiId = id; break; }
}
if (!apiId) return { err: 'popout api module not loaded' };
const mod = { exports: {} };
try { req.m[apiId](mod, mod.exports, req); } catch (e) { return { err: 'instantiate: ' + String(e), apiId }; }
const api = mod.exports;
const fnNames = Object.keys(api);

const channelId = location.pathname.split('/').filter(Boolean).pop();
const before = [];
const result = { apiId, fnNames, channelId, called: false };
try {
  // d8 = CHANNEL_CALL_POPOUT_WINDOW_OPEN
  const opener = api.d8 || api.default || null;
  if (typeof opener === 'function') {
    opener({ id: channelId, type: 2, guild_id: location.pathname.split('/')[2] });
    result.called = true;
  } else {
    result.err = 'no d8 export; exports=' + JSON.stringify(fnNames);
  }
} catch (e) { result.err = 'dispatch: ' + String(e); }
return result;
"""

CLOSE_JS = r"""
let req = null;
webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
webpackChunkdiscord_app.pop();
let apiId = null;
for (const id of Object.keys(req.m || {})) {
  let s = '';
  try { s = String(req.m[id]); } catch { continue; }
  if (s.includes('CHANNEL_CALL_POPOUT_WINDOW_OPEN') && s.includes('POPOUT_WINDOW_CLOSE')) { apiId = id; break; }
}
if (!apiId) return { err: 'api module gone' };
const mod = { exports: {} };
req.m[apiId](mod, mod.exports, req);
const api = mod.exports;
api.close('DISCORD_CHANNEL_CALL_POPOUT');
return { closed: true };
"""

INSPECT_JS = r"""
const out = { href: location.href, name: window.name, title: document.title };
out.bodyLen = document.body ? document.body.innerHTML.length : -1;
out.roots = [...document.querySelectorAll('body > *')].map(e => ({ tag: e.tagName, id: e.id, cls: String(e.className).slice(0, 120) }));
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))].slice(0, 80);
out.buttons = [...new Set([...document.querySelectorAll('button')].map(b => (b.getAttribute('aria-label') || b.textContent || '').trim()).filter(Boolean))].slice(0, 60);
out.roles = {};
for (const e of document.querySelectorAll('[role]')) {
  const r = e.getAttribute('role'); out.roles[r] = (out.roles[r] || 0) + 1;
}
out.videos = [...document.querySelectorAll('video')].map(v => ({ cls: v.className, muted: v.muted, vol: v.volume, w: v.videoWidth }));
out.callTiles = [...document.querySelectorAll('[class*="callTile" i],[class*="tile" i]')].slice(0, 20).map(e => ({
  tag: e.tagName, cls: String(e.className).slice(0, 200), role: e.getAttribute('role'), label: e.getAttribute('aria-label')
}));
out.textSample = (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').slice(0, 300);
return out;
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    main_t = cdp.main_target()
    opened = cdp.call(OPEN_JS, page=main_t, timeout=60)
    print("open:", json.dumps(opened)[:1500])
    time.sleep(3)

    pages = [t for t in cdp.pages() if "popout" in (t.get("url") or "")]
    print("popout targets:", [(t.get("title"), t.get("url")) for t in pages])
    if not pages:
        print("NO POPOUT WINDOW APPEARED")
        return 2
    pop = pages[0]
    info = cdp.call(INSPECT_JS, page=pop, timeout=45)
    (OUT / "popout-inspect.json").write_text(json.dumps(info.get("value", info), indent=2)[:400000], encoding="utf-8")
    print("inspect:", json.dumps(info, indent=2)[:4000])
    try:
        p = cdp.screenshot(pop, str(OUT / "popout.png"))
        print("screenshot:", p)
    except Exception as exc:  # noqa: BLE001
        print("screenshot failed:", exc)

    closed = cdp.call(CLOSE_JS, page=main_t, timeout=30)
    print("close:", json.dumps(closed)[:400])
    time.sleep(1)
    print("remaining popouts:", len([t for t in cdp.pages() if "popout" in (t.get("url") or "")]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
