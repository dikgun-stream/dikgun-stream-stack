import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

CLICK_JS = r"""
const links = [...document.querySelectorAll('a[aria-label]')];
const t = links.find(a => (a.getAttribute('aria-label') || '').startsWith('#12 - TRIO'));
if (!t) return {ok: false, labels: links.map(a => (a.getAttribute('aria-label') || '').slice(0, 60)).slice(0, 30)};
t.click();
return {ok: true, label: t.getAttribute('aria-label').slice(0, 120)};
"""

INSPECT_JS = r"""
const out = {};
out.href = location.href;
out.winTitle = document.title;
// header title
const hdr = [...document.querySelectorAll('[class*="header" i]')].map(e => {
  const t = (e.innerText || '').replace(/\s+/g, ' ').trim();
  const r = e.getBoundingClientRect();
  return {text: t.slice(0, 120), cls: String(e.className).slice(0, 80), x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width)};
}).filter(h => h.text && h.w > 200 && h.y < 140);
out.header = hdr.slice(0, 8);
out.videos = [...document.querySelectorAll('video')].map(v => {
  const r = v.getBoundingClientRect();
  return {w: Math.round(r.width), h: Math.round(r.height), vw: v.videoWidth, vh: v.videoHeight,
          paused: v.paused, muted: v.muted, cls: String(v.className).slice(0, 100)};
});
out.streamish = [...document.querySelectorAll('[class*="stream" i],[class*="tile" i],[class*="call" i]')].slice(0, 40).map(e => {
  const r = e.getBoundingClientRect();
  return {tag: e.tagName, cls: String(e.className).slice(0, 120), w: Math.round(r.width), h: Math.round(r.height),
          x: Math.round(r.left), y: Math.round(r.top), aria: e.getAttribute('aria-label'),
          hasVideo: !!e.querySelector('video'), text: (e.innerText || '').replace(/\s+/g, ' ').slice(0, 80)};
});
// buttons in main area and their labels
out.buttons = [...document.querySelectorAll('button,[role="button"]')].map(b => {
  const r = b.getBoundingClientRect();
  return {aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
          text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60),
          x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)};
}).filter(b => b.w > 10 && b.h > 10);
// text hits in main area
const hits = [];
for (const el of document.querySelectorAll('div,span,button')) {
  if (hits.length >= 60) break;
  const t = (el.childElementCount === 0 ? el.textContent : el.innerText || '').replace(/\s+/g, ' ').trim();
  if (!t || t.length > 80 || !/live|watch|stream|pop ?out|grid|participant/i.test(t)) continue;
  const r = el.getBoundingClientRect();
  if (r.width < 10 || r.height < 8 || r.left < 340) continue;
  hits.push({text: t, cls: String(el.className).slice(0, 100), x: Math.round(r.left), y: Math.round(r.top),
             w: Math.round(r.width), h: Math.round(r.height)});
}
out.textHits = hits;
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(CLICK_JS, page=main, timeout=30)
    print("click #12:", json.dumps(r.get("value", r))[:800])
    time.sleep(3)
    res = cdp.call(INSPECT_JS, page=main, timeout=60)
    val = res.get("value", res)
    Path(__file__).resolve().parent.joinpath("scratch", "live-call4.json").write_text(
        json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("\nheader:", json.dumps(val.get("header"), indent=1)[:1500])
    print("\nvideos:", json.dumps(val.get("videos"), indent=1)[:2000])
    print("\ntextHits:", json.dumps(val.get("textHits", []), indent=1)[:4000])
    print("\nstreamish sample:", json.dumps(val.get("streamish", [])[:12], indent=1)[:3000])
    print("\nbuttons count:", len(val.get("buttons", [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
