#!/usr/bin/env python3
"""Debug module discovery: instantiate candidates and report errors/shapes."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = {notes: []};
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('dbg')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return {err: String(e)}; }
const src = (id) => { try { return String(req.m[id]); } catch (e) { return ''; } };
const ids = Object.keys(req.m || {});
out.total = ids.length;

function matching(needle, limit) {
  const got = [];
  for (const id of ids) {
    const s = src(id);
    if (s && s.includes(needle)) { got.push(id); if (got.length >= limit) break; }
  }
  return got;
}

out.displayUserStore = matching('displayName="UserStore"', 5);
out.displayVideoStore = matching('displayName="VideoStreamStore"', 5);
out.displayChannelStore = matching('displayName="ChannelStore"', 5);

function tryInstantiate(id) {
  const rec = {id};
  try {
    rec.type = typeof req.m[id];
    rec.len = req.m[id] ? req.m[id].length : -1;
    const m = {exports: {}};
    req.m[id](m, m.exports, req);
    const e = m.exports;
    rec.exportType = typeof e;
    try { rec.exportKeys = Object.keys(e || {}).slice(0, 15); } catch (e2) { rec.exportKeys = 'ERR ' + e2; }
    const cand = e && (e.default || e.A || e);
    rec.candType = typeof cand;
    try {
      rec.candKeys = cand && (typeof cand === 'object' || typeof cand === 'function') ? Object.keys(cand).slice(0, 15) : null;
    } catch (e3) { rec.candKeys = 'ERR ' + e3; }
    try {
      rec.proto = cand && (typeof cand === 'object' || typeof cand === 'function')
        ? Object.getOwnPropertyNames(Object.getPrototypeOf(cand)).slice(0, 25) : null;
    } catch (e4) { rec.proto = 'ERR ' + e4; }
    try { rec.hasGetCurrentUser = !!(cand && typeof cand.getCurrentUser === 'function'); } catch (e5) { rec.hasGetCurrentUser = 'ERR'; }
    return rec;
  } catch (err) {
    rec.error = String(err).slice(0, 200);
    return rec;
  }
}

out.getCurrentUserIds = matching('getCurrentUser', 8);
out.getCurrentUserTries = out.getCurrentUserIds.map(tryInstantiate);
out.userStoreTries = out.displayUserStore.map(tryInstantiate);
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    print(json.dumps(res.get("value", res), indent=2)[:15000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
