import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

JS = r"""
const els = [...document.querySelectorAll('*')].filter(e => {
  const t = (e.innerText || '').replace(/\s+/g, ' ');
  return t.includes('Voice Connected') && t.length < 200;
}).map(e => {
  const r = e.getBoundingClientRect();
  return {tag: e.tagName, cls: String(e.className).slice(0, 100), w: Math.round(r.width), h: Math.round(r.height),
          x: Math.round(r.left), y: Math.round(r.top),
          text: (e.innerText || '').replace(/\s+/g, ' ').slice(0, 120), role: e.getAttribute('role')};
}).filter(x => x.w > 100);
// smallest container is the connection line
els.sort((a, b) => a.w * a.h - b.w * b.h);
let clicked = null;
if (els.length) {
  const smallest = els[0];
  // click the closest ancestor that looks like the whole voice panel row
  let target = null;
  const all = [...document.querySelectorAll('*')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 180 && r.height > 45 && r.left < 400 && r.top > 450 && r.top < 700 &&
           (e.innerText || '').includes('Voice Connected');
  });
  target = all.sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0] || null;
  if (target) { target.click(); clicked = {tag: target.tagName, cls: String(target.className).slice(0, 100)}; }
}
await new Promise(r => setTimeout(r, 1200));
return {els, clicked,
        share: !!document.querySelector('button[aria-label="Share Your Screen"]'),
        callContainer: !!document.querySelector('[class*="callContainer"]')};
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(JS, page=main, timeout=30)
    val = r.get("value", r)
    print(json.dumps(val, indent=1)[:4000])
    outdir = Path(__file__).resolve().parent / "scratch"
    try:
        print("screenshot:", cdp.screenshot(main, str(outdir / "voicepanel.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
