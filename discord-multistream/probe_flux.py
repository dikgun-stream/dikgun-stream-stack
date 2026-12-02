#!/usr/bin/env python3
"""Find the flux dispatcher, loaded stores, and i18n keys for stream labels (guarded)."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = { dispatcher: [], stores: {}, i18n: {}, loadedCount: 0, notes: [] };
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }
if (!req) return out;

const loaded = [];
try {
  for (const id of Object.keys(req.c || {})) {
    try { const e = req.c[id] && req.c[id].exports; if (e) loaded.push(e); } catch (err) { }
  }
} catch (err) { out.notes.push('cache walk: ' + String(err)); }
out.loadedCount = loaded.length;

// ---- flux dispatcher --------------------------------------------------------
for (let i = 0; i < loaded.length; i++) {
  try {
    const e = loaded[i];
    if (e && typeof e === 'object' && typeof e.dispatch === 'function' && typeof e.subscribe === 'function') {
      out.dispatcher.push({ i, keys: Object.keys(e).slice(0, 12) });
    }
  } catch { }
}

// ---- loaded store-ish objects by method ------------------------------------
const methods = ['getStreamForUser', 'getAllActiveStreamsForChannel', 'getAllApplicationStreamsForChannel',
                 'getVoiceChannelId', 'getVoiceStatesForChannel', 'getCurrentUser', 'getChannel',
                 'getGuilds', 'getSelectedParticipantId', 'getStreamId', 'getUserStreamData',
                 'getLocalMute', 'setLocalMute', 'setLocalVolume', 'getLocalVolume',
                 'selectParticipant', 'getMediaEngine'];
const hits = {};
for (const m of methods) hits[m] = [];
for (let i = 0; i < loaded.length; i++) {
  let entries = [];
  try { entries = Object.entries(loaded[i] || {}); } catch { continue; }
  for (const [k, v] of entries) {
    try {
      if (v != null && (typeof v === 'object' || typeof v === 'function')) {
        for (const m of methods) {
          if (typeof v[m] === 'function' && hits[m].length < 4) {
            hits[m].push({ i, slot: k, keys: Object.keys(v).slice(0, 30) });
          }
        }
      }
    } catch { }
  }
  for (const m of methods) {
    try {
      if (typeof loaded[i][m] === 'function' && hits[m].length < 4) hits[m].push({ i, slot: '(root)' });
    } catch { }
  }
}
out.stores = hits;

// ---- i18n label -> key ------------------------------------------------------
const wanted = ['Pop Out Stream', 'Pop Out', 'Show Non-Video Participant',
                'Hide Non-Video Participant', 'Start watching multiple streams',
                'View all streams', 'Grid View', 'Enter grid view', 'Stream Volume',
                'Stream Settings', 'Join Stream', 'Watch Stream', 'Pop Out Video'];
try {
  const msgs = req(177354);
  const found = {};
  const seen = new Set();
  (function walk(v, key, depth) {
    if (v == null || depth > 5) return;
    if (typeof v === 'string') {
      if (wanted.includes(v) && !found[v]) found[v] = key;
      return;
    }
    if (typeof v !== 'object' || seen.has(v)) return;
    seen.add(v);
    if (Array.isArray(v)) { v.forEach(x => walk(x, key, depth + 1)); return; }
    for (const k of Object.keys(v)) walk(v[k], k, depth + 1);
  })(msgs, '', 0);
  out.i18n = found;
} catch (e) { out.i18nErr = String(e).slice(0, 200); }
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=120)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:3000])
        return 1
    val = res["value"]
    print("loaded:", val.get("loadedCount"), "notes:", val.get("notes"))
    print("dispatcher:", json.dumps(val.get("dispatcher"))[:1500])
    print("\nstores:")
    for m, list in (val.get("stores") or {}).items():
        print(f"  {m:34} {json.dumps(list)[:600]}")
    print("\ni18n:")
    for label, key in (val.get("i18n") or {}).items():
        print(f"  {label:32} -> {key}")
    if val.get("i18nErr"):
        print("  i18nErr:", val["i18nErr"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
