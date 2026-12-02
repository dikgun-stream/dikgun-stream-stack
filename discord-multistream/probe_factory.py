#!/usr/bin/env python3
"""Instantiate Discord module factories directly (bypassing the module cache)."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = { notes: [] };
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return { err: String(e) }; }
if (!req) return out;

function instantiate(id) {
  try {
    const mod = { exports: {} };
    req.m[id](mod, mod.exports, req);
    return { ok: true, exports: mod.exports };
  } catch (e) { return { ok: false, error: String(e).slice(0, 200) }; }
}

function findIds(predicate, limit = 8) {
  const ids = [];
  for (const id of Object.keys(req.m)) {
    let s = '';
    try { s = String(req.m[id]); } catch { continue; }
    if (predicate(s)) { ids.push(id); if (ids.length >= limit) break; }
  }
  return ids;
}

// ---- locate stores by displayName ------------------------------------------
const storeNames = ['VideoStreamStore', 'SelectedChannelStore', 'VoiceStateStore', 'UserStore',
                    'ChannelStore', 'GuildStore', 'MediaEngineStore', 'PopoutStore'];
out.stores = {};
for (const name of storeNames) {
  const ids = findIds(s => s.includes('displayName="' + name + '"') || s.includes("displayName='" + name + "'"), 4);
  const rec = { ids, instances: [] };
  for (const id of ids) {
    const inst = instantiate(id);
    if (!inst.ok) { rec.instances.push({ id, error: inst.error }); continue; }
    const e = inst.exports;
    const cand = e.default || e.A || e;
    let keys = [];
    try { keys = Object.keys(cand).slice(0, 40); } catch { }
    const proto = (() => { try { return Object.getOwnPropertyNames(Object.getPrototypeOf(cand)).slice(0, 60); } catch { return null; } })();
    rec.instances.push({ id, exportKeys: Object.keys(e).slice(0, 10), keys, proto });
  }
  out.stores[name] = rec;
}

// ---- popout + stream actions by stable string ------------------------------
const actionStrings = {
  channelCallPopout: 'CHANNEL_CALL_POPOUT_WINDOW_OPEN',
  callTilePopout: 'CALL_TILE_POPOUT_WINDOW_OPEN',
  popoutWindowOpen: 'POPOUT_WINDOW_OPEN',
  streamWatch: 'STREAM_WATCH',
  rtcLayout: 'CHANNEL_RTC_UPDATE_LAYOUT',
  audioLocalVolume: 'AUDIO_SET_LOCAL_VOLUME',
  watchStreamAction: 'WATCH_STREAM',
};
out.actions = {};
for (const [label, str] of Object.entries(actionStrings)) {
  const ids = findIds(s => s.includes('"' + str + '"') || s.includes("'" + str + "'"), 5);
  const recs = [];
  for (const id of ids) {
    const inst = instantiate(id);
    if (!inst.ok) { recs.push({ id, error: inst.error }); continue; }
    const e = inst.exports;
    const fns = [];
    for (const [k, v] of Object.entries(e || {})) {
      try {
        if (typeof v === 'function') fns.push({ k, len: v.length, src: String(v).slice(0, 160) });
      } catch { }
    }
    recs.push({ id, exportKeys: Object.keys(e || {}).slice(0, 20), fns: fns.slice(0, 12) });
  }
  out.actions[label] = recs;
}
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=300)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:3000])
        return 1
    print(json.dumps(res["value"], indent=2)[:40000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
