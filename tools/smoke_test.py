#!/usr/bin/env python3
"""Cumulative smoke test for the whole DikGun stream stack.

Runs every check that is safe to run unattended - no real streams are started
on Twitch/YouTube/TikTok (the GO LIVE flow is exercised as a dry-run). One
command, one report:

    python tools\\smoke_test.py

Exit code 0 = no failures (skips allowed), 1 = something failed.
"""

from __future__ import annotations

import ast
import asyncio
import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RESULTS: list[tuple[str, str, str]] = []   # (name, status, detail)


def rec(name: str, ok: bool, detail: str = "", skip: bool = False) -> None:
    status = "SKIP" if skip else ("PASS" if ok else "FAIL")
    RESULTS.append((name, status, detail[:160]))
    print(f"  [{status}] {name}" + (f"  -- {detail[:160]}" if detail else ""))


def http(url: str, timeout: float = 6.0, size: int = 200) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read(size).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as exc:  # noqa: BLE001
        return -1, str(exc)[:80]


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.7):
            return True
    except OSError:
        return False


def py_parses(path: Path) -> str:
    try:
        ast.parse(path.read_text(encoding="utf-8-sig"))
        return ""
    except Exception as exc:  # noqa: BLE001
        return str(exc)[:90]


# --------------------------------------------------------------- 1. filesystem
def check_filesystem() -> None:
    for d in ("overlay-server", "obs-build", "streamer-mode", "tiktok",
              "command-center", "tools", "promo", "streamdeck", "obs",
              "obs-build-lab", "keystroke-overlay", "discord-multistream", "_archive"):
        rec(f"dir {d}", (REPO / d).is_dir())
    for f in ("overlay-server/server.py", "overlay-server/scanlib.py",
              "command-center/cc.py", "command-center/tl_keeper.py",
              "command-center/golive.py", "tools/clip_vertical.py",
              "tiktok/lsclient.py", "tiktok/public_shim.py",
              "tiktok/livestudio_clone_vertical.py", "tiktok/livestudio_repoint.py",
              "keystroke-overlay/keystroke_overlay.py",
              "discord-multistream/squad_helper.py", "streamer-mode/Streamer-Mode.ps1"):
        p = REPO / f
        err = py_parses(p) if p.exists() and p.suffix == ".py" else ""
        rec(f"parses {f}", p.is_file() and not err, err)


# -------------------------------------------------------------- 2. listeners
def check_ports() -> None:
    for port, name, skip_when_closed in ((7475, "overlay server", False),
                                         (7480, "shim", False),
                                         (1935, "relay rtmp", False),
                                         (9997, "relay api", False),
                                         (7477, "command center", False),
                                         (4455, "OBS ws", False),
                                         (9222, "TikTok CDP", True)):
        up = port_open(port)
        if not up and skip_when_closed:
            rec(f"port {port} {name}", False, "TikTok LIVE Studio is closed", skip=True)
        else:
            rec(f"port {port} {name}", up)


# ------------------------------------------------- 3. overlay server + channels
def _ws_input_event_or_skip() -> None:
    """Input pipeline delivery test.

    OS-level key injection (keybd_event) is blocked by UIPI when an ELEVATED
    window has focus (TikTok LIVE Studio and OBS both run elevated), so the
    injection leg is honestly skipped in that case instead of reported as a
    stack failure - the hub/channel itself is checked separately."""
    fg = _foreground_process()
    if fg.lower().startswith(("tiktok live studio", "obs64")):
        rec("overlay input ws + keypress", False,
            f"skipped: elevated foreground window ({fg}) blocks unelevated key injection",
            skip=True)
        return
    rec("overlay input ws + keypress", asyncio.run(_ws_input_event()), f"foreground={fg}")


def check_overlay_server() -> None:
    code, _ = http("http://127.0.0.1:7475/overlay/chat", 6)
    rec("overlay chat page", 200 <= code < 500, f"http {code}")
    code, _ = http("http://127.0.0.1:7475/api/deck?k=dikgun-deck-2f8c&action=hint", 8)
    rec("deck action hint", code == 200, f"http {code}")
    code, _ = http("http://127.0.0.1:7475/api/deck?k=wrong&action=golive", 8)
    rec("deck rejects bad key", code == 403, f"http {code}")
    # server-side view of the input pipeline: how many input overlays are attached
    code, body = http("http://127.0.0.1:7475/api/status", 8, size=100000)
    try:
        st = json.loads(body)
        n = int((st.get("overlays") or {}).get("input") or 0)
        rec("input overlays attached", n > 0, f"{n} page(s) subscribed")
    except Exception as exc:  # noqa: BLE001
        rec("input overlays attached", False, str(exc)[:100])


def _foreground_process() -> str:
    """Name of the process owning the foreground window (UIPI gate check)."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "?"
    try:
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
    finally:
        kernel32.CloseHandle(h)
    return "?"


def _inject_key(vk: int) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.25)
    user32.keybd_event(vk, 0, 2, 0)


async def _ws_input_event() -> bool:
    """Subscribe to the input channel and check a real keypress arrives."""
    import websockets
    try:
        async with websockets.connect("ws://127.0.0.1:7475/ws?role=overlay&ch=input",
                                      open_timeout=8) as ws:
            _inject_key(0x57)   # W
            deadline = time.time() + 3.0
            while time.time() < deadline:
                try:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.8))
                except asyncio.TimeoutError:
                    continue
                if msg.get("kind") == "input":
                    return True
        return False
    except Exception:
        return False


# ------------------------------------------------------------ 4. shim + tunnel
def check_shim_tunnel() -> None:
    try:
        st = json.loads((REPO / "tiktok" / "tiktok-overlays.json").read_text(encoding="utf-8-sig"))
    except Exception:
        st = {}
    token = st.get("token", "")
    code, _ = http(f"http://127.0.0.1:7480/o/{token}/input?game=tarkov", 8)
    rec("shim serves input page", 200 <= code < 500, f"http {code}")
    url = st.get("url", "")
    if url:
        code, _ = http(url, 10)
        rec("tunnel reachable", 200 <= code < 500, f"{url[:40]} http {code}")
    else:
        rec("tunnel reachable", False, "no url in state", skip=True)


# ----------------------------------------------------------------- 5. relay
def check_relay() -> None:
    code, body = http("http://127.0.0.1:9997/v3/paths/list", 6, size=200000)
    try:
        data = json.loads(body or "{}")
    except json.JSONDecodeError as exc:
        data = {"__error__": str(exc)[:80]}
    rec("relay api paths/list", code == 200 and isinstance(data, dict)
        and "__error__" not in data, f"http {code}")


# ------------------------------------------------------------------- 6. OBS
def check_obs() -> None:
    sys.path.insert(0, str(REPO / "overlay-server"))
    try:
        import obs_client
        import server as obs_server
    except Exception as exc:  # noqa: BLE001
        rec("obs import", False, str(exc)[:100])
        return

    async def run():
        c = obs_client.OBSClient("ws://127.0.0.1:4455", password=obs_server.obs_password())
        t = asyncio.create_task(c.run())
        for _ in range(30):
            await asyncio.sleep(0.2)
            if c.connected:
                break
        if not c.connected:
            rec("obs connect", False, str(c.last_error)[:100])
            t.cancel()
            return
        try:
            v = await c.request("GetVersion")
            rec("obs version", bool(v.get("obsVersion")), str(v.get("obsVersion")))
            scenes = await c.request("GetSceneList")
            rec("obs scene list", len(scenes.get("scenes", [])) > 0,
                f"{len(scenes.get('scenes', []))} scenes")
            cur = await c.request("GetCurrentProgramScene")
            rec("obs current scene", bool(cur.get("currentProgramSceneName")),
                str(cur.get("currentProgramSceneName")))
            rb = await c.request("GetReplayBufferStatus")
            rec("obs replay buffer status", isinstance(rb.get("outputActive"), bool),
                f"active={rb.get('outputActive')}")
            vc = await c.request("GetVirtualCamStatus")
            rec("obs vcam status", isinstance(vc.get("outputActive"), bool),
                f"active={vc.get('outputActive')}")
            outs = await c.request("GetOutputList")
            rec("obs output list", "outputs" in outs, f"{len(outs.get('outputs', []))} outputs")
            fl = await c.request("GetSourceFilterList", {"sourceName": "SRC_Capture_Tarkov"})
            rec("obs RT Gamma filter", any(f.get("filterName") == "RT Gamma"
                                           for f in fl.get("filters", [])),
                str([f.get("filterName") for f in fl.get("filters", [])]))
            inputs = await c.request("GetInputList")
            games = [i.get("inputName") for i in inputs.get("inputs", [])
                     if i.get("inputKind") == "game_capture"]
            rec("obs game captures", bool(games), ", ".join(games))
            sw = await c.request("SetCurrentProgramScene", {"sceneName": "GAME_Tarkov"})
            rec("obs scene switch", not sw.get("requestStatus", {}).get("result") is False,
                "GAME_Tarkov")
            # restore whatever scene was live before the test
            orig = cur.get("currentProgramSceneName")
            if orig:
                await c.request("SetCurrentProgramScene", {"sceneName": orig})
        except Exception as exc:  # noqa: BLE001
            rec("obs queries", False, str(exc)[:120])
        t.cancel()

    asyncio.run(run())


# ---------------------------------------------------------------- 7. TikTok
def check_tiktok() -> None:
    code, _ = http("http://127.0.0.1:9222/json/version", 4)
    if code != 200:
        rec("tiktok CDP", False, "not running - needs the deck/relaunch (UAC)", skip=True)
        return
    sys.path.insert(0, str(REPO / "tiktok"))
    try:
        import lsclient as ls
        t = ls.main_target()
        rec("tiktok studio target", bool(t), str(t.get("id", ""))[:12])
    except Exception as exc:  # noqa: BLE001
        rec("tiktok studio target", False, str(exc)[:100])


# -------------------------------------------------------- 8. command center
def check_command_center() -> None:
    code, body = http("http://127.0.0.1:7477/api/status", 25, size=200000)
    if code != 200:
        rec("cc status", False, f"http {code}")
        return
    st = json.loads(body)
    rec("cc obs/tl/overlay/shim/relay aggregated",
        all(k in st for k in ("obs", "tl", "overlay", "shim", "relay")),
        f"obs={st['obs'].get('connected')} overlay={st['overlay'].get('up')} "
        f"shim={st['shim'].get('up')} relay={st['relay'].get('up')}")

    def post(path: str, payload: dict, timeout: int = 60) -> dict:
        req = urllib.request.Request(f"http://127.0.0.1:7477{path}",
                                     data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())

    def get(path: str, timeout: int = 25) -> dict:
        with urllib.request.urlopen(f"http://127.0.0.1:7477{path}", timeout=timeout) as r:
            return json.loads(r.read().decode())

    try:
        r = get("/api/obs/filters?source=SRC_Capture_Tarkov")
        rec("cc obs filters read", r.get("ok") is True, str(r.get("settings"))[:80])
    except Exception as exc:  # noqa: BLE001
        rec("cc obs filters read", False, str(exc)[:100])
    try:
        r = post("/api/deck/press", {"action": "hint"}, 20)
        rec("cc deck press", r.get("ok") is True, str(r)[:80])
    except Exception as exc:  # noqa: BLE001
        rec("cc deck press", False, str(exc)[:100])
    try:
        post("/api/golive", {"twitch": {"h": True, "v": False},
                             "youtube": {"h": True, "v": True},
                             "tiktok": False, "dry_run": True}, 60)
        time.sleep(8)
        gs = get("/api/golive/status")
        steps = gs.get("steps", [])
        bad = [s for s in steps if s.get("state") == "error"]
        rec("cc golive dry-run", not bad,
            " | ".join(f"{s['name']}:{s['state']}" for s in steps))
    except Exception as exc:  # noqa: BLE001
        rec("cc golive dry-run", False, str(exc)[:120])


# ------------------------------------------------------- 9. moved projects
def check_moved() -> None:
    hp_file = Path(os.environ.get("LOCALAPPDATA", "")) / "SquadStream" / "helper.pid"
    alive = False
    try:
        alive = subprocess.run(["powershell", "-NoProfile", "-Command",
                                f"(Get-Process -Id {int(hp_file.read_text().strip())} "
                                "-ErrorAction SilentlyContinue) -ne $null"],
                               capture_output=True, text=True, timeout=20).stdout.strip() == "True"
    except Exception:
        pass
    rec("squad helper alive", alive)
    entry = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "(Get-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run' "
                            "-Name Discord -ErrorAction SilentlyContinue).Discord"],
                           capture_output=True, text=True, timeout=20).stdout.strip()
    rec("discord autostart repointed",
        "dikgun-stream\\discord-multistream" in entry, entry[:100])


def main() -> int:
    print(f"  DikGun stack smoke test - {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    check_filesystem()
    print()
    check_ports()
    print()
    check_overlay_server()
    _ws_input_event_or_skip()
    print()
    check_shim_tunnel()
    print()
    check_relay()
    print()
    check_obs()
    print()
    check_tiktok()
    print()
    check_command_center()
    print()
    check_moved()
    print()

    fails = [r for r in RESULTS if r[1] == "FAIL"]
    skips = [r for r in RESULTS if r[1] == "SKIP"]
    print(f"  ---- {len(RESULTS)} checks: {len(RESULTS) - len(fails) - len(skips)} pass, "
          f"{len(skips)} skip, {len(fails)} fail")
    for name, _, detail in fails:
        print(f"  FAIL {name}: {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
