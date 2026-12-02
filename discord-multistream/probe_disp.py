#!/usr/bin/env python3
"""Resolve real Flux stores by displayName; inspect dispatcher candidates."""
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

out.fmoduleSrc = (() => { try { return String(req.m['708526']).slice(0, 1500); } catch (e) { return 'ERR ' + e; } })();
const loaded = [];
for (const id of Object.keys(req.c || {})) {
  try { const e = req.c[id] && req.c[id].exports; if (e) loaded.push([id, e]); } catch { }
}
const barrel = null;

// ---- stores by displayName --------------------------------------------------
const wantNames = ['VideoStreamStore', 'SelectedChannelStore', 'VoiceStateStore', 'UserStore',
                   'GuildStore', 'ChannelStore', 'MediaEngineStore', 'PopoutStore', 'WindowStore',
                   'WindowStore', 'VoiceChannelStore', 'StreamStore', 'ApplicationStreamingStore',
                   'SelectedVoiceChannelStore', 'VoiceStateStore'];
const found = {};
const allNames = {};
for (const id of Object.keys(req.m)) {
  let s = '';
  try { s = String(req.m[id]); } catch { continue; }
  let m;
  const re = /displayName\s*=\s*"([A-Za-z0-9_]+)"/g;
  while ((m = re.exec(s))) {
    const name = m[1];
    if (!allNames[name]) allNames[name] = id;
  }
}
out.allStoreNames = allNames;
for (const n of wantNames) if (allNames[n]) found[n] = allNames[n];
out.storeIds = found;

// ---- inspect the stores -----------------------------------------------------
const detail = {};
for (const [name, id] of Object.entries(found)) {
  try {
    const e = req(+id);
    const d = { exportKeys: Object.keys(e || {}).slice(0, 10) };
    const inst = e && (e.default || e.A || e);
    if (inst && (typeof inst === 'object' || typeof inst === 'function')) {
      d.instanceKeys = Object.keys(inst).slice(0, 40);
      d.protoKeys = (() => { try { return Object.getOwnPropertyNames(Object.getPrototypeOf(inst)).slice(0, 40); } catch { return null; } })();
    }
    detail[name] = d;
  } catch (err) { detail[name] = { error: String(err).slice(0, 150) }; }
}
out.storeDetail = detail;

// ---- flux dispatcher --------------------------------------------------------
const globals = Object.keys(window).filter(k => /dispatch|flux/i.test(k)).slice(0, 20);
out.globalNames = globals;
const disp = [];
for (const [id, e] of loaded) {
  for (const slot of ['', 'default']) {
    try {
      const v = slot ? e[slot] : e;
      if (v && typeof v === 'object' && typeof v.dispatch === 'function' && typeof v.subscribe === 'function') {
        let proto = null;
        try { proto = Object.getOwnPropertyNames(Object.getPrototypeOf(v)).slice(0, 20); } catch { }
        disp.push({ id, slot, proto, own: Object.keys(v).slice(0, 15) });
      }
    } catch { }
  }
}
out.dispatchers = disp.slice(0, 20);

// ---- what is module 708526? -------------------------------------------------
const f = loaded.find(x => x[0] === '708526');
if (f) {
  const B = f[1].default || f[1];
  out.fType = typeof B;
  out.fDispatchType = typeof B.dispatch;
  out.fSubscribeType = typeof B.subscribe;
  out.fKeysCount = (() => { try { return Object.keys(B).length; } catch { return null; } })();
  out.fDesc = (() => {
    try {
      const d = Object.getOwnPropertyDescriptor(B, 'getCurrentUser');
      return d ? { hasGet: !!d.get, hasValue: 'value' in d, valueType: typeof d.value } : null;
    } catch (e) { return 'ERR ' + e; }
  })();
  out.fCall = (() => {
    try { const user = B.getCurrentUser(); return { type: typeof user, json: JSON.stringify(user).slice(0, 300) }; }
    catch (e) { return 'ERR ' + String(e).slice(0, 150); }
  })();
  out.fProto = (() => { try { return Object.getOwnPropertyNames(Object.getPrototypeOf(B)).slice(0, 20); } catch { return null; } })();
}
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:3000])
        return 1
    val = res["value"]
    print("=== module 708526 source ===")
    print(val.get("fmoduleSrc"))
    print("\n=== store displayName map ===")
    print(json.dumps(val.get("allStoreNames"), indent=2)[:4000])
    print("\n=== store detail ===")
    print(json.dumps(val.get("storeDetail"), indent=2)[:6000])
    print("\n=== dispatchers ===")
    print(json.dumps(val.get("dispatchers"), indent=2)[:3000])
    print("\n=== globals ===", val.get("globalNames"))
    print("\n=== module 708526 analysis ===")
    for k in ("fType", "fDispatchType", "fSubscribeType", "fKeysCount", "fDesc", "fCall", "fProto"):
        print(f"  {k}: {json.dumps(val.get(k))[:500]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
