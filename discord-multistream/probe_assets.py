#!/usr/bin/env python3
"""Find the JS asset that contains the stores, and any other webpack global."""
from __future__ import annotations

import json

import cdp

JS = r"""
const out = {globals: [], scripts: []};
for (const k of Object.getOwnPropertyNames(window)) {
  if (/webpack|chunk|require/i.test(k)) out.globals.push(k);
}
const entries = [...performance.getEntriesByType('resource')]
  .map(e => ({name: e.name, size: e.transferSize || e.decodedBodySize || 0}))
  .filter(e => /\.js(\?|$)/.test(e.name));
out.jsCount = entries.length;
out.jsTotal = entries.reduce((a, b) => a + b.size, 0);
out.big = entries.sort((a, b) => b.size - a.size).slice(0, 12);

async function scan(url) {
  try {
    const r = await fetch(url, {credentials: 'include'});
    const t = await r.text();
    const hit = {};
    for (const term of ['VideoStreamStore', 'displayName="UserStore"', 'CHANNEL_CALL_POPOUT_WINDOW_OPEN',
                        'STREAM_START', 'AUDIO_SET_LOCAL_VOLUME', 'getRunningGames']) {
      hit[term] = t.includes(term);
    }
    return {url, len: t.length, hit};
  } catch (e) { return {url, error: String(e)}; }
}
out.scans = [];
for (const e of out.big.slice(0, 8)) out.scans.push(await scan(e.name));
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=300)
    print(json.dumps(res.get("value", res), indent=2)[:10000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
