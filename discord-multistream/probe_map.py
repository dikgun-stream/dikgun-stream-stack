#!/usr/bin/env python3
"""Diagnose webpack map semantics and which feature chunks are loaded."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = {};
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return { err: String(e) }; }
out.mCount = Object.keys(req.m || {}).length;
out.cCount = Object.keys(req.c || {}).length;
out.sample177354 = String(req.m['177354'] || '').slice(0, 90);
out.sampleCacheId = Object.keys(req.c || {})[0];
try { out.sampleCacheEntry = Object.keys(req.c[out.sampleCacheId]); } catch (e) { out.sampleCacheEntry = String(e); }

const terms = ['VideoStreamStore', 'VoiceStateStore', 'SelectedChannelStore', 'MediaEngineStore',
               'ChannelCallPopout', 'CALL_TILE_POPOUT_WINDOW_OPEN', 'CHANNEL_CALL_POPOUT_WINDOW_OPEN',
               'STREAM_WATCH', 'CHANNEL_RTC_UPDATE_LAYOUT', 'AUDIO_SET_LOCAL_VOLUME', 'CallTile',
               'showNonVideo', 'nonVideoParticipant', 'NonVideoParticipant'];
out.termHits = {};
for (const t of terms) {
  let n = 0; const ids = [];
  for (const id of Object.keys(req.m || {})) {
    let s = '';
    try { s = String(req.m[id]); } catch { continue; }
    if (s.includes(t)) { n++; if (ids.length < 5) ids.push(id); }
  }
  out.termHits[t] = { n, ids };
}
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=180)
    print(json.dumps(res, indent=2)[:8000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
