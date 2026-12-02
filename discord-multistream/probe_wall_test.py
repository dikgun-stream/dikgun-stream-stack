import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402
import multistream as ms  # noqa: E402

OPEN_STREAM_JS = r"""
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')]
  .filter(t => t.querySelector('[aria-label^="Call tile, stream, "]'));
const results = [];
for (const tile of tiles) {
  const label = tile.querySelector('[aria-label^="Call tile, stream,"]');
  const opts = tile.querySelector('[aria-label="Options"]');
  if (!opts) { results.push({aria: label.getAttribute('aria-label'), error: 'no options'}); continue; }
  opts.click();
  await new Promise(r => setTimeout(r, 250));
  let clicked = null;
  for (const m of document.querySelectorAll('[role="menu"]')) {
    for (const item of m.querySelectorAll('[role="menuitem"]')) {
      const t = (item.textContent || '').replace(/\s+/g, ' ').trim();
      if (t.includes('Pop Out Stream')) { item.click(); clicked = t; break; }
    }
    if (clicked) break;
  }
  results.push({aria: label.getAttribute('aria-label'), clicked});
  await new Promise(r => setTimeout(r, 900));
}
return results;
"""

MENU_ITEMS_JS = r"""
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')];
const tile = tiles.find(t => t.querySelector('[aria-label="Call tile, sigmund"]')) ||
             tiles.find(t => !t.querySelector('[class*="streamPreview"]') && !(t.querySelector('[aria-label^="Call tile, .dikgun"]')));
if (!tile) return {ok: false, tiles: tiles.map(t => (t.querySelector('[aria-label^="Call tile"]') || {}).getAttribute ? t.querySelector('[aria-label^="Call tile"]').getAttribute('aria-label') : null)};
const opts = tile.querySelector('[aria-label="Options"]');
opts.click();
await new Promise(r => setTimeout(r, 600));
const out = {ok: true, items: []};
for (const m of document.querySelectorAll('[role="menu"]')) {
  for (const item of m.querySelectorAll('[role="menuitem"]')) {
    const label = item.querySelector('[class*="label_M3qk4j"]') ? item.querySelector('[class*="label_M3qk4j"]').textContent.trim() : '';
    const sliders = [...item.querySelectorAll('[class*="slider_OnqacX"],[role="slider"]')].map(s => ({
      aria: s.getAttribute('aria-label'), role: s.getAttribute('role'),
      now: s.getAttribute('aria-valuenow'), text: s.textContent.trim().slice(0, 30)
    }));
    out.items.push({label, sliders, hasSlider: sliders.length > 0});
  }
}
document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true, keyCode: 27, which: 27}));
return out;
"""


def main() -> int:
    main = cdp.main_target()
    outdir = Path(__file__).resolve().parent / "scratch"
    print("open stream popouts for all stream tiles:")
    r = cdp.call(OPEN_STREAM_JS, page=main, timeout=60)
    print(json.dumps(r.get("value", r), indent=1)[:1200])
    time.sleep(2.5)

    pages = cdp.pages()
    popouts = [t for t in pages if "popout" in (t.get("url") or "")]
    print(f"\npopout targets: {len(popouts)}")
    for t in popouts:
        print(f"  {t.get('title')!r} name-ish url={t.get('url')}")

    # tile 2 popouts side by side on the auto monitor
    mon = ms.pick_monitor({"monitor": "auto"})
    print("\nmonitor:", mon["work"], "primary:", mon["primary"])
    L, T, W, H = mon["work"]
    n = max(1, len(popouts))
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    cw, ch = W // cols, H // rows
    for i, t in enumerate(popouts):
        info = cdp.browser("Browser.getWindowForTarget", {"targetId": t["id"]})
        win = info["windowId"]
        x = L + (i % cols) * cw
        y = T + (i // cols) * ch
        cdp.browser("Browser.setWindowBounds", {"windowId": win,
                                                "bounds": {"left": x, "top": y, "width": cw, "height": ch,
                                                           "windowState": "normal"}})
        time.sleep(0.5)
        after = cdp.browser("Browser.getWindowForTarget", {"targetId": t["id"]})
        print(f"  tile {i}: win={win} want=({x},{y}) {cw}x{ch} got={after.get('bounds')}")
        try:
            p = cdp.screenshot(t, str(outdir / f"wall-{i}.png"))
            print("    screenshot:", p)
        except Exception as exc:
            print("    screenshot failed:", exc)

    print("\nparticipant menu items (looking for Stream Volume):")
    m = cdp.call(MENU_ITEMS_JS, page=main, timeout=45)
    print(json.dumps(m.get("value", m), indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
