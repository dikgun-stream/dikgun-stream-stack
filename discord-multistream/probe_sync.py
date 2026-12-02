import json
import sys
import time
from pathlib import Path

sys.path.insert(0, r"C:\Users\JR\Documents\deepseek-harness\default-workspace\discord-multistream")
import cdp  # noqa: E402
import win32 as w32  # noqa: E402

SYNC_JS = r"""
const V = window.Vencord;
const C = V.Webpack.Common;
const out = {};
try { V.Settings.plugins.SquadWall.startStream = false; out.setting = V.Settings.plugins.SquadWall.startStream; } catch (e) { out.settingErr = String(e); }
const ch = C.SelectedChannelStore.getVoiceChannelId();
out.channelId = ch;
const r = await window.__squadWall.sync();
out.sync = r;
await new Promise(r2 => setTimeout(r2, 2500));
out.status = await window.__squadWall.status();
const vs = ch ? (C.VoiceStateStore.getVoiceStatesForChannel(ch) || {}) : {};
out.volumes = {};
for (const s of Object.values(vs)) {
  try { out.volumes[s.userId] = C.MediaEngineStore.getLocalVolume(s.userId, "stream"); } catch (e) { out.volumes[s.userId] = "err"; }
}
out.users = {};
for (const s of Object.values(vs)) out.users[s.userId] = C.UserStore.getUser(s.userId)?.username;
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(SYNC_JS, page=main, timeout=120)
    val = res.get("value", res)
    print(json.dumps(val, indent=2)[:7000])
    print("\npopout windows:")
    for w in w32.stream_popouts():
        print(f"  {w['streamer']!r} hwnd={w['hwnd']} visible={w['visible_rect']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
