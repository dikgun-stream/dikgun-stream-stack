import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "discord-multistream"))
import cdp  # noqa: E402

JS = r"""
const out = {};
const V = window.Vencord;
out.vkeys = V ? Object.keys(V) : null;
out.pluginApi = V?.Plugins ? Object.keys(V.Plugins) : null;
out.settingsPlugins = V?.Settings?.plugins ? Object.keys(V.Settings.plugins).filter(k => /Squad|Console/i.test(k)) : null;
try {
  V.Settings.plugins.SquadWall.enabled = true;
  if (V.Plugins?.startPlugin) V.Plugins.startPlugin("SquadWall");
  else if (V.Plugins?.startAllPlugins) V.Plugins.startAllPlugins();
} catch (e) { out.enableErr = String(e); }
out.squadAfter = typeof window.__squadWall;
out.squadStatus = null;
try { out.squadStatus = window.__squadWall ? "present" : null; } catch (e) { }
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    print(json.dumps(res.get("value", res), indent=2)[:5000])
    # ask the plugin for status
    st = cdp.call("return window.__squadWall ? window.__squadWall.status() : { missing: true }", page=main, timeout=60)
    print("status:", json.dumps(st.get("value", st), indent=2)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
