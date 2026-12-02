import json
import sys
import time
from pathlib import Path

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402
import win32 as w32  # noqa: E402

JS = r"""
const out = {};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const share = () => document.querySelector('button[aria-label="Share Your Screen"]');
out.callViewBefore = !!share();
if (!share()) {
  const el = [...document.querySelectorAll('[role="button"],[class*="rtcConnectionStatus"]')].find(e => {
    const r = e.getBoundingClientRect();
    return r.width > 100 && r.height > 8 && (e.innerText || "").includes("Voice Connected");
  });
  out.voicePanelFound = !!el;
  if (el) el.click();
  await sleep(900);
}
out.callViewAfter = !!share();
const tiles = () => [...document.querySelectorAll('[aria-label^="Call tile, stream, "]')];
out.tileCount = tiles().length;
out.tileNames = tiles().map(t => t.getAttribute("aria-label"));
out.opened = [];
for (const el of tiles()) {
  const name = el.getAttribute("aria-label");
  let tile = el;
  for (let i = 0; i < 6 && tile; i++) {
    if (tile.querySelector('[aria-label="Options"]')) break;
    tile = tile.parentElement;
  }
  const opts = tile && tile.querySelector('[aria-label="Options"]');
  out.opened.push({ name, hasOpts: !!opts });
  if (!opts) continue;
  opts.click();
  await sleep(350);
  let clicked = false;
  outer: for (const menu of document.querySelectorAll('[role="menu"]')) {
    for (const item of menu.querySelectorAll('[role="menuitem"]')) {
      if ((item.textContent || "").includes("Pop Out Stream")) { item.click(); clicked = true; break outer; }
    }
  }
  out.opened[out.opened.length - 1].clicked = clicked;
  await sleep(900);
}
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=120)
    print(json.dumps(res.get("value", res), indent=2)[:5000])
    time.sleep(2)
    print("windows:")
    for w in w32.stream_popouts():
        print(f"  {w['streamer']!r} hwnd={w['hwnd']} visible={w['visible_rect']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
