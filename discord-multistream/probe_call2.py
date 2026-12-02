import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

JS = r"""
const out = {};
out.href = location.href;
out.panelText = '';
// voice connection panel bottom-left
for (const sel of ['[class*="panels_"]', '[class*="voicePanel"]', '[class*="connection_"]', '[class*="rtcConnection"]']) {
  const els = document.querySelectorAll(sel);
  for (const e of els) {
    const t = (e.innerText || '').replace(/\s+/g, ' ').trim();
    if (t) out.panelText += '[' + sel + '] ' + t.slice(0, 300) + '\n';
  }
}
out.disconnect = [...document.querySelectorAll('[aria-label*="Disconnect" i]')].map(e => {
  let p = e; const chain = [];
  for (let i = 0; i < 5 && p; i++) { chain.push({tag: p.tagName, cls: String(p.className).slice(0, 80), text: (p.innerText || '').replace(/\s+/g, ' ').slice(0, 120)}); p = p.parentElement; }
  return chain;
});
// channel header
out.headers = [...document.querySelectorAll('[class*="header" i]')].slice(0, 30).map(e => ({
  cls: String(e.className).slice(0, 100),
  text: (e.innerText || '').replace(/\s+/g, ' ').slice(0, 160),
  w: Math.round(e.getBoundingClientRect().width), x: Math.round(e.getBoundingClientRect().left),
})).filter(h => h.text);
// any element whose visible text mentions watching/streaming
const hits = [];
const re = /watch|streaming|stream|live|grid|non-video|participants/i;
for (const el of document.querySelectorAll('div,span,button,[role="button"],[role="menuitem"]')) {
  if (hits.length >= 80) break;
  const t = (el.childElementCount === 0 ? (el.textContent || '') : (el.innerText || '')).replace(/\s+/g, ' ').trim();
  if (!t || t.length > 90 || !re.test(t)) continue;
  const r = el.getBoundingClientRect();
  if (r.width < 10 || r.height < 8) continue;
  hits.push({tag: el.tagName, cls: String(el.className).slice(0, 110), text: t,
             w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.left), y: Math.round(r.top),
             aria: el.getAttribute('aria-label'), title: el.getAttribute('title')});
}
out.textHits = hits;
out.canvas = document.querySelectorAll('canvas').length;
out.iframes = [...document.querySelectorAll('iframe')].map(f => ({src: f.src, cls: f.className})).slice(0, 10);
out.videoLike = [...document.querySelectorAll('video,[class*="video" i],[class*="stream" i],[class*="tile" i],[class*="avatar" i]')].slice(0, 60).map(e => ({
  tag: e.tagName, cls: String(e.className).slice(0, 130),
  w: Math.round(e.getBoundingClientRect().width), h: Math.round(e.getBoundingClientRect().height),
  aria: e.getAttribute('aria-label'),
}));
return out;
"""


def main() -> int:
    # all targets via the browser endpoint, including any Electron windows
    try:
        res = cdp.browser("Target.getTargets")
        infos = res.get("targetInfos", [])
        print("browser targets:")
        for t in infos:
            print(f"  [{t.get('type')}] {t.get('title')!r} {t.get('url')[:90]} attached={t.get('attached')}")
    except Exception as exc:
        print("Target.getTargets failed:", exc)

    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    val = res.get("value", res)
    Path(__file__).resolve().parent.joinpath("scratch", "live-call2.json").write_text(
        json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("\npanelText:\n", val.get("panelText"))
    print("\ndisconnect chain:\n", json.dumps(val.get("disconnect", []))[:1500])
    print("\ntextHits:\n", json.dumps(val.get("textHits", [])[:40], indent=1)[:6000])
    print("\ncanvas:", val.get("canvas"), "iframes:", val.get("iframes"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
