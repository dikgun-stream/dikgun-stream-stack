import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

MORE_JS = r"""
const out = {items: [], submenu: [], sliders: []};
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')];
const target = tiles.find(t => {
  const l = t.querySelector('[aria-label^="Call tile"]');
  const a = l ? l.getAttribute('aria-label') : '';
  return a && !a.includes('stream,') && !a.includes('.dikgun');
});
if (!target) return {ok: false};
const opts = target.querySelector('[aria-label="Options"]');
opts.click();
await new Promise(r => setTimeout(r, 500));
const grab = () => {
  const data = {menus: []};
  for (const m of document.querySelectorAll('[role="menu"]')) {
    data.menus.push([...m.querySelectorAll('[role="menuitem"]')].map(i => {
      const lbl = i.querySelector('[class*="label_M3qk4j"]');
      return lbl ? lbl.textContent.trim() : (i.textContent || '').trim().slice(0, 40);
    }));
  }
  return data;
};
out.before = grab();
// click "More Options"
let more = null;
for (const m of document.querySelectorAll('[role="menu"]')) {
  for (const i of m.querySelectorAll('[role="menuitem"]')) {
    const lbl = i.querySelector('[class*="label_M3qk4j"]');
    if (lbl && lbl.textContent.trim() === 'More Options') { more = i; break; }
  }
}
if (more) {
  more.dispatchEvent(new MouseEvent('mouseenter', {bubbles: true}));
  more.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
  more.click();
  await new Promise(r => setTimeout(r, 700));
  out.after = grab();
  out.sliders = [...document.querySelectorAll('[class*="slider_OnqacX"],[role="slider"],[role="group"][aria-label]')].map(s => ({
    aria: s.getAttribute('aria-label'), role: s.getAttribute('role'),
    now: s.getAttribute('aria-valuenow'), min: s.getAttribute('aria-valuemin'),
    cls: String(s.className).slice(0, 60),
    text: (s.parentElement && s.parentElement.parentElement ? s.parentElement.parentElement.innerText : '').replace(/\s+/g, ' ').slice(0, 80)
  }));
} else {
  out.error = 'no More Options';
}
document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true, keyCode: 27, which: 27}));
document.body.click();
return out;
"""

POPOUT_HOVER_JS = r"""
const v = document.querySelector('video');
if (v) {
  v.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
  v.dispatchEvent(new MouseEvent('mousemove', {bubbles: true, clientX: 400, clientY: 200}));
}
await new Promise(r => setTimeout(r, 800));
return {
  aria: [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))],
  buttons: [...document.querySelectorAll('button,[role="button"]')].map(b => ({
    aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
    text: (b.innerText || '').trim().slice(0, 40), cls: String(b.className).slice(0, 70)
  })),
  sliders: [...document.querySelectorAll('[role="slider"],[aria-valuenow]')].map(s => ({
    aria: s.getAttribute('aria-label'), now: s.getAttribute('aria-valuenow')
  }))
};
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(MORE_JS, page=main, timeout=60)
    print("MENUS:", json.dumps(res.get("value", res), indent=1)[:7000])

    print("\n=== popout hover controls ===")
    for i, t in enumerate([p for p in cdp.pages() if "popout" in (p.get("url") or "")]):
        r = cdp.call(POPOUT_HOVER_JS, page=t, timeout=30)
        print(f"  popout {i}: {json.dumps(r.get('value', r))[:1500]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
