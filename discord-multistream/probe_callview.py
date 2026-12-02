import json
import sys
import time
from pathlib import Path

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402
import win32 as w32  # noqa: E402

JS = r"""
const out = {candidates: []};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const panel = [...document.querySelectorAll('[class*="panels_"], [class*="rtcConnectionStatus"]')][0] || document.body;
for (const e of panel.querySelectorAll('*')) {
  const t = (e.innerText || "").replace(/\s+/g, " ").trim();
  if (!t || t.length > 160) continue;
  const r = e.getBoundingClientRect();
  if (r.width < 40 || r.height < 10) continue;
  if (!/TRIO|Voice Connected|Voice Details/.test(t)) continue;
  out.candidates.push({
    tag: e.tagName, role: e.getAttribute("role"), cls: String(e.className).slice(0, 90),
    text: t.slice(0, 120), w: Math.round(r.width), h: Math.round(r.height),
    x: Math.round(r.left), y: Math.round(r.top), href: e.getAttribute("href")
  });
}
function share() { return !!document.querySelector('button[aria-label="Share Your Screen"]'); }
out.before = share();
// click the exact "Voice Details / Voice Connected" status button
const statusBtn = [...panel.querySelectorAll('[role="button"]')].find(e => {
  const t = (e.innerText || "").replace(/\s+/g, " ").trim();
  return /^Voice Details\s+Voice Connected/.test(t);
});
out.statusBtnFound = !!statusBtn;
if (statusBtn) { statusBtn.click(); await sleep(900); }
out.afterStatusClick = share();
if (!share()) {
  // try the channel name link inside the voice panel
  const links = [...panel.querySelectorAll('a, [role="link"], [class*="channel"]')].filter(e => (e.innerText || "").includes("TRIO"));
  out.linkCount = links.length;
  if (links.length) { links[0].click(); await sleep(900); }
}
out.afterLinkClick = share();
out.callContainer = !!document.querySelector('[class*="callContainer"]');
out.tiles = [...document.querySelectorAll('[aria-label^="Call tile, stream, "]')].map(t => t.getAttribute("aria-label"));
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=90)
    print(json.dumps(res.get("value", res), indent=2)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
