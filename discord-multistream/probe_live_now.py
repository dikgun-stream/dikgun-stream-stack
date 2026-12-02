import json
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402

JS = r"""
const V = window.Vencord;
const out = {};
out.squad = typeof window.__squadWall;
const C = V?.Webpack?.Common;
out.enabled = (() => { try { return V.Plugins.isPluginEnabled("SquadWall"); } catch (e) { return String(e); } })();
try {
  const ch = C.SelectedChannelStore.getVoiceChannelId();
  const me = C.UserStore.getCurrentUser();
  const channel = ch ? C.ChannelStore.getChannel(ch) : null;
  out.channelId = ch;
  out.channel = channel ? { name: channel.name, guildId: channel.guild_id, type: channel.type } : null;
  out.me = me ? { id: me.id, username: me.username } : null;
  if (ch) {
    const vs = C.VoiceStateStore.getVoiceStatesForChannel(ch) || {};
    out.participants = Object.values(vs).map(s => ({
      userId: s.userId,
      username: C.UserStore.getUser(s.userId)?.username,
      selfStream: s.selfStream,
      selfVideo: s.selfVideo
    }));
    const active = C.ApplicationStreamingStore.getAllActiveStreamsForChannel(ch) || [];
    out.activeStreams = active.map(s => ({ ownerId: s.ownerId, state: s.state, guildId: s.guildId, channelId: s.channelId, streamKey: s.streamKey }));
    out.volumes = {};
    for (const s of active) {
      try { out.volumes[s.ownerId] = C.MediaEngineStore.getLocalVolume(s.ownerId, "stream"); } catch (e) { }
    }
  }
  out.pluginStatus = window.__squadWall ? "present" : "missing";
} catch (e) { out.err = String(e); out.stack = String(e?.stack || "").slice(0, 600); }
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=90)
    print(json.dumps(res.get("value", res), indent=2)[:7000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
