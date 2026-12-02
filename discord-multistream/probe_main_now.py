import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

JS = r"""
const out = {};
out.href = location.href;
out.title = document.title;
out.videoCount = document.querySelectorAll('video').length;
out.videos = [...document.querySelectorAll('video')].map(v => {
  const r = v.getBoundingClientRect();
  return {w: Math.round(r.width), h: Math.round(r.height), vw: v.videoWidth, vh: v.videoHeight,
          paused: v.paused, muted: v.muted, vol: v.volume,
          parentCls: v.parentElement ? String(v.parentElement.className).slice(0, 90) : null};
});
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))];
out.buttons = [...document.querySelectorAll('button,[role="button"]')].map(b => {
  const r = b.getBoundingClientRect();
  return {aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
          text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40),
          cls: String(b.className).slice(0, 80),
          x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)};
}).filter(b => (b.aria || b.text) && b.w > 0);
out.popOutBtnContext = (() => {
  const b = [...document.querySelectorAll('[aria-label="Pop Out"],[aria-label="Full Screen"]')][0];
  if (!b) return null;
  let p = b;
  const chain = [];
  for (let i = 0; i < 6 && p; i++) {
    chain.push({tag: p.tagName, cls: String(p.className).slice(0, 100), aria: p.getAttribute('aria-label'),
                text: (p.innerText || '').replace(/\s+/g, ' ').slice(0, 120)});
    p = p.parentElement;
  }
  return chain;
})();
out.streamCandidates = [...document.querySelectorAll('[class*="stream" i],[class*="viewer" i],[class*="video" i]')].slice(0, 40).map(e => {
  const r = e.getBoundingClientRect();
  return {tag: e.tagName, cls: String(e.className).slice(0, 110), w: Math.round(r.width), h: Math.round(r.height),
          x: Math.round(r.left), y: Math.round(r.top), hasVideo: !!e.querySelector('video'),
          text: (e.innerText || '').replace(/\s+/g, ' ').slice(0, 60)};
});
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    val = res.get("value", res)
    outdir = Path(__file__).resolve().parent / "scratch"
    outdir.joinpath("main-now.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("videos:", val.get("videoCount"), json.dumps(val.get("videos"))[:800])
    print("\naria:", json.dumps(val.get("aria"), indent=1)[:2600])
    print("\nPop Out context:", json.dumps(val.get("popOutBtnContext"), indent=1)[:1500])
    print("\nstream candidates:", json.dumps(val.get("streamCandidates"), indent=1)[:3000])
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "main-now.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
