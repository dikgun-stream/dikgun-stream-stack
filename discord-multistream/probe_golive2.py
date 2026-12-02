import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CHANNEL_ID = "1477844106225909790"

OPEN_JS = r"""
const id = "__ID__";
const sel = '[data-list-item-id*="' + id + '"]';
let el = document.querySelector(sel);
const out = {found: !!el, tag: el ? el.tagName : null};
if (el) {
  out.text = (el.innerText || '').replace(/\s+/g, ' ').slice(0, 100);
  out.aria = el.getAttribute('aria-label');
  el.click();
}
return out;
"""

CHECK_VIEW_JS = r"""
const out = {};
out.hasShare = !!document.querySelector('button[aria-label="Share Your Screen"]');
out.hasStreamBtn = !!document.querySelector('button[aria-label^="Stream "]');
out.callContainer = !!document.querySelector('[class*="callContainer"]');
out.tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')].map(t => {
  const l = t.querySelector('[aria-label^="Call tile"]');
  return l ? l.getAttribute('aria-label') : null;
}).filter(Boolean);
out.streamBtns = [...document.querySelectorAll('button')].map(b => b.getAttribute('aria-label')).filter(Boolean).slice(0, 40);
return out;
"""

SHARE_JS = r"""
const btn = document.querySelector('button[aria-label="Share Your Screen"]');
if (!btn) return {ok: false};
btn.click();
return {ok: true};
"""

MODAL_JS = r"""
const out = {};
out.dialogs = [...document.querySelectorAll('[role="dialog"]')].map(d => ({
  label: d.getAttribute('aria-label'),
  cls: String(d.className).slice(0, 80),
  text: (d.innerText || '').replace(/\s+/g, ' ').slice(0, 800),
  buttons: [...d.querySelectorAll('button')].map(b => ({
    aria: b.getAttribute('aria-label'), text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50),
    cls: String(b.className).slice(0, 70)
  })).filter(b => b.aria || b.text).slice(0, 40),
  clickables: [...d.querySelectorAll('[role="button"],[role="tab"],li')].slice(0, 40).map(e => ({
    tag: e.tagName, role: e.getAttribute('role'), aria: e.getAttribute('aria-label'),
    text: (e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60)
  })),
  videos: d.querySelectorAll('video').length,
  images: [...d.querySelectorAll('img[alt]')].slice(0, 20).map(i => i.getAttribute('alt')),
}));
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))];
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(OPEN_JS.replace("__ID__", CHANNEL_ID), page=main, timeout=30)
    print("open channel:", json.dumps(r.get("value", r))[:400])
    time.sleep(2.0)
    c = cdp.call(CHECK_VIEW_JS, page=main, timeout=30)
    print("view:", json.dumps(c.get("value", c), indent=1)[:2500])
    s = cdp.call(SHARE_JS, page=main, timeout=30)
    print("share:", json.dumps(s.get("value", s))[:300])
    time.sleep(2.5)
    m = cdp.call(MODAL_JS, page=main, timeout=45)
    val = m.get("value", m)
    outdir = Path(__file__).resolve().parent / "scratch"
    outdir.joinpath("golive2.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("dialogs:", json.dumps(val.get("dialogs"), indent=1)[:6000])
    print("aria:", json.dumps(val.get("aria"), indent=1)[:2500])
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "golive2.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
