import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CLICK_POPOUT_JS = r"""
const btn = [...document.querySelectorAll('button')].find(b => b.getAttribute('aria-label') === 'Pop Out');
if (!btn) return {ok: false};
btn.click();
return {ok: true};
"""

INSPECT_JS = r"""
const out = {};
out.name = window.name;
out.href = location.href;
out.title = document.title;
out.videos = [...document.querySelectorAll('video')].map(v => {
  const r = v.getBoundingClientRect();
  return {w: Math.round(r.width), h: Math.round(r.height), vw: v.videoWidth, vh: v.videoHeight,
          paused: v.paused, muted: v.muted, vol: v.volume};
});
out.audios = document.querySelectorAll('audio').length;
out.aria = [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))];
out.buttons = [...document.querySelectorAll('button,[role="button"]')].map(b => ({
  aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
  text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40),
  cls: String(b.className).slice(0, 80)
})).filter(b => b.aria || b.text).slice(0, 80);
out.tiles = [...document.querySelectorAll('[class*="tile"]')].slice(0, 40).map(t => {
  const r = t.getBoundingClientRect();
  const lbl = t.querySelector('[aria-label^="Call tile"]');
  return {aria: lbl ? lbl.getAttribute('aria-label') : null,
          w: Math.round(r.width), h: Math.round(r.height), x: Math.round(r.left), y: Math.round(r.top),
          hasVideo: !!t.querySelector('video'), text: (t.innerText || '').replace(/\s+/g, ' ').slice(0, 60)};
});
out.text = (document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 500);
return out;
"""

OPEN_OPTIONS_JS = r"""
const out = {opened: false};
const btn = [...document.querySelectorAll('button,[role="button"]')].find(b => {
  const a = b.getAttribute('aria-label') || '';
  const t = (b.getAttribute('title') || '') + ' ' + (b.innerText || '');
  return /options|more|settings/i.test(a + ' ' + t);
});
if (btn) { btn.click(); out.opened = true; out.aria = btn.getAttribute('aria-label'); out.text = (btn.innerText || '').slice(0, 40); }
else out.error = 'no options-like button';
await new Promise(r => setTimeout(r, 600));
out.menus = [...document.querySelectorAll('[role="menu"]')].map(m => ({
  cls: String(m.className).slice(0, 80),
  items: [...m.querySelectorAll('[role="menuitem"],[role="menuitemcheckbox"]')].map(i => {
    const lbl = i.querySelector('[class*="label_M3qk4j"]');
    return {label: lbl ? lbl.textContent.trim() : (i.textContent || '').trim().slice(0, 50),
            role: i.getAttribute('role'), checked: i.getAttribute('aria-checked')};
  })
}));
return out;
"""


def main() -> int:
    main = cdp.main_target()
    # close per-stream popouts so participants return to the main call grid
    for t in [p for p in cdp.pages() if "popout" in (p.get("url") or "")]:
        print("closing", t.get("title"))
        cdp.close_target(t["id"])
    time.sleep(1.5)
    print("remaining pages:", [(t.get("title"), t.get("url")) for t in cdp.pages()])

    r = cdp.call(CLICK_POPOUT_JS, page=main, timeout=30)
    print("click Pop Out:", json.dumps(r.get("value", r))[:300])
    time.sleep(3.0)

    pages = cdp.pages()
    print("\nTARGETS:")
    for t in pages:
        print(f"  [{t.get('type')}] {t.get('title')!r} {t.get('url')}")
    pops = [p for p in pages if "popout" in (p.get("url") or "")]
    outdir = Path(__file__).resolve().parent / "scratch"
    if not pops:
        print("NO CALL POPOUT")
        return 2
    pop = pops[0]
    info = cdp.call(INSPECT_JS, page=pop, timeout=45)
    val = info.get("value", info)
    outdir.joinpath("call-popout.json").write_text(json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("\nname:", val.get("name"), "title:", val.get("title"))
    print("videos:", json.dumps(val.get("videos"))[:800])
    print("aria:", json.dumps(val.get("aria"), indent=1)[:2500])
    print("tiles:", json.dumps(val.get("tiles"), indent=1)[:3000])
    print("buttons:", json.dumps(val.get("buttons"), indent=1)[:2500])
    print("text:", val.get("text", "")[:300])
    print("\n=== options menu ===")
    m = cdp.call(OPEN_OPTIONS_JS, page=pop, timeout=30)
    print(json.dumps(m.get("value", m), indent=1)[:4000])
    try:
        print("screenshot:", cdp.screenshot(pop, str(outdir / "call-popout.png")))
    except Exception as exc:
        print("screenshot failed:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
