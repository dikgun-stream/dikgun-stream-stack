import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

STATE_JS = r"""
const out = {};
out.tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')].map(t => {
  const lbl = t.querySelector('[aria-label^="Call tile"]');
  return {aria: lbl ? lbl.getAttribute('aria-label') : null,
          stream: !!t.querySelector('[class*="streamPreview"]'),
          text: (t.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60)};
});
out.videos = document.querySelectorAll('video').length;
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))]
  .filter(a => /watch|stream|pop|full|grid|volume|mute|eye/i.test(a)).slice(0, 60);
out.buttons = [...document.querySelectorAll('button,[role="button"]')].map(b => ({
  aria: b.getAttribute('aria-label'), text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40)
})).filter(b => b.aria || b.text).slice(0, 80);
return out;
"""

WATCH_JS = r"""
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')]
  .filter(t => t.querySelector('[aria-label^="Call tile, stream, "]'));
if (!tiles.length) return {ok: false, error: 'no stream tiles'};
const tile = tiles[0];
const btn = [...tile.querySelectorAll('button')].find(b => (b.innerText || '').includes('Watch Stream'));
if (!btn) return {ok: false, error: 'no watch button'};
const label = tile.querySelector('[aria-label^="Call tile, stream, "]').getAttribute('aria-label');
btn.click();
return {ok: true, label};
"""


def main() -> int:
    main = cdp.main_target()
    # close the call popout from the previous test
    for t in [p for p in cdp.pages() if "popout" in (p.get("url") or "")]:
        print("closing", t.get("title"))
        cdp.close_target(t["id"])
    time.sleep(1.0)
    r = cdp.call("document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,code:'Escape',keyCode:27})); return 1;",
                 page=main, timeout=10)
    time.sleep(0.5)

    s = cdp.call(STATE_JS, page=main, timeout=30)
    print("state:", json.dumps(s.get("value", s), indent=1)[:2500])

    w = cdp.call(WATCH_JS, page=main, timeout=30)
    print("\nwatch:", json.dumps(w.get("value", w))[:400])
    time.sleep(3.5)
    s2 = cdp.call(STATE_JS, page=main, timeout=30)
    print("\nstate after watch:", json.dumps(s2.get("value", s2), indent=1)[:3500])
    outdir = Path(__file__).resolve().parent / "scratch"
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "viewer-main.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
