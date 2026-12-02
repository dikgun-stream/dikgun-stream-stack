import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "discord-multistream"))
import cdp  # noqa: E402

JS = r"""
const out = {};
out.title = document.title;
out.vencord = typeof window.Vencord;
out.squad = typeof window.__squadWall;
out.v = (() => { try { return window.Vencord?.version ?? null; } catch { return null; } })();
out.plugins = (() => {
  try {
    const s = window.Vencord?.Settings?.plugins;
    return s ? Object.keys(s).filter(k => /Squad|Console/i.test(k)).map(k => ({ k, enabled: s[k]?.enabled })) : null;
  } catch (e) { return String(e); }
})();
out.shortcuts = typeof window.shortcutList;
out.bodyHint = (document.body?.innerText || "").replace(/\s+/g, " ").slice(0, 200);
return out;
"""


def main() -> int:
    try:
        v = cdp.browser("Browser.getVersion")
        print("browser:", v)
    except Exception as exc:
        print("browser version failed:", exc)
    for t in cdp.targets():
        print(f"[{t.get('type')}] {t.get('title')!r} {t.get('url')}")
    try:
        main = cdp.main_target()
    except Exception as exc:
        print("no main target:", exc)
        return 1
    res = cdp.call(JS, page=main, timeout=60)
    print(json.dumps(res.get("value", res), indent=2)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
