#!/usr/bin/env python3
"""Dump selected webpack module sources to scratch/mods for offline reading."""
from __future__ import annotations

import json
from pathlib import Path

import cdp

OUT = Path(__file__).resolve().parent / "scratch" / "mods"
OUT.mkdir(parents=True, exist_ok=True)

JS = r"""
const out = {};
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }
if (!req) return out;

// diagnostics on the require call
out.diag = {
  mType: typeof req.m,
  reqType: typeof req,
  sampleKeyType: typeof Object.keys(req.m)[0],
  factory197832: typeof req.m['197832'],
  directCall408399: (() => { try { return typeof req('408399'); } catch (e) { return 'ERR ' + String(e).slice(0, 120); } })(),
  numericCall197832: (() => { try { return typeof req(197832); } catch (e) { return 'ERR ' + String(e).slice(0, 120); } })(),
};

// i18n keys that matter, plus structural markers
const probes = {
  'watchStream_i18n': '5/21FT',
  'gridView_i18n_key_usage': 'lykjkX',
  'exitGrid_i18n_key_usage': 'gYiBrD',
  'streamVolume_i18n_key_usage': 'pEAl4b',
  'popoutWindowIcon': 'popoutWindowIcon',
  'popout_open': 'POPOUT_OPEN',
  'stream_store_method': 'getAllActiveStreams',
  'window_open': 'window.open(',
};
out.matches = {};
for (const [name, pat] of Object.entries(probes)) {
  const ids = [];
  for (const id of Object.keys(req.m)) {
    let s = '';
    try { s = String(req.m[id]); } catch { }
    if (s.includes(pat)) { ids.push(id); if (ids.length >= 20) break; }
  }
  out.matches[name] = ids;
}

// dump the chosen module sources
const want = new Set(['30492', '197832', '588224', '772800', '232210', '903137',
                      '616740', '177354', '245522']);
for (const ids of Object.values(out.matches)) for (const id of ids) want.add(id);

out.sources = {};
for (const id of want) {
  let s = '';
  try { s = String(req.m[id]); } catch { continue; }
  if (!s) continue;
  out.sources[id] = s.length > 400000 ? s.slice(0, 400000) : s;
}
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:3000])
        return 1
    val = res["value"]
    (OUT.parent / "probe_dump.json").write_text(
        json.dumps({k: v for k, v in val.items() if k != "sources"}, indent=2),
        encoding="utf-8")
    diag = val.get("diag")
    print("diag:", json.dumps(diag))
    print("matches:")
    for k, ids in (val.get("matches") or {}).items():
        print(f"  {k:26} {len(ids)} ids {ids[:8]}")
    srcs = val.get("sources") or {}
    for mid, src in srcs.items():
        p = OUT / f"mod-{mid}.js"
        p.write_text(src, encoding="utf-8")
        print(f"  wrote {p.name:18} {len(src):>8} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
