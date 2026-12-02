import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OPEN_CALL_JS = r"""
// bring the guild sidebar back to the top so the voice channel rows render,
// then click the voice channel we are connected to.
for (const sc of document.querySelectorAll('[class*="sidebar" i] [class*="scroller" i], [class*="guilds" i] ~ * [class*="scroller" i]')) {
  try { sc.scrollTop = 0; } catch (e) { }
}
await new Promise(r => setTimeout(r, 350));
const wanted = new Set(['#12 - TRIO (voice channel)']);
let link = [...document.querySelectorAll('a[aria-label]')].find(a => (a.getAttribute('aria-label') || '').startsWith('#12 - TRIO'));
let how = 'link';
if (!link) {
  link = [...document.querySelectorAll('[aria-label]')].find(a => (a.getAttribute('aria-label') || '').startsWith('#12 - TRIO'));
  how = 'any';
}
if (!link) {
  // scroll sideways containers to top as a fallback
  for (const el of document.querySelectorAll('*')) {
    try { if (el.scrollHeight > el.clientHeight + 20 && el.clientHeight > 200 && el.scrollTop > 0) el.scrollTop = 0; } catch (e) { }
  }
  await new Promise(r => setTimeout(r, 300));
  link = [...document.querySelectorAll('a[aria-label]')].find(a => (a.getAttribute('aria-label') || '').startsWith('#12 - TRIO'));
  how = 'scrolled';
}
if (link) { link.click(); return {ok: true, how, aria: link.getAttribute('aria-label').slice(0, 100)}; }
return {ok: false, arias: [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(x => x && x.startsWith('#')))].slice(0, 30)};
"""

OPEN_MODAL_JS = r"""
const btn = document.querySelector('button[aria-label="Share Your Screen"]');
if (!btn) return {ok: false, buttons: [...document.querySelectorAll('button')].map(b => b.getAttribute('aria-label')).filter(Boolean).slice(0, 40)};
btn.click();
return {ok: true};
"""

MODAL_JS = r"""
const d = document.querySelector('[role="dialog"]');
if (!d) return {ok: false};
const out = {ok: true, text: (d.innerText || '').replace(/\s+/g, ' ').slice(0, 1200), buttons: [], items: []};
out.buttons = [...d.querySelectorAll('button')].map(b => ({
  aria: b.getAttribute('aria-label'), text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60),
  cls: String(b.className).slice(0, 80), disabled: !!b.disabled
}));
out.items = [...d.querySelectorAll('[role="button"],[role="tab"],[role="radio"],[class*="card"],[class*="item"],[class*="tile"]')].map(e => {
  const r = e.getBoundingClientRect();
  return {tag: e.tagName, role: e.getAttribute('role'), cls: String(e.className).slice(0, 90),
          aria: e.getAttribute('aria-label'), text: (e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80),
          w: Math.round(r.width), h: Math.round(r.height)};
}).filter(x => x.w > 40 && x.h > 40).slice(0, 40);
return out;
"""

GO_JS = r"""
const d = document.querySelector('[role="dialog"]');
if (!d) return {ok: false, error: 'modal gone'};
// choose the Tarkov application/window card
const cards = [...d.querySelectorAll('[role="button"],[role="tab"],[role="radio"],li,[class*="card"],[class*="item"]')]
  .filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 60 && r.height > 40 && /escape from tarkov/i.test(e.innerText || '');
  });
let selected = null;
if (cards.length) {
  // deepest/smallest card is the actual tile
  cards.sort((a, b) => (a.getBoundingClientRect().width * a.getBoundingClientRect().height) -
                       (b.getBoundingClientRect().width * b.getBoundingClientRect().height));
  selected = cards[0];
  selected.click();
  await new Promise(r => setTimeout(r, 700));
}
const go = [...d.querySelectorAll('button')].find(b => /go live/i.test((b.innerText || '')) && !b.disabled);
if (!go) return {ok: false, error: 'Go Live button not found/enabled', selected: selected ? selected.innerText.slice(0, 80) : null,
                buttons: [...d.querySelectorAll('button')].map(b => ({text: (b.innerText || '').trim().slice(0, 40), disabled: b.disabled}))};
go.click();
return {ok: true, selected: selected ? (selected.innerText || '').slice(0, 80) : null};
"""

CHECK_JS = r"""
const out = {};
out.dialog = !!document.querySelector('[role="dialog"]');
out.tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')].map(t => {
  const l = t.querySelector('[aria-label^="Call tile"]');
  return l ? l.getAttribute('aria-label') : null;
}).filter(Boolean);
out.shareBtn = !!document.querySelector('button[aria-label="Share Your Screen"]');
out.text = (document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 300);
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(OPEN_CALL_JS, page=main, timeout=30)
    print("open call:", json.dumps(r.get("value", r))[:800])
    time.sleep(2.0)
    m = cdp.call(OPEN_MODAL_JS, page=main, timeout=30)
    print("share:", json.dumps(m.get("value", m))[:500])
    time.sleep(2.0)
    info = cdp.call(MODAL_JS, page=main, timeout=45)
    val = info.get("value", info)
    outdir = Path(__file__).resolve().parent / "scratch"
    outdir.joinpath("golive3.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("MODAL:", json.dumps(val, indent=1)[:7000])
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "golive3.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
