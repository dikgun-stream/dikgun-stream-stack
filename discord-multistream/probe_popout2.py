import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

OPEN_JS = r"""
const tiles = [...document.querySelectorAll('[class*="tile_xFRALB"]')]
  .filter(t => (t.querySelector('[aria-label^="Call tile, stream, "]') || null));
if (!tiles.length) return {ok: false, error: 'no stream tiles'};
const tile = tiles[0];
const label = tile.querySelector('[aria-label^="Call tile, stream,"]') || tile.querySelector('[aria-label^="Call tile"]');
const opts = tile.querySelector('[aria-label="Options"]');
if (!opts) return {ok: false, error: 'no options button'};
opts.click();
return {ok: true, aria: label ? label.getAttribute('aria-label') : null};
"""

CLICK_ITEM_JS = r"""
const wanted = 'Pop Out Stream';
const menus = [...document.querySelectorAll('[role="menu"]')];
for (const m of menus) {
  for (const item of m.querySelectorAll('[role="menuitem"]')) {
    const t = (item.innerText || '').replace(/\s+/g, ' ').trim();
    if (t.includes(wanted)) { item.click(); return {ok: true, clicked: t}; }
  }
}
// labels may live in child spans rather than innerText
for (const m of menus) {
  for (const item of m.querySelectorAll('[role="menuitem"]')) {
    const t = (item.textContent || '').replace(/\s+/g, ' ').trim();
    if (t.includes(wanted)) { item.click(); return {ok: true, clicked: t}; }
  }
}
return {ok: false, menuTexts: menus.map(m => (m.innerText || '').slice(0, 200))};
"""

INSPECT_JS = r"""
const out = {};
out.name = window.name;
out.href = location.href;
out.title = document.title;
out.bodyLen = document.body ? document.body.innerHTML.length : -1;
out.videos = [...document.querySelectorAll('video')].map(v => {
  const r = v.getBoundingClientRect();
  return {w: Math.round(r.width), h: Math.round(r.height), vw: v.videoWidth, vh: v.videoHeight,
          paused: v.paused, muted: v.muted, vol: v.volume, cls: String(v.className).slice(0, 100),
          hasStream: !!(v.srcObject)};
});
out.audios = [...document.querySelectorAll('audio')].map(a => ({muted: a.muted, vol: a.volume, src: a.src ? 'src' : ''}));
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))].slice(0, 150);
out.text = (document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 600);
out.sliders = [...document.querySelectorAll('[role="slider"]')].map(s => ({
  aria: s.getAttribute('aria-label'), min: s.getAttribute('aria-valuemin'),
  max: s.getAttribute('aria-valuemax'), now: s.getAttribute('aria-valuenow')
}));
out.buttons = [...document.querySelectorAll('button,[role="button"]')].map(b => ({
  aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
  text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50),
  cls: String(b.className).slice(0, 90)
})).filter(b => b.aria || b.text).slice(0, 60);
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(OPEN_JS, page=main, timeout=30)
    print("open menu:", json.dumps(r.get("value", r))[:500])
    if not (r.get("value") or {}).get("ok"):
        return 1
    time.sleep(0.7)
    c = cdp.call(CLICK_ITEM_JS, page=main, timeout=30)
    print("click item:", json.dumps(c.get("value", c))[:800])
    time.sleep(3.0)

    pages = cdp.pages()
    print("\nTARGETS:")
    for t in pages:
        print(f"  [{t.get('type')}] {t.get('title')!r} {t.get('url')}")
    popouts = [t for t in pages if "popout" in (t.get("url") or "")]
    outdir = Path(__file__).resolve().parent / "scratch"
    if not popouts:
        print("NO POPOUT")
        return 2
    pop = popouts[0]
    info = cdp.call(INSPECT_JS, page=pop, timeout=45)
    val = info.get("value", info)
    outdir.joinpath("stream-popout.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("\nPOPOUT:", val.get("name"), val.get("href"), "videos:", len(val.get("videos", [])),
          "audios:", len(val.get("audios", [])))
    print("text:", val.get("text", "")[:400])
    print("sliders:", json.dumps(val.get("sliders"))[:800])
    print("aria:", json.dumps(val.get("aria", [])[:60])[:2500])
    print("videos:", json.dumps(val.get("videos"))[:1200])
    print("audios:", json.dumps(val.get("audios"))[:500])
    try:
        p = cdp.screenshot(pop, str(outdir / "stream-popout.png"))
        print("screenshot:", p)
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
