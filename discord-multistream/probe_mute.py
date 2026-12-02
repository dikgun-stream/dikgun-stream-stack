import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "discord-multistream"))
import cdp  # noqa: E402

JS = r"""
const V = window.Vencord;
const C = V.Webpack.Common;
const out = {};
const me = C.UserStore.getCurrentUser();
out.me = me ? me.username : null;
const uid = me ? me.id : "1";
const read = () => {
  try { return C.MediaEngineStore.getLocalVolume(uid, "stream"); } catch (e) { return "err " + e; }
};
out.before = read();
try {
  C.FluxDispatcher.dispatch({ type: "AUDIO_SET_LOCAL_VOLUME", context: "stream", userId: uid, volume: 0 });
  await new Promise(r => setTimeout(r, 400));
  out.afterMute = read();
  C.FluxDispatcher.dispatch({ type: "AUDIO_SET_LOCAL_VOLUME", context: "stream", userId: uid, volume: 18 });
  await new Promise(r => setTimeout(r, 400));
  out.afterRestore = read();
} catch (e) { out.err = String(e); }
// persist plugin enabled state through Vencord settings
try {
  V.Settings.plugins.SquadWall.enabled = true;
  out.pluginEnabled = V.Plugins.isPluginEnabled("SquadWall");
} catch (e) { out.enableErr = String(e); }
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    print(json.dumps(res.get("value", res), indent=2)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
