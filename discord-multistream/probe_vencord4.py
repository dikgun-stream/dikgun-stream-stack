import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "discord-multistream"))
import cdp  # noqa: E402

JS = r"""
const V = window.Vencord;
const out = {};
const p = V.Plugins.plugins?.SquadWall;
out.exists = !!p;
out.keys = p ? Object.keys(p) : null;
out.started = p?.started;
out.hasStart = typeof p?.start;
try { out.startSrc = String(p?.start).slice(0, 300); } catch (e) { }
try {
  p.start();
  out.manualStart = "ok";
} catch (e) {
  out.manualStart = "error: " + e;
}
out.squad = typeof window.__squadWall;
return out;
"""


def main() -> int:
    main = cdp.main_target()
    res = cdp.call(JS, page=main, timeout=60)
    print(json.dumps(res.get("value", res), indent=2)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
