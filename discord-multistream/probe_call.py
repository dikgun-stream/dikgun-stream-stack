import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

JS = r"""
const out = {};
out.title = document.title;
out.href = location.href;
out.winName = window.name;
out.bodySize = document.body ? document.body.innerHTML.length : -1;
out.videos = [...document.querySelectorAll('video')].map(v => {
  const r = v.getBoundingClientRect();
  const p = v.parentElement ? v.parentElement.getBoundingClientRect() : null;
  return {cls: String(v.className).slice(0, 120), w: Math.round(r.width), h: Math.round(r.height),
          vw: v.videoWidth, vh: v.videoHeight, paused: v.paused, muted: v.muted, vol: v.volume,
          parentCls: v.parentElement ? String(v.parentElement.className).slice(0, 140) : null,
          grandCls: v.parentElement && v.parentElement.parentElement ? String(v.parentElement.parentElement.className).slice(0, 140) : null};
});
out.audios = document.querySelectorAll('audio').length;
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))].slice(0, 250);
out.buttons = [...new Set([...document.querySelectorAll('button,[role="button"]')].map(e => ({
  label: (e.getAttribute('aria-label') || e.getAttribute('title') || (e.textContent || '').trim()).slice(0, 80),
  cls: String(e.className).slice(0, 90),
})) )].slice(0, 150);
out.dialogs = [...document.querySelectorAll('[role="dialog"]')].map(d => ({
  label: d.getAttribute('aria-label'),
  text: (d.innerText || '').replace(/\s+/g, ' ').slice(0, 300),
  buttons: [...d.querySelectorAll('button')].map(b => (b.getAttribute('aria-label') || b.textContent || '').trim()).slice(0, 25),
}));
out.listItems = [...document.querySelectorAll('[data-list-item-id]')].map(e => ({
  id: e.getAttribute('data-list-item-id'), cls: String(e.className).slice(0, 100),
})).slice(0, 80);
out.labels = ['x'];
out.interestingEls = [];
const re = /stream|watch|pop ?out|grid|non-video|nonvideo|participant|screen share|share your screen|go live/i;
for (const el of document.querySelectorAll('*')) {
  if (out.interestingEls.length >= 90) break;
  const attrs = [el.getAttribute('aria-label'), el.getAttribute('title'), el.getAttribute('data-tooltip')].filter(Boolean).join(' | ');
  const hit = re.test(attrs) || re.test(String(el.className));
  if (!hit) continue;
  const r = el.getBoundingClientRect();
  if (r.width < 8 || r.height < 8) continue;
  out.interestingEls.push({
    tag: el.tagName, cls: String(el.className).slice(0, 130), attrs,
    w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.left), y: Math.round(r.top),
    text: (el.textContent || '').replace(/\s+/g, ' ').slice(0, 80),
    hasVideo: !!el.querySelector('video'), hasAvatar: !!el.querySelector('img[src*="/avatars/"]'),
  });
}
return out;
"""


def main() -> int:
    pages = cdp.pages()
    print("TARGETS:")
    for t in pages:
        print(f"  [{t.get('type')}] id={t.get('id')} title={t.get('title')!r} url={t.get('url')}")
    try:
        main = cdp.main_target()
    except Exception as exc:
        print("no main:", exc)
        return 1
    res = cdp.call(JS, page=main, timeout=60)
    val = res.get("value", res)
    out = Path(__file__).resolve().parent / "scratch" / "live-call.json"
    out.write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print(f"\nwrote {out}")
    print("videos:", len(val.get("videos", [])), "audios:", val.get("audios"))
    print("aria sample:", json.dumps(val.get("aria", [])[:80])[:2000])
    print("dialogs:", json.dumps(val.get("dialogs", []))[:800])
    print("interesting:", json.dumps(val.get("interestingEls", [])[:20], indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
