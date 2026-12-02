#!/usr/bin/env python3
"""List Discord i18n labels related to streams/popouts (feature vocabulary)."""
from __future__ import annotations

import json

import cdp

JS = r"""
let req = null;
try {
  webpackChunkdiscord_app.push([[Symbol('probe')], {}, (r) => { req = r; }]);
  webpackChunkdiscord_app.pop();
} catch (e) { return { err: String(e) }; }
const out = { exportsShape: null, hits: [] };
let m;
try { m = req(177354); } catch (e) { return { err: 'require: ' + String(e) }; }
out.exportsShape = Object.keys(m || {}).slice(0, 20);

// walk any nested objects/arrays looking for translatable strings
const found = new Set();
const seen = new Set();
function walk(v, depth) {
  if (depth > 4 || v == null) return;
  if (typeof v === 'string') {
    if (v.length < 90 && /stream|pop out|popout|grid view/i.test(v)) found.add(v);
    return;
  }
  if (typeof v !== 'object') return;
  if (Array.isArray(v)) { for (const x of v) walk(x, depth + 1); return; }
  if (seen.has(v)) return;
  seen.add(v);
  for (const k of Object.keys(v)) {
    // keys are the i18n ids; keep them paired with the string when useful
    const child = v[k];
    if (typeof child === 'string') {
      if (child.length < 90 && /stream|pop out|popout|grid view/i.test(child)) found.add(k + '=' + child);
    } else walk(child, depth + 1);
  }
}
walk(m, 0);
out.hits = [...found].sort().slice(0, 300);
return out;
"""


def main() -> int:
    res = cdp.call(JS, timeout=90)
    print(json.dumps(res, indent=2)[:30000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
