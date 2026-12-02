import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "discord-multistream"))
import cdp  # noqa: E402

ENABLE_JS = r"""
const V = window.Vencord;
const out = {};
try {
  V.Settings.plugins.SquadWall.enabled = true;
  const plugin = V.Plugins.plugins?.SquadWall;
  out.hasPluginObj = !!plugin;
  if (plugin && !V.Plugins.isPluginEnabled("SquadWall")) {
    V.Plugins.startPlugin(plugin);
  }
  out.enabled = V.Plugins.isPluginEnabled("SquadWall");
} catch (e) { out.err = String(e); }
out.squad = typeof window.__squadWall;
return out;
"""


def main() -> int:
    main = cdp.main_target()
    r = cdp.call(ENABLE_JS, page=main, timeout=60)
    print("enable:", json.dumps(r.get("value", r), indent=2)[:2000])
    st = cdp.call("return window.__squadWall ? window.__squadWall.status() : { missing: true }", page=main, timeout=60)
    print("status:", json.dumps(st.get("value", st), indent=2)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
