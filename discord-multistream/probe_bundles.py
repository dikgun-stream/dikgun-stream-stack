#!/usr/bin/env python3
"""Which bundle/chunk is this session running, and are popout modules loaded?"""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = {};
out.resources = performance.getEntriesByType('resource')
  .map(e => e.name)
  .filter(n => /\.js(\?|$)/.test(n))
  .slice(-25);
out.webBundles = out.resources.filter(n => /\/assets\/web\.[0-9a-f]+\.js/.test(n));
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return { err: String(e) }; }
out.mCount = Object.keys(req.m || {}).length;
const terms = ['handleOpenChannelCallPopout', 'POPOUT_WINDOW_CLOSE', 'POPOUT_WINDOW_OPEN',
               'DISCORD_CALL_TILE_POPOUT', 'CHANNEL_CALL_POPOUT_WINDOW_OPEN',
               'PopoutWindowCallTile', 'STREAM_START', 'getDesktopCaptureSources'];
out.hits = {};
for (const t of terms) {
  let n = 0; const ids = [];
  for (const id of Object.keys(req.m || {})) {
    let s = '';
    try { s = String(req.m[id]); } catch { continue; }
    if (s.includes(t)) { n++; if (ids.length < 5) ids.push(id); }
  }
  out.hits[t] = { n, ids };
}
// chunk ids referenced by the runtime's known chunk loader (req.u map keys)
try {
  const src = String(req.u || '');
  out.chunkMapSize = (src.match(/\d+:"[0-9a-f]+"/g) || []).length;
  out.chunkMapSample = (src.match(/\d+:"[0-9a-f]+"/g) || []).slice(0, 5);
} catch (e) { out.chunkMapErr = String(e); }
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=120)
    val = res.get("value") if res.get("ok") else res
    print(json.dumps(val, indent=2)[:9000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
