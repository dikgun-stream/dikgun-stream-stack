#!/usr/bin/env python3
"""Squad Stream background helper.

Runs hidden next to Discord (started at login). Three jobs:
  1. watches %LOCALAPPDATA%\\SquadStream\\trigger, which the SQUAD deck key
     writes (deck/Squad-Stream.exe),
  2. asks the Vencord SquadWall plugin to run/stop/sync via CDP, and
  3. tiles the resulting "X's Stream" popout windows in a 16:9 grid on the wall
     monitor while the wall is active.

It never prints (pythonw has no stdout); everything goes to helper.log.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import cdp  # noqa: E402
import win32 as w32  # noqa: E402
from multistream import pick_monitor, load_config  # noqa: E402

APP_DIR = Path(os.environ["LOCALAPPDATA"]) / "SquadStream"
TRIGGER = APP_DIR / "trigger"
LOG = APP_DIR / "helper.log"

EVENT_NAME = r"Local\SquadStreamTrigger"

import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32.WaitForSingleObject.restype = wintypes.DWORD
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.SetEvent.argtypes = [wintypes.HANDLE]

WAIT_OBJECT_0 = 0x0

# Global hotkey: Ctrl+Shift+Alt+V (pressed by the SQUAD deck key).
_user32 = ctypes.WinDLL("user32", use_last_error=True)
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY = 0x0312
PM_REMOVE = 0x1
HOTKEY_ID = 7
HOTKEY_VK = 0x56  # V
HOTKEY_LABEL = "Ctrl+Shift+Alt+V"

_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]


class _MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt_x", wintypes.LONG), ("pt_y", wintypes.LONG)]


def register_hotkey() -> bool:
    if _user32.RegisterHotKey(None, HOTKEY_ID, MOD_ALT | MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, HOTKEY_VK):
        return True
    log(f"hotkey register failed: {ctypes.get_last_error()}")
    return False


def hotkey_pressed() -> bool:
    msg = _MSG()
    hit = False
    while _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
        if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
            hit = True
    return hit


def make_event():
    h = _k32.CreateEventW(None, False, False, EVENT_NAME)
    if not h:
        log(f"event create failed: {ctypes.get_last_error()}")
    return h


def log(msg: str) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}\n")
    except OSError:
        pass


def _plugin(expr: str) -> dict:
    log("plugin call: " + expr[:80])
    try:
        main = cdp.main_target()
        res = cdp.call(f"return ({expr})", page=main, timeout=45)
    except Exception as exc:
        log(f"plugin call error: {exc}")
        return {"ok": False, "error": str(exc)}
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "cdp error")}
    val = res.get("value")
    return val if isinstance(val, dict) else {"ok": True, "value": val}


def _plugin_body(body: str) -> dict:
    log("plugin body call")
    try:
        main = cdp.main_target()
        res = cdp.call("return await (async()=>{" + body + "})()", page=main, timeout=60)
    except Exception as exc:
        log(f"plugin body error: {exc}")
        return {"ok": False, "error": str(exc)}
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "cdp error")}
    val = res.get("value")
    return val if isinstance(val, dict) else {"ok": True, "value": val}


def plugin_toggle() -> dict:
    return _plugin("window.__squadWall ? window.__squadWall.toggle() : {ok:false,error:'SquadWall plugin not loaded'}")


def plugin_sync() -> dict:
    return _plugin("window.__squadWall ? window.__squadWall.sync() : {ok:false,error:'SquadWall plugin not loaded'}")


def plugin_stop() -> dict:
    return _plugin("window.__squadWall ? window.__squadWall.stop() : {ok:false,error:'SquadWall plugin not loaded'}")


def plugin_status() -> dict:
    return _plugin("window.__squadWall ? window.__squadWall.status() : {ok:false,error:'SquadWall plugin not loaded'}")


DISPATCH_POPOUTS_JS = r"""
const V=window.Vencord,C=V.Webpack.Common;
const ch=C.SelectedChannelStore.getVoiceChannelId();
if(!ch) return {ok:false,error:'no voice channel'};
try { if(!document.querySelector('button[aria-label="Share Your Screen"]')) { const link=[...document.querySelectorAll('a[href^="/channels/"]')].find(a=>(a.getAttribute('href')||'').endsWith(ch)); if(link) link.click(); } } catch(e){}
const guildId=C.ChannelStore.getChannel(ch)?.guild_id;
const me=C.UserStore.getCurrentUser();
const vs=C.VoiceStateStore.getVoiceStatesForChannel(ch)||{};
const names=[];
for (const s of Object.values(vs)) {
    if (s.userId===me?.id || !s.selfStream) continue;
    try {
        C.FluxDispatcher.dispatch({type:"CALL_TILE_POPOUT_WINDOW_OPEN", channelId:ch,
            participantId:`guild:${guildId}:${ch}:${s.userId}`});
        names.push(C.UserStore.getUser(s.userId)?.username ?? s.userId);
    } catch (e) { }
}
return {ok:true, count:names.length, streamers:names};
"""


def dispatch_popouts() -> dict:
    return _plugin_body(DISPATCH_POPOUTS_JS)


def close_all_popouts() -> int:
    n = 0
    for t in [p for p in cdp.pages() if "popout" in (p.get("url") or "")]:
        cdp.close_target(t["id"])
        n += 1
    return n


def tile_windows() -> int:
    pops = w32.stream_popouts()
    if not pops:
        return 0
    pops.sort(key=lambda w: w["streamer"].lower())
    try:
        cfg = load_config()
    except Exception:
        cfg = {}
    mon = pick_monitor({"monitor": cfg.get("monitor", "auto")})
    L, T, W, H = mon["work"]
    n = len(pops)
    # Split the monitor into equal cells so the wall fills it edge to edge.
    cols = 2 if n > 1 else 1
    rows = (n + cols - 1) // cols
    cw = W // cols
    ch = H // rows
    pad = 2
    placed = 0
    for i, w in enumerate(pops):
        x = L + (i % cols) * cw + pad
        y = T + (i // cols) * ch + pad
        ok, _ = w32.place_window(w["hwnd"], x, y, cw - pad * 2, ch - pad * 2, w["streamer"])
        if ok:
            placed += 1
    return placed


def handle_trigger(cmd: str) -> bool:
    """Run one command; returns whether the wall is now active."""
    if cmd == "wall":
        r = plugin_sync()
    elif cmd == "stop":
        r = plugin_stop()
    else:
        r = plugin_toggle()
    log(f"trigger {cmd}: {json.dumps(r)[:400]}")
    st = plugin_status()
    active = bool(st.get("active"))
    log(f"status: active={active} selfStreaming={st.get('selfStreaming')} streamers={st.get('streamers')} opened={st.get('opened')}")
    if active:
        try:
            dp = dispatch_popouts()
            log(f"popout dispatch: {json.dumps(dp)[:300]}")
        except Exception as exc:
            log(f"popout dispatch error: {exc}")
        time.sleep(1.2)
        n = tile_windows()
        log(f"tiled {n} window(s)")
    else:
        n = close_all_popouts()
        if n:
            log(f"closed {n} popout window(s)")
    return active


def main() -> int:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    ev = make_event()
    hk = register_hotkey()
    log("helper start (event " + ("ready" if ev else "UNAVAILABLE") + ", hotkey " + HOTKEY_LABEL + (" ok" if hk else " FAILED") + ")")
    active = False
    last_sync = 0.0
    interval = 6.0
    try:
        while True:
            cmd = None
            if hotkey_pressed():
                cmd = "toggle"
            elif ev and _k32.WaitForSingleObject(ev, 150) == WAIT_OBJECT_0:
                cmd = "toggle"
            elif TRIGGER.exists():
                try:
                    cmd = TRIGGER.read_text(encoding="utf-8").strip().lower() or "toggle"
                except OSError:
                    cmd = "toggle"
                try:
                    TRIGGER.unlink()
                except OSError:
                    pass
            if cmd:
                try:
                    active = handle_trigger(cmd)
                except Exception:
                    log("trigger error:\n" + traceback.format_exc()[:1500])
                last_sync = time.time()
            if active and time.time() - last_sync > interval:
                try:
                    r = plugin_sync()
                    log(f"resync: {json.dumps(r)[:300]}")
                    dp = dispatch_popouts()
                    log(f"resync popouts: {json.dumps(dp)[:200]}")
                    n = tile_windows()
                    if n:
                        log(f"resync tiled {n} window(s)")
                    st = plugin_status()
                    active = bool(st.get("active"))
                except Exception as exc:
                    log(f"resync error: {exc}")
                last_sync = time.time()
            time.sleep(0.15)
    except KeyboardInterrupt:
        log("helper interrupted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
