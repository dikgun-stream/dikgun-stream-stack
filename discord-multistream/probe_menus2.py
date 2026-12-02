import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

FIND_JS = r"""
const out = {tiles: [], opened: null};
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')];
out.tiles = tiles.map(t => {
  const labelEl = t.querySelector('[aria-label^="Call tile"]');
  return {
    aria: labelEl ? labelEl.getAttribute('aria-label') : null,
    stream: !!t.querySelector('[class*="streamPreview"]'),
    text: (t.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80),
    optionsBtn: (() => {
      const b = [...t.querySelectorAll('[aria-label="Options"]')][0];
      if (!b) return null;
      const r = b.getBoundingClientRect();
      return {tag: b.tagName, cls: String(b.className).slice(0, 100), w: Math.round(r.width), h: Math.round(r.height)};
    })(),
  };
});
return out;
"""

OPEN_JS = r"""
const which = __WHICH__;
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')];
const tile = tiles.filter(t => t.querySelector('[aria-label^="Call tile"]'))[which];
if (!tile) return {ok: false, count: tiles.length};
const btn = tile.querySelector('[aria-label="Options"]');
if (!btn) return {ok: false, error: 'no options button'};
btn.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
btn.click();
return {ok: true, aria: tile.querySelector('[aria-label^="Call tile"]').getAttribute('aria-label')};
"""

MENU_JS = r"""
const out = {menus: [], sliders: []};
for (const m of document.querySelectorAll('[role="menu"]')) {
  const items = [...m.querySelectorAll('[role="menuitem"],[role="menuitemcheckbox"],[role="menuitemradio"]')].map(i => {
    const kids = [...i.querySelectorAll('*')].slice(0, 12).map(k => ({
      tag: k.tagName, aria: k.getAttribute('aria-label'), title: k.getAttribute('title'),
      cls: String(k.className).slice(0, 80), text: (k.textContent || '').replace(/\s+/g, ' ').slice(0, 50)
    })).filter(k => k.aria || k.title || k.text);
    return {html: i.innerHTML.slice(0, 500), text: (i.innerText || '').replace(/\s+/g, ' ').slice(0, 120),
            kids};
  });
  out.menus.push({cls: String(m.className).slice(0, 90), count: items.length, items});
}
out.sliders = [...document.querySelectorAll('[role="slider"]')].map(s => ({
  aria: s.getAttribute('aria-label'), min: s.getAttribute('aria-valuemin'),
  max: s.getAttribute('aria-valuemax'), now: s.getAttribute('aria-valuenow'),
  cls: String(s.className).slice(0, 80)
}));
out.menuTexts = [...document.querySelectorAll('[role="menu"]')].map(m => (m.innerText || '').replace(/\s+/g, ' ').slice(0, 300));
return out;
"""

CLOSE_JS = r"""
document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', bubbles: true, keyCode: 27, which: 27}));
document.body.click();
return {ok: true};
"""


def open_menu(main, which: int) -> dict:
    js = OPEN_JS.replace("__WHICH__", str(which))
    r = cdp.call(js, page=main, timeout=30)
    print("open:", json.dumps(r.get("value", r))[:500])
    if not (r.get("value") or {}).get("ok"):
        return {}
    time.sleep(0.6)
    m = cdp.call(MENU_JS, page=main, timeout=30)
    val = m.get("value", m)
    print("  menus:", json.dumps(val.get("menus"), indent=1)[:5000])
    print("  sliders:", json.dumps(val.get("sliders"))[:800])
    cdp.call(CLOSE_JS, page=main, timeout=10)
    time.sleep(0.4)
    return val


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(FIND_JS, page=main, timeout=30)
    val = res.get("value", res)
    print("TILES:")
    for i, t in enumerate(val.get("tiles", [])):
        print(f"  {i}: aria={t['aria']!r} stream={t['stream']} text={t['text']!r} options={t['optionsBtn']}")
    cfg = Path(__file__).resolve().parent / "scratch"
    for which in (0, 2, 3):
        print(f"\n--- menu for tile {which} ---")
        data = open_menu(main, which)
        cfg.joinpath(f"menu-tile{which}.json").write_text(json.dumps(data, indent=2)[:300000], encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
