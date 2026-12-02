import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CLICK_VOICE_PANEL_JS = r"""
// the "Voice Connected" panel in the bottom-left opens the call view
const els = [...document.querySelectorAll('div,button,[role="button"]')];
const hit = els.find(e => {
  const r = e.getBoundingClientRect();
  const t = (e.innerText || '').replace(/\s+/g, ' ');
  return r.width > 150 && r.height > 40 && r.left < 400 && r.top > 600 && t.includes('Voice Connected');
});
if (!hit) return {ok: false};
const out = {ok: true, text: (hit.innerText || '').replace(/\s+/g, ' ').slice(0, 120), tag: hit.tagName, cls: String(hit.className).slice(0, 90)};
hit.click();
return out;
"""

CHECK_JS = r"""
return {
  share: !!document.querySelector('button[aria-label="Share Your Screen"]'),
  callContainer: !!document.querySelector('[class*="callContainer"]'),
  tiles: [...document.querySelectorAll('[class*="tile_xFRALB"]')].map(t => {
    const l = t.querySelector('[aria-label^="Call tile"]');
    return l ? l.getAttribute('aria-label') : null;
  }).filter(Boolean),
  aria: [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))]
    .filter(a => /share|stream|watch|pop out|grid/i.test(a)).slice(0, 40)
};
"""

OPEN_SHARE_JS = r"""
const btn = document.querySelector('button[aria-label="Share Your Screen"]');
if (!btn) return {ok: false};
btn.click();
return {ok: true};
"""

MODAL_JS = r"""
const d = document.querySelector('[role="dialog"]');
if (!d) return {ok: false};
const out = {ok: true, label: d.getAttribute('aria-label'),
             text: (d.innerText || '').replace(/\s+/g, ' ').slice(0, 1500),
             buttons: [...d.querySelectorAll('button')].map(b => ({
               aria: b.getAttribute('aria-label'), text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60),
               disabled: !!b.disabled
             })).filter(b => b.aria || b.text),
             items: [...d.querySelectorAll('[role="button"],[role="tab"],[role="radio"],li,[class*="card"],[class*="tile"]')].map(e => {
               const r = e.getBoundingClientRect();
               return {tag: e.tagName, role: e.getAttribute('role'), aria: e.getAttribute('aria-label'),
                       text: (e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 90),
                       w: Math.round(r.width), h: Math.round(r.height),
                       hasImg: !!e.querySelector('img,video'), cls: String(e.className).slice(0, 80)};
             }).filter(x => x.w > 40 && x.h > 40).slice(0, 40)};
return out;
"""


def main() -> int:
    main = cdp.main_target()
    v = cdp.call(CLICK_VOICE_PANEL_JS, page=main, timeout=30)
    print("voice panel:", json.dumps(v.get("value", v))[:400])
    time.sleep(2.0)
    c = cdp.call(CHECK_JS, page=main, timeout=30)
    print("view:", json.dumps(c.get("value", c), indent=1)[:1500])
    s = cdp.call(OPEN_SHARE_JS, page=main, timeout=30)
    print("share:", json.dumps(s.get("value", s))[:300])
    time.sleep(2.5)
    m = cdp.call(MODAL_JS, page=main, timeout=45)
    val = m.get("value", m)
    outdir = Path(__file__).resolve().parent / "scratch"
    outdir.joinpath("golive4.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("MODAL:", json.dumps(val, indent=1)[:8000])
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "golive4.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
