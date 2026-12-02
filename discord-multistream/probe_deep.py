#!/usr/bin/env python3
"""Deep, read-only exploration of Discord's webpack runtime."""
from __future__ import annotations

import json
import sys

import cdp

DEEP_JS = r"""
const out = {};
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }

out.hasM = !!(req && req.m);
out.mCount = req && req.m ? Object.keys(req.m).length : -1;
out.cCount = req && req.c ? Object.keys(req.c).length : -1;

// sample of the instantiated modules
const c = (req && req.c) || {};
const samples = [];
for (const id of Object.keys(c).slice(0, 40)) {
  let e = null;
  try { e = c[id].exports; } catch { }
  let keys = null;
  try { keys = e && (typeof e === 'object' || typeof e === 'function') ? Object.keys(e).slice(0, 8) : null; } catch { }
  samples.push({ id, t: typeof e, keys });
}
out.samples = samples;

// which lazy factories mention the internals we need?
const kws = ['getCurrentUser', 'getVoiceChannelId', 'getStreamForUser', 'popoutStream',
             'getVoiceStatesForChannel', 'getVoiceStateForUser', 'getActiveStreamForUser',
             'getAllActiveStreams', 'StreamStore', 'watchStream', 'openStream', 'popout'];
out.factoryHits = {};
if (req && req.m) {
  for (const kw of kws) {
    let n = 0;
    const ids = [];
    for (const id of Object.keys(req.m)) {
      let s = '';
      try { s = String(req.m[id]); } catch { }
      if (s.includes(kw)) { n++; if (ids.length < 6) ids.push(id); }
    }
    out.factoryHits[kw] = { n, ids };
  }
}

// DOM shape, no user content
out.dom = {
  videos: document.querySelectorAll('video').length,
  voiceEls: document.querySelectorAll('[class*="voice"]').length,
  streamEls: document.querySelectorAll('[class*="stream"]').length,
  images: document.querySelectorAll('img[alt]').length,
};
try { out.native = Object.keys(window.DiscordNative || {}).slice(0, 40); } catch (e) { out.nativeErr = String(e); }
try { out.nativeWindow = Object.keys((window.DiscordNative || {}).window || {}).slice(0, 30); } catch (e) { out.nativeWindowErr = String(e); }
return out;
"""


def main() -> int:
    res = cdp.call(DEEP_JS, timeout=120)
    if not res.get("ok"):
        print(json.dumps(res, indent=2)[:2000])
        return 1
    print(json.dumps(res["value"], indent=2)[:20000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
