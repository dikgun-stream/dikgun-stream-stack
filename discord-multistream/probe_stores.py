#!/usr/bin/env python3
"""Try to load Discord's Flux stores by numeric module id and report their API."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = { modules: {}, found: {} };
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }
if (!req) return out;

const ids = ['197832', '232210', '903137', '296216', '588224', '772800', '616740',
             '408399', '26741', '40389', '88519', '166444', '2967', '5206',
             '10394', '28499', '30492', '43136'];
for (const id of ids) {
  try {
    const e = req(+id);
    let keys = [];
    try { keys = e && (typeof e === 'object' || typeof e === 'function') ? Object.keys(e).slice(0, 80) : []; } catch { }
    out.modules[id] = { t: typeof e, keys };
  } catch (err) {
    out.modules[id] = { error: String(err).slice(0, 120) };
  }
}

// find stores by distinctive method names, regardless of which module owns them
const methodNames = ['getChannel', 'getGuilds', 'getGuild', 'getVoiceChannelId',
                     'getVoiceStatesForChannel', 'getVoiceStateForUser',
                     'getStreamForUser', 'getActiveStreamForUser',
                     'getAllActiveStreams', 'getCurrentUser'];
const byMethod = {};
for (const name of methodNames) {
  byMethod[name] = [];
  for (const id of Object.keys(req.m)) {
    let s = '';
    try { s = String(req.m[id]); } catch { continue; }
    if (!s.includes(name)) continue;
    try {
      const e = req(+id);
      if (e && (typeof e === 'object' || typeof e === 'function') && typeof e[name] === 'function') {
        byMethod[name].push(id);
        if (byMethod[name].length >= 6) break;
      }
    } catch { }
  }
}
out.found = byMethod;
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:2000])
        return 1
    val = res["value"]
    print("=== candidate modules ===")
    for mid, info in val.get("modules", {}).items():
        if info.get("error"):
            print(f"  {mid}: ERROR {info['error']}")
        else:
            print(f"  {mid}: {info['t']} keys={info.get('keys')}")
    print("\n=== modules that directly expose the methods ===")
    for name, ids in val.get("found", {}).items():
        print(f"  {name:26} {ids}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
