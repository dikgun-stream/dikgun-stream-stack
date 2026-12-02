#!/usr/bin/env python3
"""Instantiate candidate modules and grep factory source for stream/popout strings."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = {};
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }
if (!req) return out;

// ---- 1. instantiate modules whose source mentions the internals -------------
const ids = ['197832', '588224', '772800', '616740', '408399', '232210',
             '903137', '296216', '26741', '40389', '88519', '166444',
             '2967', '5206', '10394', '28499', '30492', '43136'];
out.modules = {};
for (const id of ids) {
  try {
    const e = req(id);
    let keys = null;
    try { keys = e && (typeof e === 'object' || typeof e === 'function') ? Object.keys(e).slice(0, 70) : null; } catch { }
    out.modules[id] = { t: typeof e, keys };
  } catch (err) {
    out.modules[id] = { error: String(err).slice(0, 160) };
  }
}

// ---- 2. source grep: popout routes + stream UI labels -----------------------
const patterns = ['/popout', 'popout/', 'POPOUT', 'popoutWindow', 'streamPopout',
                  'Watch Stream', 'Stream Volume', 'Mute Stream', 'streamVolume',
                  'muteStream', 'Watch All', 'Watch all', 'stream grid',
                  'Grid View', 'grid view'];
out.sourceHits = {};
for (const pat of patterns) {
  const hits = [];
  for (const id of Object.keys(req.m)) {
    let s = '';
    try { s = String(req.m[id]); } catch { }
    const i = s.indexOf(pat);
    if (i >= 0) {
      hits.push({ id, ctx: s.slice(Math.max(0, i - 150), i + 220) });
      if (hits.length >= 8) break;
    }
  }
  out.sourceHits[pat] = hits;
}
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:3000])
        return 1
    print(json.dumps(res["value"], indent=2)[:60000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
