#!/usr/bin/env python3
"""Make the Discord Go Live stream match the RivaTuner gamma preset on the BenQ.

Discord captures the game window raw. RivaTuner's Night / Gamma 1 / Gamma 2
profiles are a GPU gamma-ramp on the display output - a capture never sees
them (same reason OBS needs its "RT Gamma" colour filter). Discord itself has
no colour controls, so the stream is routed through OBS's Program output:

  1. read the primary display's gamma ramp -> which RivaTuner preset is live?
  2. open OBS (if needed), switch the Program scene to the game's scene and
     set the "RT Gamma" colour_filter_v2 filter on the game captures to the
     filter values that mirror that preset (same table DikGun Studio's
     Display tab uses);
  3. open an OBS windowed Program projector via obs-websocket
     (OpenVideoMixProjector, monitorIndex -1);
  4. the SquadWall plugin's Share Your Screen dialog then picks the
     "Projector (Program)" window instead of the raw game window, so the
     Discord Go Live stream carries the filtered picture.

CLI:
    python gamma_match.py status      print the current monitor preset
    python gamma_match.py prepare     ensure OBS + filter + projector (no dialogs)
    python gamma_match.py sync        just re-apply the filter for the current preset
    python gamma_match.py close       close the projector window
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RAMPS_FILE = REPO / "dikgun-display" / "captured_ramps.json"

OBS_WS = "ws://127.0.0.1:4455"
OBS_EXE = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"
OBS_CFG = Path(os.environ["APPDATA"]) / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"

FILTER_NAME = "RT Gamma"

# The same "screen match" values DikGun Studio's Display tab uses (see
# dikgun-studio/src-tauri/src/screen.rs): the monitor gamma ramp is not a
# formula OBS can reproduce, these are the calibrated look-alikes.
PRESET_FILTERS = {
    "Night":   {"gamma": 0.55, "brightness": 0.0, "contrast": 0.04, "saturation": 0.08},
    "Gamma 1": {"gamma": 0.35, "brightness": 0.0, "contrast": 0.06, "saturation": 0.10},
    "Gamma 2": {"gamma": 0.42, "brightness": 0.0, "contrast": 0.05, "saturation": 0.09},
    "Default": {"gamma": 0.0, "brightness": 0.0, "contrast": 0.0, "saturation": 0.0},
}

# game process -> OBS scene
GAME_SCENES = {
    "escapefromtarkov.exe": "GAME_Tarkov",
    "deadlock.exe": "GAME_Deadlock",
    "r5apex.exe": "GAME_Apex",
}

_log_path = Path(os.environ.get("LOCALAPPDATA", "")) / "SquadStream" / "gamma.log"


def log(msg: str) -> None:
    try:
        _log_path.parent.mkdir(parents=True, exist_ok=True)
        with _log_path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}\n")
    except OSError:
        pass


# ------------------------------------------------------------------ monitor ramp

class _RAMP(ctypes.Structure):
    _fields_ = [("red", wt.WORD * 256), ("green", wt.WORD * 256), ("blue", wt.WORD * 256)]


class _DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32),
                ("DeviceString", wt.WCHAR * 128), ("StateFlags", wt.DWORD),
                ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128)]


def _primary_device() -> str | None:
    u = ctypes.windll.user32
    i = 0
    while True:
        d = _DISPLAY_DEVICE()
        d.cb = ctypes.sizeof(_DISPLAY_DEVICE)
        if not u.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            return None
        if d.StateFlags & 4:          # DISPLAY_DEVICE_PRIMARY_DEVICE
            return d.DeviceName
        i += 1


def read_primary_ramp() -> list[int] | None:
    try:
        gdi32 = ctypes.windll.gdi32
        dev = _primary_device()
        if not dev:
            return None
        hdc = gdi32.CreateDCW("DISPLAY", dev, None, None)
        if not hdc:
            return None
        try:
            r = _RAMP()
            if not gdi32.GetDeviceGammaRamp(hdc, ctypes.byref(r)):
                return None
            return list(r.red) + list(r.green) + list(r.blue)
        finally:
            gdi32.DeleteDC(hdc)
    except Exception:
        return None


def current_preset() -> str:
    """Which RivaTuner preset the primary (BenQ) monitor is showing now."""
    try:
        caps = json.loads(RAMPS_FILE.read_text(encoding="utf-8"))
    except Exception:
        caps = {}
    ramp = read_primary_ramp()
    if ramp is None:
        return "Unknown"
    for name, rgb in caps.items():
        if rgb[0] + rgb[1] + rgb[2] == ramp:
            return name
    if all(ramp[i] == (i % 256) * 257 for i in range(768)):
        return "Default"
    return "Unknown"


# ------------------------------------------------------------------- obs client

class ObsClient:
    """Minimal synchronous obs-websocket 5.x client (hello/identify/request)."""

    def __init__(self, timeout: float = 8.0):
        from websockets.sync.client import connect
        self.ws = connect(OBS_WS, open_timeout=timeout, close_timeout=2, legacy=True)
        self._id = 0
        hello = json.loads(self.ws.recv(timeout=timeout))
        auth = (hello.get("d") or {}).get("authentication")
        ident: dict = {"rpcVersion": 1}
        if auth:
            pw = ""
            try:
                pw = json.loads(OBS_CFG.read_text(encoding="utf-8-sig")).get("server_password", "")
            except Exception:
                pass
            secret = base64.b64encode(hashlib.sha256((pw + auth["salt"]).encode()).digest()).decode()
            ident["authentication"] = base64.b64encode(
                hashlib.sha256((secret + auth["challenge"]).encode()).digest()
            ).decode()
        self.ws.send(json.dumps({"op": 1, "d": ident}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(self.ws.recv(timeout=timeout))
            if msg.get("op") == 2:
                break

    def request(self, rtype: str, data: dict | None = None) -> dict:
        self._id += 1
        rid = str(self._id)
        self.ws.send(json.dumps({"op": 6, "d": {"requestType": rtype, "requestId": rid,
                                                "requestData": data or {}}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=20))
            if msg.get("op") == 7 and msg["d"].get("requestId") == rid:
                st = msg["d"].get("requestStatus") or {}
                if not st.get("result"):
                    raise RuntimeError(f"{rtype}: {st.get('comment')} ({st.get('code')})")
                return msg["d"].get("responseData") or {}

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


def obs_up() -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 4455), timeout=0.7):
            return True
    except OSError:
        return False


def launch_obs(wait: float = 40.0) -> bool:
    """Start OBS on the DikGun collection if it is not already running."""
    if obs_up():
        return True
    try:
        subprocess.Popen([OBS_EXE, "--disable-shutdown-check", "--profile", "Untitled",
                          "--collection", "DikGun"], cwd=os.path.dirname(OBS_EXE),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except Exception as exc:
        log(f"launch obs failed: {exc}")
        return False
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.6)
        if obs_up():
            time.sleep(1.5)      # let it finish loading the collection
            return True
    return False


def _running_game() -> str | None:
    """Return the OBS scene for the running game, if one of the known ones is open."""
    try:
        import win32 as w32
        procs = {w["proc"].lower() for w in w32.all_windows()}
    except Exception:
        procs = set()
    for exe, scene in GAME_SCENES.items():
        if exe in procs:
            return scene
    return None


def apply_filter(oc: ObsClient, values: dict) -> list[str]:
    """Set the RT Gamma filter on every OBS game_capture source; returns names."""
    inputs = (oc.request("GetInputList").get("inputs") or [])
    done = []
    for inp in inputs:
        if inp.get("inputKind") != "game_capture":
            continue
        name = inp.get("inputName")
        if not name:
            continue
        fl = (oc.request("GetSourceFilterList", {"sourceName": name}).get("filters") or [])
        if not any(f.get("filterName") == FILTER_NAME for f in fl):
            oc.request("CreateSourceFilter", {"sourceName": name, "filterName": FILTER_NAME,
                                              "filterKind": "color_filter_v2",
                                              "filterSettings": values})
        oc.request("SetSourceFilterSettings", {"sourceName": name, "filterName": FILTER_NAME,
                                               "filterSettings": values})
        oc.request("SetSourceFilterEnabled", {"sourceName": name, "filterName": FILTER_NAME,
                                              "filterEnabled": True})
        done.append(name)
    return done


# --------------------------------------------------------------- projector window

def _projector_window():
    try:
        import win32 as w32
        for w in w32.all_windows():
            if "projector" in (w["title"] or "").lower():
                return w
    except Exception:
        pass
    return None


def _position_projector() -> dict | None:
    """Put the projector window on the Hisense, behind Discord (invisible), so it
    is never in the way but Windows Graphics Capture still sees it."""
    try:
        import win32 as w32
        from multistream import monitors
        from ctypes import wintypes as wt2
        u = ctypes.windll.user32
        proj = _projector_window()
        if not proj:
            return None
        mons = monitors()
        # Hisense = the 1920x1080 non-primary screen (the one Discord is moved to)
        target = next((m for m in mons if not m["primary"] and m["work"][2] >= 1900), None)
        if target is None:
            target = next((m for m in mons if not m["primary"]), None)
        if target is not None:
            L, T, W, H = target["work"]
            w32.place_window(proj["hwnd"], L + W // 8, T + H // 8, W * 3 // 4, H * 3 // 4, "projector")
        # behind the Discord window (HWND_BOTTOM = 1), without activating
        u.SetWindowPos(proj["hwnd"], 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOSIZE|NOMOVE|NOACTIVATE
        return proj
    except Exception as exc:
        log(f"position projector failed: {exc}")
        return None


def _hide_obs_main() -> None:
    """Send the OBS main window to the bottom so it never pops over the game."""
    try:
        import win32 as w32
        u = ctypes.windll.user32
        for w in w32.all_windows():
            if w["proc"].lower() == "obs64.exe" and (w["title"] or "").startswith("OBS "):
                u.SetWindowPos(w["hwnd"], 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_BOTTOM, NOSIZE|NOMOVE|NOACTIVATE
    except Exception as exc:
        log(f"hide obs main failed: {exc}")


def _foreground():
    try:
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return 0


def _restore_foreground(hwnd: int) -> None:
    try:
        import win32 as w32
        if hwnd:
            w32.restore_foreground(hwnd)
    except Exception:
        pass


def prepare_projector() -> dict:
    """Ensure OBS is up with the gamma filter on the game scene + a Program projector."""
    preset = current_preset()
    values = PRESET_FILTERS.get(preset, PRESET_FILTERS["Default"])
    fg = _foreground()
    out: dict = {"preset": preset, "filter": values}
    if not obs_up():
        out["launched"] = launch_obs()
        if not out["launched"]:
            out["ok"] = False
            out["error"] = "OBS did not start"
            return out
    oc = ObsClient()
    try:
        program = oc.request("GetCurrentProgramScene").get("currentProgramSceneName") or ""
        game_scene = _running_game()
        if game_scene and (not program.startswith("GAME_") or program != game_scene):
            oc.request("SetCurrentProgramScene", {"sceneName": game_scene})
            program = game_scene
        out["scene"] = program
        out["sources"] = apply_filter(oc, values)

        proj = _projector_window()
        if not proj:
            oc.request("OpenVideoMixProjector", {
                "videoMixType": "OBS_WEBSOCKET_VIDEO_MIX_TYPE_PROGRAM",
                "monitorIndex": -1,           # -1 = windowed projector
            })
            end = time.time() + 8
            while time.time() < end and not proj:
                time.sleep(0.35)
                proj = _projector_window()
        if proj:
            out["projector"] = proj["title"]
            out["projector_hwnd"] = proj["hwnd"]
            _position_projector()
        else:
            out["projector"] = None
        out["ok"] = bool(proj)
    finally:
        oc.close()
        _hide_obs_main()
        _restore_foreground(fg)
    return out


def sync_filter() -> dict:
    """Re-apply the filter for the current preset (cheap; for the resync loop)."""
    preset = current_preset()
    values = PRESET_FILTERS.get(preset, PRESET_FILTERS["Default"])
    if not obs_up():
        return {"ok": False, "error": "obs not running", "preset": preset}
    oc = ObsClient()
    try:
        names = apply_filter(oc, values)
        return {"ok": True, "preset": preset, "sources": names}
    finally:
        oc.close()


def close_projector() -> dict:
    """Close the projector window (when the squad wall stops)."""
    try:
        import win32 as w32
        u = ctypes.windll.user32
        proj = _projector_window()
        if not proj:
            return {"ok": True, "closed": False}
        u.PostMessageW(proj["hwnd"], 0x0010, 0, 0)   # WM_CLOSE
        return {"ok": True, "closed": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


if __name__ == "__main__":
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "status").lower()
    if cmd == "status":
        p = current_preset()
        print(f"preset: {p}")
        print("filter:", json.dumps(PRESET_FILTERS.get(p, PRESET_FILTERS["Default"])))
        print("obs up:", obs_up(), " projector:", bool(_projector_window()))
    elif cmd == "prepare":
        print(json.dumps(prepare_projector(), indent=1))
    elif cmd == "sync":
        print(json.dumps(sync_filter()))
    elif cmd == "close":
        print(json.dumps(close_projector()))
    else:
        print(__doc__)
