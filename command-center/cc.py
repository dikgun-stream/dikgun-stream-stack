#!/usr/bin/env python3
"""Command Center - the one dashboard that runs the whole DikGun stream stack.

One FastAPI app (127.0.0.1:7477) that reaches into every component:

    OBS          obs-websocket (127.0.0.1:4455)   scenes, streams, virtual cam
    TikTok LIVE  CDP (127.0.0.1:9222)             scene switching, Go LIVE flow
    relay        mediamtx API (127.0.0.1:9997)    active paths
    tunnel       cloudflared quick tunnel          URL + reachability
    overlays     overlay-server (127.0.0.1:7475)  health
    shim         public_shim (127.0.0.1:7480)     health
    deck         Stream Dock process              presence

Run:  python command-center\cc.py
UI :  http://127.0.0.1:7477/

The TikTok Go LIVE flow drives LIVE Studio's own UI over CDP (the app exposes no
service method for starting a live): ensure studio view -> click "Lets Go LIVE!"
-> optional title -> click "Go LIVE". See golive.py.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "overlay-server"))
sys.path.insert(0, str(REPO / "tiktok"))

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import obs_client  # noqa: E402
import server as overlay_server  # noqa: E402  (config + obs_password)
import lsclient as ls  # noqa: E402
import golive as tl_live  # noqa: E402  (tiktok Go LIVE flow, same dir via sys.path? no - see import below)

# golive/tl_keeper live next to cc.py in command-center/, but lsclient lives in
# tiktok/. Import them directly from THIS directory.
import importlib.util as _ilu


def _load(name: str):
    spec = _ilu.spec_from_file_location(name, HERE / f"{name}.py")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tl_keeper = _load("tl_keeper")
tl_live = _load("golive")

app = FastAPI(title="DikGun Command Center")

OBS_WS = "ws://127.0.0.1:4455"
RELAY_API = "http://127.0.0.1:9997"
OVERLAY = "http://127.0.0.1:7475"
SHIM = "http://127.0.0.1:7480"
STATE = REPO / "tiktok" / "tiktok-overlays.json"

# -------------------------------------------------------------------- helpers

def http_json(url: str, timeout: float = 4.0) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def process_running(name: str) -> bool:
    try:
        script = ("Get-Process -ErrorAction SilentlyContinue | "
                  f"Where-Object {{ $_.ProcessName -like '{name}*' }} | Measure-Object | Select-Object -ExpandProperty Count")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                             capture_output=True, text=True, timeout=15)
        return out.stdout.strip().isdigit() and int(out.stdout.strip()) > 0
    except Exception:
        return False


async def obs_request(request_type: str, data: dict | None = None) -> dict:
    """One-shot obs-websocket call (fresh connection per request)."""
    c = obs_client.OBSClient(OBS_WS, password=overlay_server.obs_password())
    t = asyncio.create_task(c.run())
    try:
        for _ in range(25):
            await asyncio.sleep(0.2)
            if c.connected:
                break
        if not c.connected:
            return {"ok": False, "error": f"OBS not connected ({c.last_error})"}
        if data is None:
            data = {}
        resp = await asyncio.wait_for(c.request(request_type, data), timeout=8)
        return {"ok": True, **resp}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:160]}
    finally:
        t.cancel()


def tunnel_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


async def obs_status() -> dict:
    r = await obs_request("GetVersion")
    if not r.get("ok"):
        return {"connected": False, "error": r.get("error", "")}
    out: dict = {"connected": True, "streaming": False, "scene": "", "vcam": False,
                 "scenes": [], "streams": {}}
    try:
        st = await obs_request("GetStreamStatus")
        out["streaming"] = bool(st.get("outputActive"))
        cur = await obs_request("GetCurrentProgramScene")
        out["scene"] = cur.get("currentProgramSceneName", "")
        scenes = await obs_request("GetSceneList")
        out["scenes"] = [s.get("sceneName") for s in scenes.get("scenes", [])]
        vc = await obs_request("GetVirtualCamStatus")
        out["vcam"] = bool(vc.get("outputActive"))
        rb = await obs_request("GetReplayBufferStatus")
        out["replay"] = bool(rb.get("outputActive"))
        srv = await obs_request("GetOutputList")
        out["streams"] = {o.get("outputName"): {"active": o.get("outputActive")}
                          for o in srv.get("outputs", []) if o.get("outputKind") == "rtmp_output"}
        out["outputs"] = [{"name": o.get("outputName"), "active": bool(o.get("outputActive"))}
                          for o in srv.get("outputs", []) if o.get("outputKind") == "rtmp_output"]
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)[:120]
    return out


def tl_status() -> dict:
    out: dict = {"running": False, "cdp": False, "studio_view": False,
                 "scene": "", "source_count": 0}
    try:
        with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=3) as r:
            if r.status == 200:
                out["cdp"] = True
    except Exception:
        pass
    if not out["cdp"]:
        out["running"] = process_running("TikTokLIVEStudio")
        return out
    out["running"] = True
    try:
        t = ls.main_target()
        out["target"] = t.get("id", "")[:12]
        expr = ("(() => { const out=[]; for (const e of document.querySelectorAll('canvas')) {"
                "const b=e.getBoundingClientRect(); if (b.width>60&&b.height>60) out.push(1);} return out.length; })()")
        r = ls.eval_probe(expr)
        out["studio_view"] = bool(r.get("value"))
        r2 = ls.run(f"const s = await {ls.SERVICE}.source.getCurrentSceneSourceParamsSnapshot() || [];"
                    f"return JSON.stringify({{n: s.length, names: s.slice(0,3).map(x => (x.name||'').replace('DSH ',''))}});")
        val = r2.get("value")
        if isinstance(val, str):
            try:
                snap = json.loads(val)
                out["source_count"] = snap.get("n", 0)
                out["scene_sources"] = snap.get("names", [])
            except json.JSONDecodeError:
                pass
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)[:140]
    return out


def relay_status() -> dict:
    data = http_json(f"{RELAY_API}/v3/paths/list") or {}
    paths = data.get("items", [])
    return {"up": bool(paths is not None), "paths": [
        {"name": p.get("name"), "ready": p.get("ready"), "readers": len(p.get("readers") or [])}
        for p in paths][:12]}


def tunnel_status() -> dict:
    st = tunnel_state()
    url = st.get("url", "")
    reachable = False
    if url:
        try:
            with urllib.request.urlopen(url, timeout=8) as r:
                reachable = 200 <= r.status < 500
        except urllib.error.HTTPError as e:
            reachable = e.code < 500
        except Exception:
            reachable = False
    return {"url": url, "token": st.get("token", ""), "reachable": reachable}


def _code_or_zero(url: str, timeout: float = 8.0) -> int:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def open_port(port: int, host: str = "127.0.0.1") -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def simple_health(url: str) -> bool:
    # any HTTP response below 500 counts as up - the shim legitimately 404s on
    # the bare root and urllib raises on every 4xx otherwise.
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


async def all_status() -> dict:
    obs = await obs_status()
    relay = await asyncio.to_thread(relay_status)
    tl = await asyncio.to_thread(tl_status)
    return {
        "ts": time.time(),
        "obs": obs,
        "tl": tl,
        "relay": relay,
        "tunnel": await asyncio.to_thread(tunnel_status),
        "overlay": {"up": simple_health(f"{OVERLAY}/overlay/chat")},
        "shim": {"up": simple_health(SHIM)},
        "processes": {
            "tiktok_live_studio": process_running("TikTok"),
            "obs64": process_running("obs64"),
            "cloudflared": process_running("cloudflared"),
            "mediamtx": process_running("mediamtx"),
        },
        "deck": {"up": process_running("StreamDock") or process_running("HotSpot")
                 or process_running("Stream Dock")},
        "supervise": {"on": SUPERVISE["on"], "recent": SUPERVISE["actions"][-3:]},
    }


# ---------------------------------------------------------------------- models

class SceneBody(BaseModel):
    name: str


class GoLiveBody(BaseModel):
    """Services are checkboxes: each endpoint can stream horizontal/vertical."""
    obs_scene: str | None = None
    tl_scene: str | None = None
    title: str | None = None
    twitch: dict | None = None          # {"h": bool, "v": bool}
    youtube: dict | None = None         # {"h": bool, "v": bool}
    tiktok: bool = False                # LIVE Studio is vertical-only
    camera: bool = False                # put the OBS-cam facecam in the TikTok scene first
    dry_run: bool = False               # resolve + report, start nothing
    # legacy aliases
    twitch_b: bool = False
    youtube_b: bool = False




OUTPUT_ALIASES = {
    # service + orientation -> candidate OBS websocket output names
    ("twitch", "h"): ["simple_stream", "Twitch", "twitch"],
    ("youtube", "h"): ["YouTube", "youtube"],
    ("youtube", "v"): ["YouTube V", "YouTube Vertical", "YouTube - RTMPS", "YouTubeV"],
}

# Aitum plugin outputs (multistream / vertical canvas) are NOT obs-websocket
# outputs: they cannot be started over the websocket. They ride the main stream
# when their "enabled" flag is set, so the dashboard reports them instead.
import os as _os


def plugin_output_state(name: str) -> dict:
    apd = _os.environ["APPDATA"]
    for cfg in (f"{apd}/obs-studio/plugin_config/aitum-multistream/config.json",
                f"{apd}/obs-studio/plugin_config/vertical-canvas/config.json"):
        try:
            j = json.loads(open(cfg, encoding="utf-8-sig").read())
        except Exception:
            continue
        for prof in (j.get("profiles") or []):
            for o in (prof.get("outputs") or []):
                if o.get("name") == name:
                    if "enabled" not in o or o.get("enabled") is None:
                        return {"plugin": True, "name": name, "enabled": None,
                                "target": f"{o.get('stream_server')}/{o.get('stream_key')}",
                                "note": "Aitum output - toggled in the plugin panel, starts with the main stream"}
                    return {"plugin": True, "name": name, "enabled": bool(o.get("enabled")),
                            "target": f"{o.get('stream_server')}/{o.get('stream_key')}",
                            "note": "Aitum output - starts with the main OBS stream"}
        for cv in (j.get("canvas") or []):
            for o in (cv.get("stream_outputs") or []):
                if o.get("name") == name:
                    if "enabled" not in o or o.get("enabled") is None:
                        return {"plugin": True, "name": name, "enabled": None,
                                "target": f"{o.get('stream_server')}/{o.get('stream_key')}",
                                "note": "Aitum output - toggled in the plugin panel, starts with the main stream"}
                    return {"plugin": True, "name": name, "enabled": bool(o.get("enabled")),
                            "target": f"{o.get('stream_server')}/{o.get('stream_key')}",
                            "note": "Aitum output - starts with the main OBS stream"}
    return {"plugin": False}


async def find_output(service: str, orientation: str) -> str | None:
    """The OBS RTMP output whose name matches the service+orientation alias."""
    srv = await obs_request("GetOutputList")
    if not srv.get("ok"):
        return None
    names = [o.get("outputName") for o in srv.get("outputs", [])
             if o.get("outputKind") == "rtmp_output"]
    for cand in OUTPUT_ALIASES.get((service, orientation), []):
        for n in names:
            if str(n).lower() == cand.lower():
                return str(n)
    # loose fallback: contains
    for cand in OUTPUT_ALIASES.get((service, orientation), []):
        for n in names:
            if cand.lower() in str(n).lower():
                return str(n)
    return None

STATE_FILE = HERE / "state.json"


def _load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state() -> None:
    try:
        STATE_FILE.write_text(json.dumps({"supervise": SUPERVISE["on"],
                                          "keepalive": KEEPALIVE["on"],
                                          "sync": SYNC["on"]}, indent=2),
                              encoding="utf-8")
    except Exception:
        pass


GOLIVE_STATE: dict = {"running": False, "steps": []}
KEEPALIVE: dict = {"on": bool(_load_state().get("keepalive", False)), "last": None}
# Scene sync: follow OBS's program scene in LIVE Studio. The TikTok camera clip
# is per-scene, so this is what keeps the facecam correct while streaming.
SYNC: dict = {"on": bool(_load_state().get("sync", False)), "last_obs": None,
              "last_tl": None, "switches": 0, "skipped": None}
# The deck's buttons are website actions against the overlay server on :7475,
# so when that process dies every deck key silently does nothing. The dashboard
# supervises the local services that have no window and no auto-start.
SUPERVISE: dict = {"on": bool(_load_state().get("supervise", True)), "actions": [],
                   "tunnel_last": 0.0}


def _start_overlay_server() -> bool:
    try:
        log = open(os.path.join(os.environ["TEMP"], "cc_overlay_server.err"), "a")
        subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app",
                          "--host", "127.0.0.1", "--port", "7475", "--log-level", "info"],
                         cwd=str(REPO / "overlay-server"), stdout=log, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except Exception:
        return False


def _start_shim() -> bool:
    try:
        st = tunnel_state()
        token = st.get("token") or ""
        log = open(os.path.join(os.environ["TEMP"], "cc_shim.err"), "a")
        subprocess.Popen([sys.executable, str(REPO / "tiktok" / "public_shim.py"),
                          "--port", "7480", "--token", token],
                         cwd=str(REPO / "tiktok"), stdout=log, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except Exception:
        return False


async def _scene_sync_loop():
    """Poll OBS's program scene and mirror it in LIVE Studio (linked scenes)."""
    client = None
    task = None
    while True:
        await asyncio.sleep(3)
        if not SYNC["on"]:
            continue
        try:
            if client is None or task is None or task.done():
                client = obs_client.OBSClient(OBS_WS, password=overlay_server.obs_password())
                task = asyncio.create_task(client.run())
                await asyncio.sleep(0.8)
            if not client.connected:
                continue
            cur = await client.request("GetCurrentProgramScene", {})
            name = cur.get("currentProgramSceneName")
            if not name or name == SYNC["last_obs"]:
                continue
            SYNC["last_obs"] = name
            # OBS vertical-canvas scenes (V_*, "Vertical Scene") have no TL
            # counterpart; the landscape base name is what TL clones.
            candidates = [name]
            if name.startswith("V_"):
                candidates.append(name[2:])
            ok = False
            for cand in candidates:
                ok = await asyncio.to_thread(tl_switch_scene, cand)
                if ok:
                    SYNC["switches"] += 1
                    SYNC["last_tl"] = cand
                    SYNC["skipped"] = None
                    break
            if not ok:
                SYNC["skipped"] = name
        except Exception:
            client = None
            task = None


async def _supervise_loop():
    while True:
        await asyncio.sleep(20)
        if not SUPERVISE["on"]:
            continue
        try:
            if not simple_health(f"{OVERLAY}/overlay/chat"):
                ok = await asyncio.to_thread(_start_overlay_server)
                SUPERVISE["actions"].append({"ts": time.time(), "what": "overlay server", "started": ok})
            if not simple_health(SHIM):
                ok = await asyncio.to_thread(_start_shim)
                SUPERVISE["actions"].append({"ts": time.time(), "what": "shim", "started": ok})
            if not await asyncio.to_thread(lambda: open_port(1935)):
                await asyncio.to_thread(overlay_server._ensure_relay)
                SUPERVISE["actions"].append({"ts": time.time(), "what": "relay", "started": True})
            # quick tunnels expire (~daily) and 1033 the panels; TL overlays are
            # localhost now, so rotating the tunnel costs nothing important.
            st = tunnel_state()
            url = st.get("url", "")
            if url and time.time() - SUPERVISE.get("tunnel_last", 0.0) > 600:
                ok = await asyncio.to_thread(lambda: 200 <= _code_or_zero(url) < 500)
                if not ok:
                    res = await asyncio.to_thread(tl_keeper.refresh_tunnel)
                    SUPERVISE["tunnel_last"] = time.time()
                    SUPERVISE["actions"].append({"ts": time.time(), "what": "tunnel",
                                                 "started": bool(res.get("ok")),
                                                 "url": res.get("url", "")})
            SUPERVISE["actions"] = SUPERVISE["actions"][-20:]
        except Exception as exc:  # noqa: BLE001
            SUPERVISE["actions"].append({"ts": time.time(), "what": "error", "detail": str(exc)[:120]})


async def _keepalive_loop():
    while True:
        await asyncio.sleep(30)
        if not KEEPALIVE["on"]:
            continue
        try:
            up = await asyncio.to_thread(tl_keeper.cdp_up)
            if not up:
                res = await asyncio.to_thread(tl_keeper.ensure_running)
                KEEPALIVE["last"] = {"ts": time.time(), "result": res}
        except Exception as exc:  # noqa: BLE001
            KEEPALIVE["last"] = {"ts": time.time(), "error": str(exc)[:120]}


# ---------------------------------------------------------------------- routes

@app.get("/api/status")
async def status():
    return JSONResponse(await all_status())


@app.post("/api/obs/scene")
async def obs_scene(b: SceneBody):
    return JSONResponse(await obs_request("SetCurrentProgramScene", {"sceneName": b.name}))


@app.post("/api/obs/stream")
async def obs_stream(b: dict):
    service = b.get("service", "")
    start = bool(b.get("start"))
    kind = "StartStream" if start else "StopStream"
    out: dict = {}
    outputs = await obs_request("GetOutputList")
    target = next((o.get("outputName") for o in outputs.get("outputs", [])
                   if o.get("outputKind") == "rtmp_output" and service.lower() in str(o.get("outputName")).lower()), None)
    if not target:
        return JSONResponse({"ok": False, "error": f"no RTMP output matching '{service}'"})
    r = await obs_request(kind, {"outputName": target})
    out[target] = r
    return JSONResponse({"ok": r.get("ok"), "output": target, "detail": r})


OBS_EXE = Path(r"C:\Program Files\obs-studio\bin\64bit\obs64.exe")


@app.post("/api/obs/launch")
async def obs_launch():
    """Start OBS with the DikGun profile/collection (no elevation needed)."""
    if not OBS_EXE.is_file():
        return JSONResponse({"ok": False, "error": f"OBS not found at {OBS_EXE}"})
    if process_running("obs64"):
        return JSONResponse({"ok": True, "already": True})
    try:
        subprocess.Popen([str(OBS_EXE), "--disable-shutdown-check",
                          "--profile", "Untitled", "--collection", "DikGun"],
                         cwd=str(OBS_EXE.parent),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return JSONResponse({"ok": True, "started": True})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:140]})


@app.post("/api/tl/launch")
async def tl_launch():
    """Launch/relaunch TikTok LIVE Studio with the CDP port (may need UAC)."""
    ps1 = REPO / "tiktok" / "launch-debug.ps1"
    if not ps1.is_file():
        return JSONResponse({"ok": False, "error": "launch-debug.ps1 missing"})
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                          "-File", str(ps1)],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return JSONResponse({"ok": True, "started": True,
                             "note": "accept the UAC prompt if it appears; check readiness in ~30s"})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:140]})


def tl_camera_scenes() -> dict:
    """Which cloned TL scenes carry the OBS-cam source (store read, no CDP)."""
    try:
        store = Path(os.environ["APPDATA"]) / "TikTok LIVE Studio" / "TTStore" / "services.json"
        d = json.loads(store.read_text(encoding="utf-8-sig"))["SourceService"]["state"]
    except Exception:
        return {"known": False}
    try:
        import livestudio_dump_scenes as _dump
        obs_names = set(_dump.obs_scenes())
        cloned = {n[2:] if n.startswith("V_") else n for n in obs_names if n != "Vertical Scene"}
    except Exception:
        cloned = set()
    with_cam, without = [], []
    for scene in d.get("scenes", []):
        name = str(scene.get("name"))
        if cloned and name not in cloned:
            continue
        entry = (d.get("sceneSource") or {}).get(scene.get("id")) or {}
        data = entry.get("data") or {}
        if not data:
            continue
        has = any(v.get("type") == "camera" for v in data.values())
        (with_cam if has else without).append(name)
    return {"known": True, "with_camera": with_cam, "without_camera": without}


@app.get("/api/tl/camera/status")
async def tl_camera_status():
    obs = await obs_status()
    return JSONResponse({"vcam": bool(obs.get("vcam")), "scenes": await asyncio.to_thread(tl_camera_scenes)})


@app.post("/api/tl/camera")
async def tl_camera(b: dict):
    """Add/remove the OBS Virtual Camera source in the TikTok scenes."""
    action = str(b.get("action", "apply"))
    only = str(b.get("only", ""))
    if action not in ("apply", "remove"):
        return JSONResponse({"ok": False, "error": "action must be apply|remove"})
    script = REPO / "tiktok" / "livestudio_camera_from_obs.py"
    if not script.is_file():
        return JSONResponse({"ok": False, "error": "livestudio_camera_from_obs.py missing"})

    def run():
        args = [sys.executable, str(script), "--apply"]
        args += ["--remove"] if action == "remove" else ["--no-vcam"]
        if only:
            args += ["--only", only]
        r = subprocess.run(args, cwd=str(REPO / "tiktok"), capture_output=True, text=True, timeout=1800)
        return {"returncode": r.returncode, "stdout": (r.stdout or "")[-1500:],
                "stderr": (r.stderr or "")[-600:]}
    try:
        res = await asyncio.to_thread(run)
        return JSONResponse({"ok": res["returncode"] == 0, "action": action, **res})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:160]})


@app.post("/api/tl/verify-overlays")
async def tl_verify_overlays():
    """Do TL's Link sources actually RENDER from their current host?

    Switches to GAME_Tarkov, screenshots the portrait preview and measures the
    regions the overlays occupy. Blank regions on localhost = the app is not
    loading 127.0.0.1 pages, and the fix is livestudio_repoint.py --apply
    (tunnel mode). Returns the per-region numbers so it is measurable, not a
    guess."""
    import livestudio_mirror as mirror
    import livestudio_dump_scenes as dump
    import lsshot

    def run() -> dict:
        st = dump.tl_scenes()
        scene = next((s for s in st if str(s.get("name")) == "GAME_Tarkov"), None)
        if not scene:
            return {"ok": False, "error": "no GAME_Tarkov TL scene"}
        sid = str(scene.get("id"))
        r = ls.run(f"try{{ await {ls.SERVICE}.source.updateCurrScene({json.dumps(sid)}); return 'ok'; }}"
                   f"catch(e){{ return String(e); }}")
        if str(r.get("value")) != "ok":
            return {"ok": False, "error": "could not switch TL to GAME_Tarkov (stale id?)"}
        time.sleep(8)
        expr = ("(() => { const out=[]; for (const e of document.querySelectorAll('canvas')) {"
                "const b=e.getBoundingClientRect(); if (b.width>60&&b.height>60) out.push({x:Math.round(b.left),y:Math.round(b.top),w:Math.round(b.width),h:Math.round(b.height)});} return out; })()")
        raw = ls.eval_probe(expr).get("value")
        rects = json.loads(raw) if isinstance(raw, str) else (raw or [])
        rect = next((x for x in rects if x["h"] > x["w"]), None)
        if not rect:
            return {"ok": False, "error": "no portrait preview (TL not in studio view)"}
        png = Path(os.environ["TEMP"]) / "tl_verify_overlays.png"
        if not asyncio.run(lsshot._capture(rect, png)):
            return {"ok": False, "error": "screenshot failed"}
        from PIL import Image
        import numpy as np
        a = np.asarray(Image.open(png).convert("RGB")).astype(float)
        h, w, _ = a.shape
        # regions in canvas fractions: chat/input bottom-left, alerts top-left
        regions = {
            "chat_bottom_left": a[int(h * 0.55):int(h * 0.75), 0:int(w * 0.45)],
            "input_bottom_left": a[int(h * 0.68):int(h * 0.80), 0:int(w * 0.32)],
            "alerts_top_left": a[0:int(h * 0.12), 0:int(w * 0.30)],
        }
        out = {name: round(float((np.asarray(reg, dtype=float).max(axis=2) > 60).mean() * 100), 2)
               for name, reg in regions.items()}
        # alerts_top_left overlaps the game band (game pixels count as "lit"),
        # so only the regions below the band are trustworthy signals.
        rendered = out["input_bottom_left"] > 0.5 or out["chat_bottom_left"] > 0.5
        return {"ok": True, "rendered": rendered, "regions_lit_pct": out,
                "overlay_mode": overlay_url_mode(),
                "verdict": ("overlays render - host is fine" if rendered else
                            "overlay regions are blank - flip to tunnel mode: "
                            "python tiktok/livestudio_repoint.py --apply")}

    try:
        res = await asyncio.to_thread(run)
        return JSONResponse(res)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:160]})


@app.post("/api/obs/replay")
async def obs_replay(b: dict):
    """Replay buffer: start/stop the rolling buffer, or save a clip to disk."""
    action = str(b.get("action", ""))
    req = {"start": "StartReplayBuffer", "stop": "StopReplayBuffer",
           "save": "SaveReplayBuffer"}.get(action)
    if not req:
        return JSONResponse({"ok": False, "error": "action must be start|stop|save"})
    r = await obs_request(req)
    return JSONResponse({"ok": bool(r.get("ok")), "action": action, "detail": r})


CLIPS_DIR = Path("Q:/Game Clips")


@app.post("/api/clips/vertical")
async def clips_vertical(b: dict):
    """Make a portrait (TikTok-framed) copy of a clip. No file = newest replay."""
    target = str(b.get("file", "")).strip()
    if not target:
        try:
            clips = sorted(CLIPS_DIR.glob("Replay*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            clips = [c for c in clips if "[vertical]" not in c.name]
            if not clips:
                return JSONResponse({"ok": False, "error": "no replay clips found in Q:/Game Clips"})
            target = str(clips[0])
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": f"clip folder: {exc}"[:140]})
    script = REPO / "tools" / "clip_vertical.py"
    if not script.is_file():
        return JSONResponse({"ok": False, "error": "tools/clip_vertical.py missing"})

    def run():
        r = subprocess.run([sys.executable, str(script), target],
                           capture_output=True, text=True, timeout=3600)
        return {"returncode": r.returncode,
                "stdout": (r.stdout or "")[-600:], "stderr": (r.stderr or "")[-400:]}
    try:
        res = await asyncio.to_thread(run)
        return JSONResponse({"ok": res["returncode"] == 0, "file": target, **res})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:160]})


@app.post("/api/obs/vcam")
async def obs_vcam(b: dict):
    on = bool(b.get("on"))
    return JSONResponse(await obs_request("StartVirtualCam" if on else "StopVirtualCam"))


def tl_switch_scene(name: str) -> bool:
    """Probe every store entry with this name until one switches LIVE."""
    import os as _os
    store = _os.path.join(_os.environ["APPDATA"], "TikTok LIVE Studio", "TTStore", "services.json")
    try:
        entries = json.loads(open(store, encoding="utf-8-sig").read())["SourceService"]["state"]["scenes"]
    except Exception:
        entries = []
    for sc in entries:
        if str(sc.get("name")) != name:
            continue
        r = ls.run(f"try{{ await {ls.SERVICE}.source.updateCurrScene({json.dumps(str(sc['id']))}); return 'ok'; }}"
                   f"catch(e){{ return String(e); }}")
        if str(r.get("value")) == "ok":
            return True
    return False


@app.post("/api/tl/scene")
async def tl_scene(b: SceneBody):
    try:
        ok = await asyncio.to_thread(tl_switch_scene, b.name)
        return JSONResponse({"ok": ok})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:140]})


@app.post("/api/scene/both")
async def scene_both(b: SceneBody):
    """Switch the SAME scene in OBS and LIVE Studio together (linked scenes)."""
    res: dict = {}
    r1 = await obs_request("SetCurrentProgramScene", {"sceneName": b.name})
    res["obs"] = {"ok": bool(r1.get("ok")), "error": r1.get("error", "")}
    res["tl"] = {"ok": await asyncio.to_thread(tl_switch_scene, b.name)}
    return JSONResponse({"ok": res["obs"]["ok"] or res["tl"]["ok"], **res})


@app.post("/api/tl/relaunch")
async def tl_relaunch():
    return JSONResponse(tl_keeper.ensure_running())


@app.post("/api/tl/golive/prepare")
async def tl_golive_prepare(b: GoLiveBody):
    """Open TL's pre-live panel (title/cover) without starting the live."""
    try:
        ok = await asyncio.to_thread(tl_live.prepare, b.title or "")
        return JSONResponse({"ok": ok, "note": "pre-live panel opened; call /api/tl/golive/start to go live"})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:160]})


@app.post("/api/tl/golive/close")
async def tl_golive_close():
    """Close the pre-live panel without starting (back out safely)."""
    return JSONResponse({"ok": await asyncio.to_thread(tl_live.close)})


@app.get("/api/tl/golive/panel")
async def tl_golive_panel():
    """Read the pre-live panel state (open, title text, GO LIVE button)."""
    return JSONResponse(await asyncio.to_thread(tl_live.status))


@app.post("/api/tl/golive/start")
async def tl_golive_start():
    try:
        ok = await asyncio.to_thread(tl_live.start)
        return JSONResponse({"ok": ok})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:160]})


def overlay_url_mode() -> dict:
    """Which host TL's browser sources point at - localhost or the tunnel."""
    try:
        store = Path(os.environ["APPDATA"]) / "TikTok LIVE Studio" / "TTStore" / "services.json"
        d = json.loads(store.read_text(encoding="utf-8-sig"))["SourceService"]["state"]
    except Exception:
        return {"known": False}
    # only the CLONED scene set matters; deleted probe scenes stay in the store
    # forever and would otherwise create a permanent "mixed" warning
    try:
        import livestudio_dump_scenes as _dump
        cloned = set(_dump.obs_scenes())
    except Exception:
        cloned = set()
    local = tunnel = other = 0
    for scene in d.get("scenes", []):
        if cloned and str(scene.get("name")) not in cloned:
            continue
        entry = (d.get("sceneSource") or {}).get(scene.get("id")) or {}
        for v in (entry.get("data") or {}).values():
            if v.get("type") != "browser":
                continue
            url = str((v.get("payload") or {}).get("url", ""))
            if not url:
                continue
            if "127.0.0.1" in url or "localhost" in url:
                local += 1
            elif "trycloudflare.com" in url:
                tunnel += 1
            else:
                other += 1
    return {"known": True, "localhost": local, "tunnel": tunnel, "other": other,
            "mode": "localhost" if local and not tunnel else ("tunnel" if tunnel and not local else "mixed")}


@app.get("/api/golive/readiness")
async def golive_readiness():
    """Everything GO LIVE needs, checked up front (blockers vs warnings)."""
    blockers: list[str] = []
    warnings: list[str] = []
    obs = await obs_status()
    if not obs.get("connected"):
        blockers.append("OBS is not running / websocket down")
    if obs.get("connected") and not obs.get("streaming"):
        warnings.append("OBS is not streaming yet (GO LIVE will start Twitch if ticked)")
    if obs.get("connected") and not obs.get("replay"):
        warnings.append("Replay buffer is off (no clips while live)")
    cam = tl_camera_scenes()
    if cam.get("known") and cam.get("with_camera") and obs.get("connected") and not obs.get("vcam"):
        warnings.append("TikTok scenes use the OBS-cam source but OBS Virtual Camera is OFF - "
                        "the facecam boxes will be black")
    if not simple_health(f"{OVERLAY}/overlay/chat"):
        blockers.append("overlay server is down (overlays + deck dead)")
    omode = overlay_url_mode()
    if omode.get("known"):
        tunnel_state_ = tunnel_state()
        tunalive = 200 <= _code_or_zero(tunnel_state_.get("url", "")) < 500
        if omode.get("localhost"):
            # measured 2026-12-02: TL renders nothing for 127.0.0.1 Link sources
            # (input region 0.00% lit localhost vs 4.23% on the tunnel).
            msg = (f"{omode['localhost']} TL Link source(s) still point at localhost, "
                   f"which TL does not load - run livestudio_repoint.py --apply --to-tunnel")
            if omode.get("tunnel"):
                warnings.append(msg + " (possibly stale store entries)")
            else:
                blockers.append(msg)
        if omode.get("tunnel") and not tunalive:
            blockers.append("TL overlay sources point at a dead tunnel - run "
                            "livestudio_repoint.py --apply")

    def tl_check() -> dict:
        out = {"cdp": False, "studio": False, "go_live_button": False}
        import urllib.request as _ur
        try:
            with _ur.urlopen("http://127.0.0.1:9222/json/version", timeout=3) as r:
                out["cdp"] = r.status == 200
        except Exception:
            return out
        try:
            import golive as g
            g._enter_studio()
            time.sleep(1.0)
            out["studio"] = True
            out["go_live_button"] = bool(g.find_text("Lets Go LIVE", contains=True))
        except Exception:
            pass
        return out

    tl = await asyncio.to_thread(tl_check)
    if not tl["cdp"]:
        blockers.append("TikTok LIVE Studio is not running (launch it / press STREAM MODE)")
    elif not tl["studio"]:
        warnings.append("TL is on its home screen - GO LIVE will switch it to Studio")
    elif not tl["go_live_button"]:
        warnings.append("TL Studio has no 'Lets Go LIVE' button visible - check the app state")

    return JSONResponse({"ready": not blockers, "blockers": blockers, "warnings": warnings,
                         "obs": obs, "tl": tl, "overlay_mode": omode})


@app.post("/api/golive")
async def unified_golive(b: GoLiveBody):
    """One button: OBS scene + streams + TL scene + TikTok live, step by step."""
    if GOLIVE_STATE["running"]:
        return JSONResponse({"ok": False, "error": "go-live already running"})
    GOLIVE_STATE["running"] = True
    GOLIVE_STATE["steps"] = []

    async def run():
        async def step(name: str, fn):
            GOLIVE_STATE["steps"].append({"name": name, "state": "running"})
            try:
                res = fn()
                if inspect.isawaitable(res):
                    res = await res
                state = "done"
                if isinstance(res, dict) and res.get("ok") is False:
                    state = "error"
                GOLIVE_STATE["steps"][-1].update({"state": state, "detail": res})
            except Exception as exc:  # noqa: BLE001
                GOLIVE_STATE["steps"][-1].update({"state": "error", "detail": str(exc)[:120]})

        async def start_output(service: str, orientation: str):
            # 1. Aitum plugin outputs ride the main stream - report, don't start
            pname = {"youtube": {"h": "YouTube Output", "v": "Youtube Vertical"}}                 .get(service, {}).get(orientation)
            if pname:
                st = plugin_output_state(pname)
                if st.get("plugin"):
                    return {"ok": True, "output": pname, "managed_by": "Aitum plugin",
                            "enabled": st.get("enabled"), "detail": st.get("note", "")}
            # 2. obs-websocket outputs. OBS 33 in Simple mode may not list
            # "simple_stream" until the first start - attempt the alias anyway.
            out = await find_output(service, orientation)
            if not out:
                alias0 = OUTPUT_ALIASES.get((service, orientation), [""])[0]
                if alias0 == "simple_stream":
                    if b.dry_run:
                        return {"ok": True, "output": alias0,
                                "note": "not in GetOutputList yet - attempted at real go-live"}
                    r = await obs_request("StartStream", {"outputName": alias0})
                    return {"ok": r.get("ok"), "output": alias0, "detail": r}
                return {"ok": False, "error": f"no OBS output for {service} {orientation.upper()}"}
            if b.dry_run:
                return {"ok": True, "output": out, "dry_run": True}
            r = await obs_request("StartStream", {"outputName": out})
            return {"ok": r.get("ok"), "output": out, "detail": r}

        if b.obs_scene and not b.dry_run:
            await step(f"OBS scene -> {b.obs_scene}", lambda: obs_request("SetCurrentProgramScene", {"sceneName": b.obs_scene}))

        twitch = b.twitch or ({"h": bool(b.twitch_b), "v": False})
        youtube = b.youtube or ({"h": bool(b.youtube_b), "v": False})
        for svc, ori in (("twitch", "h"), ("twitch", "v"), ("youtube", "h"), ("youtube", "v")):
            box = twitch if svc == "twitch" else youtube
            if box and box.get(ori):
                await step(f"{svc.title()} {ori.upper()} stream", lambda svc=svc, ori=ori: start_output(svc, ori))
        if b.tl_scene:
            def tlswitch():
                sid = tl_keeper.scene_id(b.tl_scene)
                if not sid:
                    return {"ok": False, "error": "scene not found"}
                r = ls.run(f"try{{ await {ls.SERVICE}.source.updateCurrScene({json.dumps(sid)}); return 'ok'; }}"
                           f"catch(e){{ return 'ERR ' + String(e); }}")
                return {"ok": r.get("value") == "ok"}
            await step(f"TikTok scene -> {b.tl_scene}", lambda: asyncio.to_thread(tlswitch))
        if b.camera:
            def cam_step():
                if b.dry_run:
                    st = tl_camera_scenes()
                    return {"ok": True, "dry_run": True,
                            "scenes_with_camera": st.get("with_camera", [])}
                script = REPO / "tiktok" / "livestudio_camera_from_obs.py"
                args = [sys.executable, str(script), "--apply", "--no-vcam"]
                if b.tl_scene:
                    args += ["--only", b.tl_scene]
                r = subprocess.run(args, cwd=str(REPO / "tiktok"),
                                   capture_output=True, text=True, timeout=1800)
                return {"ok": r.returncode == 0, "stdout": (r.stdout or "")[-500:]}
            await step("TikTok facecam (OBS Virtual Camera)", lambda: asyncio.to_thread(cam_step))

        if b.tiktok:
            if b.dry_run:
                await step("TikTok GO LIVE (dry-run)", lambda: {"ok": True, "dry_run": True,
                           "note": "would open the pre-live panel and click GO LIVE"})
            else:
                await step("TikTok pre-live panel", lambda: asyncio.to_thread(tl_live.prepare, b.title or ""))
                await step("TikTok GO LIVE", lambda: asyncio.to_thread(tl_live.start))
        GOLIVE_STATE["running"] = False

    asyncio.create_task(run())
    return JSONResponse({"ok": True, "steps": GOLIVE_STATE["steps"]})


@app.get("/api/golive/status")
async def golive_status():
    return JSONResponse(GOLIVE_STATE)


@app.post("/api/golive/stop-all")
async def golive_stop_all():
    """Stop every active OBS RTMP output."""
    srv = await obs_request("GetOutputList")
    stopped = []
    for o in srv.get("outputs", []):
        if o.get("outputKind") == "rtmp_output" and o.get("outputActive"):
            name = o.get("outputName")
            r = await obs_request("StopStream", {"outputName": name})
            stopped.append({"name": name, "ok": r.get("ok")})
    return JSONResponse({"ok": True, "stopped": stopped})


@app.post("/api/tunnel/refresh")
async def tunnel_refresh():
    return JSONResponse(tl_keeper.refresh_tunnel())


# --------------------------------------------------------------------- filters
# OBS: color_filter_v2 ("RT Gamma" convention from obs-build/tarkov_brightness.py:
# gamma is the tool that keeps black at 0; additive brightness washes).
OBS_FILTER = "RT Gamma"
OBS_COLOR_KEYS = {"gamma", "brightness", "contrast", "saturation"}


def _obs_filter_settings(r: dict) -> dict:
    st = r.get("filterSettings") or {}
    return {k: float(st.get(k, 0.0)) for k in OBS_COLOR_KEYS}


@app.get("/api/obs/game-sources")
async def obs_game_sources():
    """Game-capture inputs across the program (the gamma targets)."""
    lst = await obs_request("GetInputList")
    out = [i.get("inputName") for i in lst.get("inputs", [])
           if i.get("inputKind") == "game_capture"]
    return JSONResponse({"ok": True, "sources": out})


@app.get("/api/obs/filters")
async def obs_filters(source: str = ""):
    """The colour filter values on one OBS source."""
    if not source:
        return JSONResponse({"ok": False, "error": "?source= required"})
    lst = await obs_request("GetSourceFilterList", {"sourceName": source})
    for f in lst.get("filters", []):
        if f.get("filterName") == OBS_FILTER:
            det = await obs_request("GetSourceFilter", {"sourceName": source, "filterName": OBS_FILTER})
            return JSONResponse({"ok": True, "source": source, "settings": _obs_filter_settings(det)})
    return JSONResponse({"ok": True, "source": source, "settings": None, "note": "no RT Gamma filter yet"})


@app.post("/api/obs/filters/set")
async def obs_filters_set(b: dict):
    """Create/update the RT Gamma color filter on one OBS source."""
    source = str(b.get("source", ""))
    if not source:
        return JSONResponse({"ok": False, "error": "source required"})
    vals = {k: float(b.get(k, 0.0)) for k in OBS_COLOR_KEYS if k in b}
    lst = await obs_request("GetSourceFilterList", {"sourceName": source})
    if not any(f.get("filterName") == OBS_FILTER for f in lst.get("filters", [])):
        r = await obs_request("CreateSourceFilter", {"sourceName": source, "filterName": OBS_FILTER,
                                                     "filterKind": "color_filter_v2", "filterSettings": vals})
        if not r.get("ok"):
            return JSONResponse({"ok": False, "error": f"create failed: {r.get('error')}"})
    r = await obs_request("SetSourceFilterSettings", {"sourceName": source, "filterName": OBS_FILTER,
                                                      "filterSettings": vals})
    return JSONResponse({"ok": r.get("ok"), "source": source, "settings": vals})


@app.post("/api/tl/gamma")
async def tl_gamma(b: dict):
    """Apply the colour-adjust filter to game captures.

    scene omitted: every cloned TL scene (probed live - the store file lags).
    scene given: just that scene."""
    vals = {"gamma": float(b.get("gamma", 0.35)), "brightness": float(b.get("brightness", 0.0)),
            "contrast": float(b.get("contrast", 0.0)), "saturation": float(b.get("saturation", 1.0))}
    scene = str(b.get("scene", ""))

    def run():
        import json as _json
        import os as _os
        import time as _time
        import livestudio_apply_gamma as g
        store = _os.path.join(_os.environ["APPDATA"], "TikTok LIVE Studio", "TTStore", "services.json")
        try:
            entries = _json.loads(open(store, encoding="utf-8-sig").read())["SourceService"]["state"]["scenes"]
        except Exception:
            entries = []
        presets = {"Screen + Camera", "Full camera", "Blank",
                   "Screen + Camera (4:3)", "Wide camera", "Screen + Dual camera"}
        added = skipped = scenes_hit = 0
        seen = set()
        for sc in entries:
            name = str(sc.get("name"))
            if name in presets or str(sc.get("id")) in seen:
                continue
            if scene and name != scene:
                continue
            r = ls.run(f"try{{ await {ls.SERVICE}.source.updateCurrScene({_json.dumps(str(sc['id']))}); return 'ok'; }}"
                       f"catch(e){{ return String(e); }}")
            if str(r.get("value")) != "ok":
                continue
            seen.add(str(sc.get("id")))
            _time.sleep(0.9)
            a, s2 = g.apply_to_current("game", vals, remove=False)
            added += a
            skipped += s2
            scenes_hit += 1
        return {"added": added, "skipped": skipped, "scenes": scenes_hit}
    try:
        res = await asyncio.to_thread(run)
        return JSONResponse({"ok": True, **res, "settings": vals,
                             "note": "TL saturation is a MULTIPLIER (1.0 = unchanged)"})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:160]})


DECK_KEY = "dikgun-deck-2f8c"


@app.post("/api/deck/press")
async def deck_press(b: dict):
    """Run one deck action through the overlay server (same path the deck uses)."""
    action = str(b.get("action", ""))
    if action not in {"golive", "stop", "prep", "panic", "hint", "mic", "tiktok"}:
        return JSONResponse({"ok": False, "error": f"unknown action {action!r}"})
    try:
        with urllib.request.urlopen(f"{OVERLAY}/api/deck?action={action}&k={DECK_KEY}", timeout=15) as r:
            return JSONResponse({"ok": r.status == 200, "status": r.status})
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:140]})


@app.post("/api/stack/start")
async def stack_start():
    """Bring up every backend service: overlay server, relay, shim, tunnel."""
    def run():
        out = {"steps": []}
        # 1. overlay server (uvicorn :7475)
        if not simple_health(f"{OVERLAY}/overlay/chat"):
            try:
                subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app",
                                  "--host", "127.0.0.1", "--port", "7475", "--log-level", "warning"],
                                 cwd=str(REPO / "overlay-server"),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                out["steps"].append("overlay server: launched")
                time.sleep(4)
                out["steps"].append(f"overlay server: {'up' if simple_health(f'{OVERLAY}/overlay/chat') else 'not yet'}")
            except Exception as exc:  # noqa: BLE001
                out["steps"].append(f"overlay server: FAILED {str(exc)[:120]}")
        else:
            out["steps"].append("overlay server: already up")
        # 2. relay (mediamtx) + 3. shim/tunnel via the overlay server's pipeline
        try:
            out["relay"] = overlay_server._ensure_relay()
        except Exception as exc:  # noqa: BLE001
            out["relay"] = {"ok": False, "error": str(exc)[:160]}
        try:
            out["pipeline"] = overlay_server._ensure_tiktok_pipeline(repoint=False)
        except Exception as exc:  # noqa: BLE001
            out["pipeline"] = {"ok": False, "error": str(exc)[:160]}
        return out
    return JSONResponse(await asyncio.to_thread(run))


@app.post("/api/tl/sync")
async def tl_sync(b: dict):
    """Mirror OBS's program scene in LIVE Studio (keeps the facecam clip right)."""
    SYNC["on"] = bool(b.get("on"))
    _save_state()
    return JSONResponse({"ok": True, "on": SYNC["on"], "switches": SYNC["switches"],
                         "last": SYNC["last_tl"]})


@app.get("/api/tl/sync")
async def tl_sync_status():
    return JSONResponse({"on": SYNC["on"], "obs_scene": SYNC["last_obs"],
                         "tl_scene": SYNC["last_tl"], "switches": SYNC["switches"],
                         "skipped": SYNC["skipped"]})


@app.post("/api/tl/keepalive")
async def tl_keepalive(b: dict):
    """Auto-relaunch LIVE Studio if its debug port drops (needs elevation for UAC-free)."""
    KEEPALIVE["on"] = bool(b.get("on"))
    _save_state()
    return JSONResponse({"ok": True, "on": KEEPALIVE["on"], "note": "relaunch needs admin; the dashboard inherits it from Streamer-Mode"})


@app.post("/api/supervise")
async def supervise(b: dict):
    """Keep the windowless local services (overlay server, shim, relay) alive."""
    SUPERVISE["on"] = bool(b.get("on"))
    _save_state()
    return JSONResponse({"ok": True, "on": SUPERVISE["on"], "recent": SUPERVISE["actions"][-5:]})


@app.on_event("startup")
async def _startup():
    asyncio.create_task(_keepalive_loop())
    asyncio.create_task(_supervise_loop())
    asyncio.create_task(_scene_sync_loop())


class StreamModeBody(BaseModel):
    game: str = ""            # scene name; auto-detected from the running game when empty
    camera: bool = True       # stage the OBS-cam facecam in the TikTok scene
    launch: bool = True       # start OBS / LIVE Studio when they are not running


def _sync_coro(fn):
    """Run an async helper from the staging thread body."""
    def call(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))
    return call


@app.post("/api/streammode/start")
async def streammode_start(b: StreamModeBody):
    """STREAM MODE: stage every component so only GO LIVE remains.

    OBS on the game's scene, backend services up, LIVE Studio running/in studio
    view/on the same scene with the tunnel overlays and the facecam staged."""
    import streammode
    ns = {
        "obs_status": _sync_coro(obs_status),
        "obs_request": _sync_coro(obs_request),
        "process_running": process_running,
        "simple_health": simple_health,
        "start_overlay": _start_overlay_server,
        "start_shim": _start_shim,
        "tunnel_status": tunnel_status,
        "all_status": _sync_coro(all_status),
        "overlay_url_mode": overlay_url_mode,
        "tl_switch_scene": tl_switch_scene,
        "OBS_EXE": OBS_EXE,
        "OVERLAY": OVERLAY,
        "REPO": REPO,
    }
    try:
        res = await asyncio.to_thread(streammode.stage, ns, b.game, b.camera, b.launch)
        return JSONResponse(res)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(exc)[:200]})


# --------------------------------------------------------------------- static

PUBLIC = HERE / "public"


@app.get("/")
async def index():
    return FileResponse(PUBLIC / "index.html")


@app.get("/{path:path}")
async def static_or_404(path: str):
    if path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    target = (PUBLIC / path).resolve()
    if target.is_file() and str(target).startswith(str(PUBLIC.resolve())):
        return FileResponse(target)
    return FileResponse(PUBLIC / "index.html")


if __name__ == "__main__":
    import uvicorn
    print("  DikGun Command Center on http://127.0.0.1:7477/")
    uvicorn.run(app, host="127.0.0.1", port=7477, log_level="info")
