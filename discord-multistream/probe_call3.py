import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cdp  # noqa: E402

JS = r"""
const out = {};
// header buttons
out.headerButtons = [...document.querySelectorAll('button,[role="button"]')].map(b => {
  const r = b.getBoundingClientRect();
  return {aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
          text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 60),
          cls: String(b.className).slice(0, 100),
          x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)};
}).filter(b => b.y > 60 && b.y < 140 && b.w > 10).slice(0, 40);

// member rows in the members sidebar (current channel)
out.memberRows = [...document.querySelectorAll('[class*="member" i]')].map(e => {
  const t = (e.innerText || '').replace(/\s+/g, ' ').trim();
  const r = e.getBoundingClientRect();
  return {cls: String(e.className).slice(0, 90), text: t.slice(0, 120), y: Math.round(r.top),
          w: Math.round(r.width), h: Math.round(r.height)};
}).filter(x => x.text && x.h > 20 && x.w > 100).slice(0, 40);

// LIVE badges and their row context
const badges = [];
for (const el of document.querySelectorAll('*')) {
  if (badges.length >= 25) break;
  const t = (el.textContent || '').trim();
  if (t !== 'LIVE' && t !== 'Live') continue;
  const r = el.getBoundingClientRect();
  if (r.width < 20 || r.height < 10) continue;
  let row = el;
  for (let i = 0; i < 6 && row.parentElement; i++) row = row.parentElement;
  badges.push({y: Math.round(r.top), x: Math.round(r.left),
               rowText: (row.innerText || '').replace(/\s+/g, ' ').slice(0, 140)});
}
out.liveBadges = badges;

// the member list container for the call view (if present)
out.voicePanelButtons = [...document.querySelectorAll('[class*="panels_"] button')].map(b => ({
  aria: b.getAttribute('aria-label'), title: b.getAttribute('title'),
  text: (b.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50),
  x: Math.round(b.getBoundingClientRect().left), y: Math.round(b.getBoundingClientRect().top),
})).filter(b => b.aria || b.text);
// chat / voice view switch buttons
out.viewSwitch = [...document.querySelectorAll('[aria-label]')].map(e => ({
  aria: e.getAttribute('aria-label'), tag: e.tagName, cls: String(e.className).slice(0, 90),
  x: Math.round(e.getBoundingClientRect().left), y: Math.round(e.getBoundingClientRect().top),
})).filter(e => /voice|chat|call|grid|participant/i.test(e.aria || '')).slice(0, 30);
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    val = res.get("value", res)
    Path(__file__).resolve().parent.joinpath("scratch", "live-call3.json").write_text(
        json.dumps(val, indent=2)[:600000], encoding="utf-8")
    print("headerButtons:")
    for b in val.get("headerButtons", []):
        print(f"  x={b['x']:4} y={b['y']:3} {b['w']}x{b['h']} aria={b['aria']!r} title={b['title']!r} text={b['text']!r} cls={b['cls'][:60]}")
    print("\nliveBadges:")
    for b in val.get("liveBadges", []):
        print(f"  y={b['y']:5} x={b['x']:4} row={b['rowText']!r}")
    print("\nmemberRows:")
    for m in val.get("memberRows", [])[:20]:
        print(f"  y={m['y']:5} {m['w']}x{m['h']} {m['text']!r}")
    print("\nvoicePanelButtons:")
    for b in val.get("voicePanelButtons", []):
        print(f"  {b}")
    print("\nviewSwitch:")
    for v in val.get("viewSwitch", []):
        print(f"  {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
