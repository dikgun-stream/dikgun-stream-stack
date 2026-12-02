#!/usr/bin/env python3
"""Find Discord Flux stores one export level deep (handles {A}, {default} wrappers)."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = { candidates: {}, deep: {} };
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }
if (!req) return out;

function slots(e) {
  const s = [];
  if (e == null) return s;
  if (typeof e === 'object' || typeof e === 'function') {
    for (const k of Object.keys(e)) {
      let v;
      try { v = e[k]; } catch { continue; }
      s.push([k, v]);
    }
  }
  return s;
}

const methodNames = ['getChannel', 'getGuilds', 'getGuild', 'getVoiceChannelId',
                     'getVoiceStatesForChannel', 'getVoiceStateForUser',
                     'getStreamForUser', 'getActiveStreamForUser',
                     'getAllActiveStreams', 'getCurrentUser', 'getUser'];

const hits = {};
for (const name of methodNames) hits[name] = [];

for (const id of Object.keys(req.m)) {
  let src = '';
  try { src = String(req.m[id]); } catch { continue; }
  const interesting = methodNames.filter(n => src.includes(n));
  if (!interesting.length) continue;
  let e;
  try { e = req(+id); } catch { continue; }
  for (const [k, v] of slots(e)) {
    if (v == null || (typeof v !== 'object' && typeof v !== 'function')) continue;
    for (const name of interesting) {
      if (typeof v[name] === 'function') {
        if (hits[name].length < 6) hits[name].push({ id, slot: k });
      }
    }
  }
}

// detail on the most promising store candidates: describe their methods
const detail = {};
const seen = new Set();
for (const [name, list] of Object.entries(hits)) {
  for (const h of list) {
    const key = h.id + '/' + h.slot;
    if (seen.has(key)) continue;
    seen.add(key);
    try {
      const e = req(+h.id);
      const v = e[h.slot];
      detail[key] = { via: name, methods: Object.keys(v).slice(0, 60) };
    } catch (err) { detail[key] = { via: name, error: String(err).slice(0, 100) }; }
  }
}
out.hits = hits;
out.deep = detail;
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=300)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:2000])
        return 1
    val = res["value"]
    print("=== hits (module/slot) ===")
    for name, list in val.get("hits", {}).items():
        print(f"  {name:26} {[h['id'] + '/' + h['slot'] for h in list]}")
    print("\n=== details ===")
    for key, d in val.get("deep", {}).items():
        print(f"  {key:16} via={d.get('via'):26} methods={d.get('methods', d.get('error'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
