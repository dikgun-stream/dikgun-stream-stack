import json
import sys

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402

JS = r"""
const V = window.Vencord;
const C = V.Webpack.Common;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const out = {};
const ch = C.SelectedChannelStore.getVoiceChannelId();
const me = C.UserStore.getCurrentUser();
out.channelId = ch;
const share = () => document.querySelector('button[aria-label="Share Your Screen"]');
if (!share()) {
  const link = [...document.querySelectorAll('a[href^="/channels/"]')].find(a => (a.getAttribute("href") || "").endsWith(ch));
  out.linkFound = !!link;
  if (link) { link.click(); await sleep(1000); }
}
out.callView = !!share();
if (!share()) return out;
share().click();
await sleep(1800);
let d = document.querySelector('[role="dialog"]');
out.modal1 = !!d;
if (!d) return out;
out.dialogText = (d.innerText || "").replace(/\s+/g, " ").slice(0, 700);
const cards = [...d.querySelectorAll('[role="button"]')].filter(e => {
  const r = e.getBoundingClientRect();
  return r.width > 60 && r.height > 40 && /tarkov/i.test(e.innerText || "");
});
out.cardCount = cards.length;
out.cards = cards.map(c => (c.innerText || "").replace(/\s+/g, " ").slice(0, 80));
if (cards.length) {
  cards.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return ra.width * ra.height - rb.width * rb.height;
  });
  cards[0].click();
  await sleep(2000);
  d = document.querySelector('[role="dialog"]');
  out.modal2 = !!d;
  if (d) {
    out.dialog2Text = (d.innerText || "").replace(/\s+/g, " ").slice(0, 600);
    out.buttons = [...d.querySelectorAll('button')].map(b => ({
      text: (b.innerText || "").trim().slice(0, 40), aria: b.getAttribute("aria-label"), disabled: !!b.disabled
    }));
    const go = [...d.querySelectorAll('button')].find(b => /go live/i.test(b.innerText || "") && !b.disabled);
    out.goFound = !!go;
    if (go) {
      go.click();
      await sleep(3500);
    }
  }
}
const vs = C.VoiceStateStore.getVoiceStatesForChannel(ch) || {};
out.selfStreaming = !!(me && vs[me.id]?.selfStream);
out.dialogAfter = !!document.querySelector('[role="dialog"]');
out.shareStill = !!share();
return out;
"""

print(json.dumps(cdp.call(JS, timeout=120).get("value"), indent=2)[:6000])
