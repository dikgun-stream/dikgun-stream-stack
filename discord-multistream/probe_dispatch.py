import json
import sys
import time
from pathlib import Path

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402
import win32 as w32  # noqa: E402

STATE_JS = r"""
const V=window.Vencord,C=V.Webpack.Common;
const ch=C.SelectedChannelStore.getVoiceChannelId();
const chan=ch?C.ChannelStore.getChannel(ch):null;
const vs=ch?(C.VoiceStateStore.getVoiceStatesForChannel(ch)||{}):{};
const peers=Object.values(vs).filter(s=>s.userId!==C.UserStore.getCurrentUser()?.id && s.selfStream)
  .map(s=>({userId:s.userId, username:C.UserStore.getUser(s.userId)?.username}));
return {channelId:ch, guildId:chan?.guild_id, peers,
        conn:!!document.querySelector('button[aria-label="Share Your Screen"]'),
        tiles:[...document.querySelectorAll('[aria-label^="Call tile, stream, "]')].map(t=>t.getAttribute('aria-label'))};
"""

DISPATCH_JS = r"""
const V=window.Vencord,C=V.Webpack.Common;
const ch=C.SelectedChannelStore.getVoiceChannelId();
const guildId=C.ChannelStore.getChannel(ch)?.guild_id;
const me=C.UserStore.getCurrentUser();
const vs=C.VoiceStateStore.getVoiceStatesForChannel(ch)||{};
const out={};
try { document.querySelector('button[aria-label="Share Your Screen"]')||(()=>{const link=[...document.querySelectorAll('a[href^="/channels/"]')].find(a=>(a.getAttribute('href')||'').endsWith(ch)); link&&link.click();})(); } catch(e){}
await new Promise(r=>setTimeout(r,800));
const opened=[];
for (const s of Object.values(vs)) {
  if (s.userId===me?.id || !s.selfStream) continue;
  const participantId=`guild:${guildId}:${ch}:${s.userId}`;
  C.FluxDispatcher.dispatch({type:"CALL_TILE_POPOUT_WINDOW_OPEN", channelId:ch, participantId});
  opened.push({userId:s.userId, participantId});
  await new Promise(r=>setTimeout(r,600));
}
out.opened=opened;
return out;
"""


def main() -> int:
    main = cdp.main_target()
    st = cdp.call(STATE_JS, page=main, timeout=60).get("value") or {}
    print("before:", json.dumps(st, indent=1)[:1500])
    print("windows before:", [(w["streamer"], w["visible_rect"]) for w in w32.stream_popouts()])
    res = cdp.call(DISPATCH_JS, page=main, timeout=90).get("value") or {}
    print("dispatch:", json.dumps(res)[:800])
    time.sleep(3)
    print("windows after:", [(w["streamer"], w["visible_rect"]) for w in w32.stream_popouts()])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
