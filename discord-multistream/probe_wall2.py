import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402
import multistream as ms  # noqa: E402
import win32 as w32  # noqa: E402

MENU_ITEMS_JS = r"""
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')];
const target = tiles.find(t => {
  const l = t.querySelector('[aria-label^="Call tile"]');
  const a = l ? l.getAttribute('aria-label') : '';
  return a && !a.includes('stream,') && !a.includes('.dikgun');
});
if (!target) return {ok: false};
const opts = target.querySelector('[aria-label="Options"]');
opts.click();
await new Promise(r => setTimeout(r, 700));
const out = {ok: true, tileAria: target.querySelector('[aria-label^="Call tile"]').getAttribute('aria-label'), items: []};
for (const m of document.querySelectorAll('[role="menu"]')) {
  for (const item of m.querySelectorAll('[role="menuitem"]')) {
    const lbl = item.querySelector('[class*="label_M3qk4j"]');
    const sliders = [...item.querySelectorAll('[class*="slider_OnqacX"],[role="slider"],[class*="sliderContainer"]')].map(s => ({
      cls: String(s.className).slice(0, 60), aria: s.getAttribute('aria-label'),
      role: s.getAttribute('role'), text: (s.textContent || '').slice(0, 30)
    }));
    out.items.push({label: lbl ? lbl.textContent.trim() : (item.textContent || '').trim().slice(0, 50),
                    sliderCount: sliders.length, sliders});
  }
}
document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true, keyCode: 27, which: 27}));
return out;
"""


def main() -> int:
    print("=== discord windows ===")
    for w in w32.windows():
        print(f"  hwnd={w['hwnd']} title={w['title']!r} rect={w['rect']} visible={w['visible_rect']}")
    pops = w32.stream_popouts()
    print("\n=== stream popouts ===")
    for p in pops:
        print(f"  {p['streamer']!r} hwnd={p['hwnd']} visible={p['visible_rect']}")

    mon = ms.pick_monitor({"monitor": "auto"})
    L, T, W, H = mon["work"]
    print(f"\nmonitor work: {mon['work']}")
    n = max(1, len(pops))
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    cw, ch = W // cols, H // rows
    for i, p in enumerate(sorted(pops, key=lambda x: x["streamer"].lower())):
        x, y = L + (i % cols) * cw, T + (i // cols) * ch
        ok, got = w32.place_window(p["hwnd"], x, y, cw, ch, p["streamer"])
        print(f"  place {p['streamer']!r}: want=({x},{y},{cw},{ch}) ok={ok} got={got}")

    main = cdp.main_target()
    res = cdp.call(MENU_ITEMS_JS, page=main, timeout=45)
    print("\n=== participant menu ===")
    print(json.dumps(res.get("value", res), indent=1)[:5000])
    # screenshot one popout again
    pages = [t for t in cdp.pages() if "popout" in (t.get("url") or "")]
    for i, t in enumerate(pages[:2]):
        try:
            print("screenshot:", cdp.screenshot(t, str(Path(__file__).resolve().parent / "scratch" / f"wall-shot-{i}.png")))
        except Exception as exc:
            print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
