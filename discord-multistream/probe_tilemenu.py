import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

JS = r"""
const out = {};
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')];
out.tiles = tiles.map((t, i) => {
  const r = t.getBoundingClientRect();
  const btns = [...t.querySelectorAll('button,[role="button"]')].map(b => ({
    aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
    text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50),
    cls: String(b.className).slice(0, 110),
    w: Math.round(b.getBoundingClientRect().width), h: Math.round(b.getBoundingClientRect().height),
    x: Math.round(b.getBoundingClientRect().left), y: Math.round(b.getBoundingClientRect().top),
  })).filter(b => b.w > 2);
  return {i, cls: String(t.className).slice(0, 140), w: Math.round(r.width), h: Math.round(r.height),
          x: Math.round(r.left), y: Math.round(r.top),
          text: (t.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120),
          hasStreamPreview: !!t.querySelector('[class*="streamPreview"]'),
          buttons: btns};
});
// what does each stream preview tile contain (name / avatar)
out.tileDetails = tiles.filter(t => t.querySelector('[class*="streamPreview"]')).map(t => {
  const av = t.querySelector('img[src*="/avatars/"]');
  return {text: (t.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 140),
          avatar: av ? av.getAttribute('src') : null,
          ariaEls: [...t.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).slice(0, 15)};
});
// open the Options menu on the first stream preview tile
const target = tiles.find(t => t.querySelector('[class*="streamPreview"]'));
out.clicked = null;
if (target) {
  const opts = [...target.querySelectorAll('button,[role="button"]')].find(b => {
    const s = ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).toLowerCase();
    return s.includes('option') || s.includes('more');
  });
  if (opts) {
    const r = opts.getBoundingClientRect();
    out.clicked = {aria: opts.getAttribute('aria-label'), w: Math.round(r.width), h: Math.round(r.height),
                   x: Math.round(r.left), y: Math.round(r.top)};
    opts.click();
  } else {
    out.clicked = 'no options button found';
  }
}
return out;
"""

MENU_JS = r"""
const out = {};
const menus = [...document.querySelectorAll('[role="menu"]')];
out.menus = menus.map(m => ({
  cls: String(m.className).slice(0, 120),
  items: [...m.querySelectorAll('[role="menuitem"],[role="menuitemcheckbox"],[role="menuitemradio"],button,[role="button"]')].map(i => ({
    role: i.getAttribute('role'),
    aria: i.getAttribute('aria-label'),
    checked: i.getAttribute('aria-checked'),
    text: (i.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 90),
    cls: String(i.className).slice(0, 100),
  })).slice(0, 40)
}));
out.menusCount = menus.length;
out.popoverText = [...document.querySelectorAll('[class*="popout" i],[class*="menu" i]')].slice(0, 15).map(e => ({
  cls: String(e.className).slice(0, 100), text: (e.innerText || '').replace(/\s+/g, ' ').slice(0, 200)
})).filter(x => x.text);
return out;
"""

CLOSE_JS = r"""
document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true, keyCode: 27, which: 27}));
return {ok: true};
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    val = res.get("value", res)
    print("TILES:", len(val.get("tiles", [])))
    for t in val.get("tiles", []):
        print(f"  tile {t['i']}: {t['w']}x{t['h']} at ({t['x']},{t['y']}) stream={t['hasStreamPreview']} text={t['text']!r}")
        for b in t["buttons"]:
            print(f"      btn aria={b['aria']!r} text={b['text']!r} {b['w']}x{b['h']} cls={b['cls'][:70]}")
    print("\nDETAILS:", json.dumps(val.get("tileDetails"), indent=1)[:2500])
    print("\nclicked:", json.dumps(val.get("clicked"))[:400])
    if val.get("clicked") and not isinstance(val["clicked"], str):
        time.sleep(0.7)
        m = cdp.call(MENU_JS, page=main, timeout=30)
        print("\nMENU:", json.dumps(m.get("value", m), indent=2)[:7000])
        cdp.call(CLOSE_JS, page=main, timeout=10)
    Path(__file__).resolve().parent.joinpath("scratch", "live-menu1.json").write_text(
        json.dumps(val, indent=2)[:600000], encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
