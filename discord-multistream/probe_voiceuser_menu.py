import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

FIND_JS = r"""
const users = [...document.querySelectorAll('[class*="voiceUser"]')];
const rows = [];
for (const u of users) {
  let a = u;
  for (let i = 0; i < 6 && a; i++) { a = a.parentElement; }
  // climb until an element carrying a channel aria-label
  let chan = null;
  let el = u;
  for (let i = 0; i < 8 && el; i++) {
    const label = el.getAttribute && el.getAttribute('aria-label');
    if (label && label.startsWith('#')) { chan = label; break; }
    el = el.parentElement;
  }
  const r = u.getBoundingClientRect();
  rows.push({text: (u.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80),
             cls: String(u.className).slice(0, 80), x: Math.round(r.left), y: Math.round(r.top),
             w: Math.round(r.width), h: Math.round(r.height), chan: chan ? chan.slice(0, 40) : null});
}
return rows;
"""

OPEN_CTX_JS = r"""
const which = __WHICH__;
const users = [...document.querySelectorAll('[class*="voiceUser"]')].filter(u => {
  const r = u.getBoundingClientRect();
  return r.width > 50 && r.height > 10;
});
const u = users[which];
if (!u) return {ok: false, count: users.length, texts: users.map(x => (x.innerText || '').slice(0, 40))};
const r = u.getBoundingClientRect();
const x = r.left + 40, y = r.top + r.height / 2;
u.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: x, clientY: y, button: 2}));
return {ok: true, text: (u.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60)};
"""

MENU_JS = r"""
const out = {menus: []};
for (const m of document.querySelectorAll('[role="menu"]')) {
  const items = [];
  for (const i of m.querySelectorAll('[role="menuitem"]')) {
    const lbl = i.querySelector('[class*="label_M3qk4j"]');
    const sliders = [...i.querySelectorAll('[class*="slider_OnqacX"],[role="slider"],[aria-valuenow]')].map(s => ({
      aria: s.getAttribute('aria-label'), role: s.getAttribute('role'), now: s.getAttribute('aria-valuenow'),
      cls: String(s.className).slice(0, 50)
    }));
    items.push({label: lbl ? lbl.textContent.trim() : (i.textContent || '').trim().slice(0, 40), sliders});
  }
  out.menus.push(items);
}
out.allSliders = [...document.querySelectorAll('[class*="slider_OnqacX"],[role="slider"],[aria-valuenow]')].map(s => ({
  aria: s.getAttribute('aria-label'), now: s.getAttribute('aria-valuenow'),
  cls: String(s.className).slice(0, 50)
}));
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(FIND_JS, page=main, timeout=30)
    rows = res.get("value", res)
    print("voiceUser rows:", json.dumps(rows, indent=1)[:4000])
    # pick rows that are visible on screen (y within 0..1100)
    cand = [i for i, r in enumerate(rows) if r.get("h", 0) > 10 and r.get("w", 0) > 50]
    print("candidates:", cand)
    for which in cand[:3]:
        print(f"\n--- context menu on row {which} ({rows[which]['text']!r}) ---")
        o = cdp.call(OPEN_CTX_JS.replace("__WHICH__", str(which)), page=main, timeout=30)
        print("open:", json.dumps(o.get("value", o))[:400])
        time.sleep(0.8)
        m = cdp.call(MENU_JS, page=main, timeout=30)
        print(json.dumps(m.get("value", m), indent=1)[:4000])
        cdp.call("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,keyCode:27})); document.body.click(); return 1;", page=main, timeout=10)
        time.sleep(0.4)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
