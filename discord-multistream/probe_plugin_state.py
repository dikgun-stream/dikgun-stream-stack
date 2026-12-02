import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "discord-multistream"))
import cdp  # noqa: E402

JS = r"""
const V = window.Vencord;
const out = {};
out.webpackKeys = Object.keys(V.Webpack || {});
const C = V.Webpack?.Common ?? null;
out.commonKeys = C ? Object.keys(C).filter(k => /Store|Dispatcher|Stream|User|Voice|Channel/i.test(k)).slice(0, 40) : null;
try {
  const ch = C.SelectedChannelStore.getVoiceChannelId();
  out.channelId = ch;
  const channel = ch ? C.ChannelStore.getChannel(ch) : null;
  out.channel = channel ? { name: channel.name, guildId: channel.guild_id, type: channel.type } : null;
  out.me = C.UserStore.getCurrentUser() ? {
    id: C.UserStore.getCurrentUser().id,
    username: C.UserStore.getCurrentUser().username
  } : null;
  if (ch) {
    const vs = C.VoiceStateStore.getVoiceStatesForChannel(ch) || {};
    out.participants = Object.values(vs).map(s => ({
      userId: s.userId, selfStream: s.selfStream, selfVideo: s.selfVideo
    }));
    const active = C.ApplicationStreamingStore.getAllActiveStreamsForChannel(ch) || [];
    out.activeStreams = active.map(s => ({ ownerId: s.ownerId, streamKey: s.streamKey, state: s.state, guildId: s.guildId, channelId: s.channelId }));
    out.mediaVol = {};
    for (const s of active) {
      try { out.mediaVol[s.ownerId] = C.MediaEngineStore.getLocalVolume(s.ownerId, "stream"); } catch (e) { out.mediaVol[s.ownerId] = "err " + e; }
    }
  }
  out.pluginStatus = window.__squadWall ? "present" : "missing";
} catch (e) { out.err = String(e); out.stack = e?.stack?.slice?.(0, 500); }
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=90)
    print(json.dumps(res.get("value", res), indent=2)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
