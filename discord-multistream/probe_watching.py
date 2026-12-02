import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

WATCH_JS = r"""
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')]
  .filter(t => t.querySelector('[aria-label^="Call tile, stream, "]'));
const tile = tiles[0];
if (!tile) return {ok: false};
const label = tile.querySelector('[aria-label^="Call tile, stream, "]').getAttribute('aria-label');
const btn = [...tile.querySelectorAll('button')].find(b => (b.innerText || '').includes('Watch Stream'));
if (!btn) return {ok: false, label};
btn.click();
return {ok: true, label};
"""

INSPECT_JS = r"""
const out = {};
out.videos = [...document.querySelectorAll('video')].map(v => {
  const r = v.getBoundingClientRect();
  return {w: Math.round(r.width), h: Math.round(r.height), vw: v.videoWidth, vh: v.videoHeight,
          paused: v.paused, muted: v.muted, vol: v.volume, cls: String(v.className).slice(0, 80)};
});
out.sliders = [...document.querySelectorAll('[role="slider"],[aria-valuenow],[class*="slider_OnqacX"]')].map(s => ({
  aria: s.getAttribute('aria-label'), now: s.getAttribute('aria-valuenow'), role: s.getAttribute('role'),
  cls: String(s.className).slice(0, 60)
}));
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))]
  .filter(a => /volume|mute|stream|zoom|full|pop|grid|quality|settings/i.test(a)).slice(0, 80);
out.buttons = [...document.querySelectorAll('button,[role="button"]')].map(b => ({
  aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
  text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40),
})).filter(b => b.aria || b.text).slice(0, 80);
out.text = (document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 500);
out.streamViewer = [...document.querySelectorAll('[class*="stream" i]')].slice(0, 30).map(e => ({
  cls: String(e.className).slice(0, 100), tag: e.tagName,
  w: Math.round(e.getBoundingClientRect().width), h: Math.round(e.getBoundingClientRect().height)
}));
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(WATCH_JS, page=main, timeout=30)
    print("watch:", json.dumps(r.get("value", r))[:400])
    time.sleep(3.0)
    res = cdp.call(INSPECT_JS, page=main, timeout=45)
    val = res.get("value", res)
    outdir = Path(__file__).resolve().parent / "scratch"
    outdir.joinpath("watching.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("\nvideos:", json.dumps(val.get("videos"), indent=1)[:1200])
    print("\nsliders:", json.dumps(val.get("sliders"), indent=1)[:2500])
    print("\naria:", json.dumps(val.get("aria"), indent=1)[:2500])
    print("\ntext:", val.get("text", "")[:400])
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "watching.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
