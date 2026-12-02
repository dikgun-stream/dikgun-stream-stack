import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OPEN_CALL_JS = r"""
// open the connected voice channel's call view (click its channel row)
const links = [...document.querySelectorAll('a[aria-label]')];
const mine = links.find(a => (a.getAttribute('aria-label') || '').startsWith('#12 - TRIO'));
if (mine) { mine.click(); return {ok: true}; }
return {ok: false, labels: links.map(a => (a.getAttribute('aria-label') || '').slice(0, 40)).slice(0, 20)};
"""

SHARE_JS = r"""
const btn = [...document.querySelectorAll('button')].find(b => b.getAttribute('aria-label') === 'Share Your Screen');
if (!btn) return {ok: false, labels: [...document.querySelectorAll('button')].map(b => b.getAttribute('aria-label')).filter(Boolean).slice(0, 40)};
btn.click();
return {ok: true};
"""

MODAL_JS = r"""
const out = {};
const dialogs = [...document.querySelectorAll('[role="dialog"]')];
out.dialogCount = dialogs.length;
out.dialogs = dialogs.map(d => ({
  label: d.getAttribute('aria-label'),
  cls: String(d.className).slice(0, 100),
  text: (d.innerText || '').replace(/\s+/g, ' ').slice(0, 500),
  buttons: [...d.querySelectorAll('button')].map(b => ({
    aria: b.getAttribute('aria-label'), text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40),
    cls: String(b.className).slice(0, 70)
  })).filter(b => b.aria || b.text),
}));
out.videoCount = document.querySelectorAll('video').length;
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))]
  .filter(a => /go live|stream|share|screen|application|window|quality|sound|audio/i.test(a)).slice(0, 80);
out.textHits = [];
for (const el of document.querySelectorAll('[role="dialog"] *')) {
  if (el.children.length) continue;
  const t = (el.textContent || '').replace(/\s+/g, ' ').trim();
  if (t && t.length < 80 && /tarkov|stream|screen|window|application|quality|sound|audio|go live/i.test(t)) {
    out.textHits.push(t);
    if (out.textHits.length >= 60) break;
  }
}
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(OPEN_CALL_JS, page=main, timeout=30)
    print("open call:", json.dumps(r.get("value", r))[:300])
    time.sleep(1.5)
    s = cdp.call(SHARE_JS, page=main, timeout=30)
    print("share:", json.dumps(s.get("value", s))[:600])
    time.sleep(2.5)
    m = cdp.call(MODAL_JS, page=main, timeout=45)
    val = m.get("value", m)
    outdir = Path(__file__).resolve().parent / "scratch"
    outdir.joinpath("golive-modal.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print(json.dumps(val, indent=1)[:7000])
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "golive.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
