#!/usr/bin/env python3
"""Quick current-state readout: page age, webpack counts, voice connection DOM hints."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = {};
out.title = document.title;
out.href = location.href;
out.pageAgeMin = Math.round(performance.now() / 60000 * 10) / 10;
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { out.err = String(e); }
out.mCount = req && req.m ? Object.keys(req.m).length : -1;
out.cCount = req && req.c ? Object.keys(req.c).length : -1;

// --- voice connection: the bottom-left panel is present on every page when connected
out.voiceHints = {
  disconnectBtn: document.querySelectorAll('[aria-label*="Disconnect" i]').length,
  voicePanel: document.querySelectorAll('[class*="panels_"],[class*="voicePanel"]').length,
  connectionLink: document.querySelectorAll('a[href*="/channels/"] [class*="voice"]').length,
  streamEls: document.querySelectorAll('[class*="stream" i]').length,
  videos: document.querySelectorAll('video').length,
};
// channel link the voice panel points at, if any
const links = [...document.querySelectorAll('a[href^="/channels/"]')].map(a => a.getAttribute('href'));
out.channelLinks = [...new Set(links)].slice(0, 12);
out.me = (() => { try { return document.querySelector('[class*="avatar_"][aria-label]') ? 'has avatar labels' : 'none'; } catch { return null; } })();
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=60)
    print(json.dumps(res, indent=2)[:8000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
