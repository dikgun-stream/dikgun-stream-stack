import json
import sys

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402

JS = r"""
const V = window.Vencord;
const C = V.Webpack.Common;
const out = {};
const ch = C.SelectedChannelStore.getVoiceChannelId();
const me = C.UserStore.getCurrentUser();
out.channelId = ch;
out.me = me ? { id: me.id, username: me.username } : null;
out.startStreamSetting = (() => { try { return V.Settings.plugins.SquadWall.startStream; } catch (e) { return String(e); } })();
if (ch) {
  const vs = C.VoiceStateStore.getVoiceStatesForChannel(ch) || {};
  const active = C.ApplicationStreamingStore.getAllActiveStreamsForChannel(ch) || [];
  out.participants = Object.values(vs).map(s => ({
    userId: s.userId,
    username: C.UserStore.getUser(s.userId)?.username,
    selfStream: s.selfStream
  }));
  out.volumes = {};
  for (const s of Object.values(vs)) {
    try { out.volumes[s.userId] = C.MediaEngineStore.getLocalVolume(s.userId, "stream"); } catch (e) { }
  }
  out.selfStreaming = !!(me && (vs[me.id]?.selfStream));
  out.streamStoreCount = active.length;
}
out.pluginStatus = window.__squadWall ? await window.__squadWall.status() : null;
return out;
"""

print(json.dumps(cdp.call(JS, timeout=90).get("value"), indent=2)[:6000])
