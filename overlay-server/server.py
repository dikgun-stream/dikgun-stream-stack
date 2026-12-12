"""
DikGun overlay + control server.

    python -m uvicorn server:app --host 127.0.0.1 --port 7475
    (or: python server.py)

Responsibilities
  * serve overlay pages to OBS browser sources
  * push events to those overlays over WebSocket
  * expose a control API + the test dashboard
  * proxy live OBS control (scenes, visibility, stream/record, stats)

Everything is local-only: it binds 127.0.0.1 and talks to OBS on localhost.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from obs_client import OBSClient
from twitch_irc import TwitchIRC
from chat_engine import ChatEngine
from input_capture import InputWatcher
from autoclip import AutoClipper, DEFAULTS as AUTOCLIP_DEFAULTS
import yt_chat
import rage as rage_mod
from deadlock_hud import (read_scoreboard, find_badge, read_damage, read_items,
                          KILL_THRESHOLD)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(name)-10s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("app")

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
CONFIG_PATH = ROOT / "config.json"

ALERT_TYPES = {"follow", "sub", "resub", "giftsub", "cheer", "raid", "tip", "host", "test"}

DEFAULT_CONFIG: dict[str, Any] = {
    "autoclip": dict(AUTOCLIP_DEFAULTS),
    "youtube": {"videoId": "", "verticalVideoId": "", "chatEnabled": False},
    "alerts": {"duration_ms": 4500, "max_queue": 6, "sound": False},
    "starting_soon": {"minutes": 5, "headline": "Starting Soon", "subline": "Grab a drink."},
    "goals": {
        "followers": {"label": "Followers", "current": 591, "target": 1000, "color": "#4ade80"},
        "subs": {"label": "Subs", "current": 0, "target": 50, "color": "#facc15"},
    },
    "labels": {"last_follower": "—", "last_sub": "—", "last_tip": "—"},
    "chat": {"max_messages": 12},
    "obs": {"url": "ws://127.0.0.1:4455"},
    # Anonymous IRC read-only feed. Covers chat, subs, gifts, raids, bits.
    # Followers are NOT announced in IRC -- those need EventSub (Streamer.bot).
    "twitch": {"channel": "dikgun", "enabled": True},
    "stream": {"title": "", "game": ""},
    "topic": {"text": "", "label": "Now Playing"},
    "panic": {"scene": "SHOW_BRB", "muteSources": ["Mic/Aux"]},
    "commands": {"enabled": True},
    "hints": [],
    "counters": {"deaths": 0, "kills": 0},
    "poll": {"active": False, "question": "", "options": [], "votes": {}},
    "deadlock": {"boon": 0, "souls": 0, "spirit": 0, "gun": 0, "vitality": 0,
                 "kills": 0, "assists": 0, "damage": 0, "items": [],
                 "account_id": 0, "session_start": 0, "wins": 0, "losses": 0,
                 "last_result": None, "player_name": ""},
}


# --------------------------------------------------------------------------- config
def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return _deep_merge(DEFAULT_CONFIG, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("config.json unreadable (%s) - using defaults", exc)
    return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


CONFIG: dict[str, Any] = load_config()


def obs_password() -> str | None:
    """Pull the password straight out of OBS's own websocket config."""
    p = Path(os.environ["APPDATA"]) / "obs-studio/plugin_config/obs-websocket/config.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("server_password")
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------------------ hub
class Hub:
    """Tracks overlay and dashboard sockets and fans events out."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.overlays: dict[str, set[WebSocket]] = {}
        self.controls: set[WebSocket] = set()

    async def add_overlay(self, ch: str, ws: WebSocket) -> None:
        async with self._lock:
            self.overlays.setdefault(ch, set()).add(ws)

    async def drop_overlay(self, ch: str, ws: WebSocket) -> None:
        async with self._lock:
            self.overlays.get(ch, set()).discard(ws)

    async def add_control(self, ws: WebSocket) -> None:
        async with self._lock:
            self.controls.add(ws)

    async def drop_control(self, ws: WebSocket) -> None:
        async with self._lock:
            self.controls.discard(ws)

    async def counts(self) -> dict[str, int]:
        async with self._lock:
            return {ch: len(v) for ch, v in self.overlays.items()}

    async def to_overlays(self, ch: str, payload: dict) -> int:
        async with self._lock:
            targets = list(self.overlays.get(ch, ()))
        dead = []
        for ws in targets:
            try:
                await asyncio.wait_for(ws.send_json(payload), timeout=5.0)
            except Exception:  # noqa: BLE001 - a wedged socket must not stall the fan-out
                dead.append(ws)
        for ws in dead:
            await self.drop_overlay(ch, ws)
        return len(targets) - len(dead)

    async def to_controls(self, payload: dict) -> None:
        async with self._lock:
            targets = list(self.controls)
        dead = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            await self.drop_control(ws)


HUB = Hub()

# ----------------------------------------------------------------------------- obs
OBS = OBSClient(url=CONFIG["obs"]["url"], password=obs_password())

# Super Saiyan rage meter: fed from the same OBS meter events the app already
# receives, so it needs no audio capture of its own.
RAGE = rage_mod.RageDetector(mic=str(CONFIG.get("rage", {}).get("mic") or "Mic/Aux"))


OBS_EVENTS_TO_FORWARD = {
    "CurrentProgramSceneChanged",
    "StreamStateChanged",
    "RecordStateChanged",
    "SceneItemEnableStateChanged",
}


def _on_obs_event(event_type: str, data: dict) -> None:
    # audio meters drive the rage meter (cheap arithmetic, safe in this callback)
    if event_type == "InputVolumeMeters":
        RAGE.feed(data)
        return
    if event_type == "InputMuteStateChanged":
        if (data or {}).get("inputName") == RAGE.mic:
            RAGE.muted = bool((data or {}).get("inputMuted"))
        return
    # the auto-clipper needs the saved path to trim the clip it just triggered
    if event_type == "ReplayBufferSaved":
        path = (data or {}).get("savedReplayPath")
        if path:
            asyncio.ensure_future(AUTOCLIP.on_replay_saved(path))
        return
    if event_type not in OBS_EVENTS_TO_FORWARD:
        return
    # called from the OBS reader loop, which is already on the event loop
    asyncio.ensure_future(
        HUB.to_controls({"kind": "obs_event", "event": event_type, "data": data})
    )


OBS.on_event = _on_obs_event

# auto-clipping: watches the game capture, groups kills, fires the replay buffer
AUTOCLIP = AutoClipper(
    CONFIG.get("autoclip") or {}, OBS,
    on_event=lambda st: asyncio.ensure_future(
        HUB.to_controls({"kind": "autoclip", "state": st})),
)


# --------------------------------------------------------------------------- twitch irc
CHAT = ChatEngine(CONFIG, lambda: save_config(CONFIG))


async def _irc_emit(event: dict) -> None:
    """Fan an IRC-derived event out to overlays and the dashboard."""
    channel = event.get("channel", "alerts")
    event.setdefault("id", f"irc-{int(time.time() * 1000)}")
    event.setdefault("ts", time.time())
    delivered = await HUB.to_overlays(channel, event)
    await HUB.to_controls({**event, "delivered": delivered, "source": "twitch"})

    # chat commands react to the same lines
    if event.get("type") == "chat" and CONFIG.get("commands", {}).get("enabled", True):
        for out in CHAT.handle(event.get("user", ""), event.get("message", ""),
                               bool(event.get("mod"))):
            ch = out.get("channel", "chat")
            n = await HUB.to_overlays(ch, out)
            await HUB.to_controls({**out, "delivered": n, "source": "command"})


IRC: TwitchIRC | None = (
    TwitchIRC(CONFIG["twitch"]["channel"], _irc_emit)
    if CONFIG.get("twitch", {}).get("enabled")
    else None
)


CAPTURES = Path(os.environ.get("LOCALAPPDATA", "C:\\")) / "StreamerMode" / "captures"
GAME_SOURCE = "SRC_Capture_Deadlock"


async def grab_game_frame(label: str = "frame", w: int = 1920, h: int = 1080) -> str | None:
    """Save one frame of the OBS game capture to disk.

    This is the *only* way we look at the game: OBS's own captured output, which
    the streamer is already broadcasting. No memory access, no injection, no
    process inspection.
    """
    import base64

    if not OBS.connected:
        return None
    try:
        res = await OBS.request("GetSourceScreenshot", {
            "sourceName": GAME_SOURCE, "imageFormat": "png",
            "imageWidth": w, "imageHeight": h,
        })
    except (RuntimeError, Exception):  # noqa: BLE001
        return None
    data = (res or {}).get("imageData", "")
    if "," not in data:
        return None
    CAPTURES.mkdir(parents=True, exist_ok=True)
    out = CAPTURES / f"{label}-{int(time.time() * 1000)}.png"
    try:
        out.write_bytes(base64.b64decode(data.split(",", 1)[1]))
    except Exception:  # noqa: BLE001
        return None
    return str(out)


# --------------------------------------------------------------- input overlay
# Streams global key/mouse transitions to the `input` overlay. The watcher runs
# on its own thread and hands work to the event loop thread-safely; the queue is
# bounded so a stalled consumer can never grow memory without limit.
_INPUT_QUEUE: asyncio.Queue | None = None
_INPUT_LOOP: asyncio.AbstractEventLoop | None = None
_INPUT: InputWatcher | None = None




_SECRET_KEY_RE = re.compile(r"(key|token|secret|password)", re.IGNORECASE)


def _redact_config(cfg: dict) -> dict:
    """Config for overlay sockets: blank any secret-looking value.

    Overlay pages are served through the public shim, so they must never receive
    keys/tokens (e.g. viewers.youtubeApiKey). The local dashboard keeps the full
    config via /api/config.
    """
    out: dict = {}
    for k, v in cfg.items():
        if isinstance(k, str) and _SECRET_KEY_RE.search(k) and v:
            out[k] = ""
        elif isinstance(v, dict):
            out[k] = {kk: ("" if (isinstance(kk, str) and _SECRET_KEY_RE.search(kk) and vv) else vv)
                      for kk, vv in v.items()}
        else:
            out[k] = v
    return out

# ------------------------------------------------------------------- deck keys
# The Stream Dock's BUILT-IN hotkey action sends Ctrl+Alt+Shift+F1..F12 (plus
# Ctrl+Alt+Shift+1..2). InputWatcher already polls these keys for the input
# overlay, so the deck needs no scripts of any kind - which is also what stops
# the Windows "security warning" the .bat buttons were producing. The map below
# mirrors Deck-Action.ps1 exactly (same endpoints, same bodies).
_DECK_COMBO = {"CTRL": False, "ALT": False, "SHIFT": False, "WIN": False}

# The deck's website-action buttons hit /api/deck with this key. It is a CSRF
# gate for the GET trigger, not a secret (the server binds loopback only).
DECK_KEY = os.environ.get("DECK_KEY", "dikgun-deck-2f8c")


_DECK_ACTIONS: dict[str, str] = {
    "F1": "golive", "F2": "stop", "F3": "prep", "F4": "streammode",
    "F5": "panic", "F6": "mic", "F7": "hint", "F8": "dashboard", "F9": "chat",
    "F10": "tiktok", "F11": "tiktokgo", "F12": "tiktokstop",
    "1": "devmode", "2": "restore",
}

_DECK_LAST: dict[str, float] = {}


def _deck_fire(action: str) -> None:
    now = time.time()
    if now - _DECK_LAST.get(action, 0) < 1.0:
        return
    _DECK_LAST[action] = now
    asyncio.ensure_future(_deck_run(action))


async def _deck_run(action: str) -> None:
    """Execute one deck action.

    Stream-control buttons forward to the Command Center (:7477) - the same
    backend DikGun Studio (the desktop app) drives - so a deck press and an app
    click behave identically:
      golive     -> unified GO LIVE (Twitch H + TikTok)
      stop/panic -> stop everything
      prep       -> TikTok pre-live panel with the title
      streammode -> STREAM MODE staging (starts/stages the stack, never closes
                    windows - the old behaviour lived in devmode/restore)
      tiktok     -> TikTok pre-live panel
      tiktokgo   -> TikTok GO LIVE
      tiktokstop -> close the TikTok panel
    """
    import aiohttp
    base = "http://127.0.0.1:7475"
    cc = "http://127.0.0.1:7477"
    try:
        async with aiohttp.ClientSession() as session:
            async def post(url: str, body: dict | None = None, timeout: int = 600) -> None:
                async with session.post(url, json=body or {},
                                        timeout=aiohttp.ClientTimeout(total=timeout)) as r:
                    if r.status >= 400:
                        log.warning("deck %s: %s -> %s", action, url, r.status)

            async def cc_post(path: str, body: dict, timeout: int = 600) -> None:
                await post(cc + path, body, timeout)

            if action == "golive":
                await cc_post("/api/golive", {
                    "obs_scene": "", "tl_scene": "",
                    "twitch": {"h": True, "v": False},
                    "youtube": {"h": False, "v": False},
                    "tiktok": True, "camera": True, "title": "DikGun LIVE",
                })
            elif action == "stop":
                await cc_post("/api/golive/stop-all", {})
            elif action == "panic":
                await cc_post("/api/golive/stop-all", {})
            elif action == "prep":
                await cc_post("/api/tl/golive/prepare", {"title": "DikGun LIVE"})
            elif action == "streammode":
                await cc_post("/api/streammode/start", {"camera": True, "launch": True})
            elif action == "tiktok":
                await cc_post("/api/tl/golive/prepare", {"title": "DikGun LIVE"})
            elif action == "tiktokgo":
                await cc_post("/api/tl/golive/start", {})
            elif action == "tiktokstop":
                await cc_post("/api/tl/golive/close", {})
            elif action == "hint":
                await post(base + "/api/hints/reveal")
            elif action == "mic":
                async with session.get(base + "/api/obs/audio",
                                       timeout=aiohttp.ClientTimeout(total=15)) as r:
                    audio = await r.json()
                if r.status >= 400:
                    log.warning("deck mic: /api/obs/audio -> %s", r.status)
                mic = next((x for x in audio.get("sources", [])
                            if x.get("name") == "Mic/Aux"), None)
                if mic:
                    await post(base + "/api/obs/audio",
                               {"source": "Mic/Aux", "muted": not mic.get("muted")})
            elif action == "dashboard":
                _deck_open_dashboard()
            elif action == "chat":
                _deck_open_browser(base + "/chatroom", "chat")
            elif action in ("devmode", "restore"):
                _deck_run_streamer_mode(action)
    except Exception as exc:  # noqa: BLE001
        log.warning("deck %s failed: %s", action, exc)


def _deck_browser() -> str | None:
    import winreg
    for key, name in ((r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe", "brave.exe"),
                      (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", "chrome.exe"),
                      (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe", "msedge.exe")):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                path, _ = winreg.QueryValueEx(k, "")
                if path and Path(path).is_file():
                    return path
        except OSError:
            continue
    return None


def _deck_open_dashboard() -> None:
    """Open the dashboard: prefer the installed DikGun Studio desktop app (only
    one instance - WebView2 rejects a second with the same data folder), fall
    back to the browser UI served by the Command Center."""
    import os as _os
    import subprocess as _sp
    already = False
    try:
        out = _sp.run(["tasklist", "/FI", "IMAGENAME eq dikgun-studio.exe", "/FO", "CSV"],
                      capture_output=True, text=True, timeout=8, check=True).stdout or ""
        already = "dikgun-studio.exe" in out
    except Exception:  # noqa: BLE001
        already = False
    if already:
        log.info("deck dashboard: DikGun Studio already running")
        return
    repo = Path(__file__).resolve().parent.parent
    candidates = [
        Path(_os.environ.get("LOCALAPPDATA", "")) / "DikGunStudio" / "app" / "dikgun-studio.exe",
        repo / "dikgun-studio" / "src-tauri" / "target" / "release" / "dikgun-studio.exe",
        repo / "dikgun-studio" / "src-tauri" / "target" / "debug" / "dikgun-studio.exe",
    ]
    for exe in candidates:
        if exe.is_file():
            try:
                _sp.Popen([str(exe)], cwd=str(exe.parent),
                          creationflags=_sp.DETACHED_PROCESS | _sp.CREATE_NEW_PROCESS_GROUP)
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("dashboard app launch failed: %s", exc)
    _deck_open_browser("http://127.0.0.1:7477/", "dashboard")


def _deck_open_browser(url: str, name: str) -> None:
    import os as _os
    import subprocess as _sp
    exe = _deck_browser()
    if not exe:
        _os.startfile(url)  # noqa: S606 - local URL, deliberate
        return
    profile = _os.path.join(_os.environ.get("LOCALAPPDATA", ""), "StreamerMode",
                            "browser", name)
    _sp.Popen([exe, f"--user-data-dir={profile}", "--profile-directory=Default",
               f"--app={url}", "--no-first-run", "--no-default-browser-check"],
              creationflags=_sp.DETACHED_PROCESS | _sp.CREATE_NEW_PROCESS_GROUP,
              stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)


def _deck_run_streamer_mode(action: str) -> None:
    import subprocess as _sp
    ps1 = Path(__file__).resolve().parent.parent / "streamer-mode" / "Streamer-Mode.ps1"
    args = ["pwsh", "-NoProfile", "-WindowStyle", "Hidden",
            "-ExecutionPolicy", "Bypass", "-File", str(ps1)]
    if action == "streammode":
        args += ["-Mode", "stream"]
    elif action == "devmode":
        args += ["-Mode", "dev"]
    else:
        args += ["-Restore"]
    # NOT DETACHED_PROCESS: a fully console-less pwsh exits 0 without running the
    # script (verified: detached -> no execution, CREATE_NO_WINDOW -> runs). This
    # is what silently swallowed every STREAM MODE press.
    _sp.Popen(args, creationflags=_sp.CREATE_NO_WINDOW,
              stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)


def _on_input_change(kind: str, name: str, down: bool) -> None:
    # deck hotkey combos: fire on the key-down edge while the three modifiers
    # are held. Modifiers are polled before F-keys/digits, so this sees them
    # first in the same 60 Hz pass.
    if name in _DECK_COMBO:
        _DECK_COMBO[name] = down
    elif down and kind == "key" and name in _DECK_ACTIONS:
        ctrl = _DECK_COMBO["CTRL"]
        shift = _DECK_COMBO["SHIFT"]
        if ctrl and shift:
            # The deck's "Option" flag is ambiguous (Alt? Win?); require only the
            # two modifiers that are certain, and let ALT/WIN be whatever it is.
            loop = _INPUT_LOOP
            if loop is not None:
                loop.call_soon_threadsafe(_deck_fire, _DECK_ACTIONS[name])
        else:
            # near-miss: log exactly which modifiers were held so the deck's
            # actual encoding is visible in the server log
            held = [k for k, v in _DECK_COMBO.items() if v]
            log.info("deck near-miss %s held=%s", name, held or "none")
    loop, queue = _INPUT_LOOP, _INPUT_QUEUE
    if loop is None or queue is None:
        return
    try:
        loop.call_soon_threadsafe(
            queue.put_nowait,
            {"kind": "input", "type": kind, "key": name, "down": down,
             "ts": time.time()},
        )
    except (RuntimeError, asyncio.QueueFull):
        pass          # loop closed or consumer behind; dropping a frame is fine


_TAB_TASK: asyncio.Task | None = None


async def _tab_monitor() -> None:
    """While Tab is held, keep watching for the scoreboard.

    This is the only window where it is on screen. Parsing K/D/A on release (as
    an earlier version did) captured a frame 0.45s after the key came up, by
    which time the scoreboard is gone and the parse silently fails.
    """
    state = _dl()
    name = state.get("player_name") or ""
    for _ in range(14):                      # ~11 seconds of holding Tab
        await asyncio.sleep(0.8)
        path = await grab_game_frame("tabmon", 1920, 1080)
        if not path:
            continue
        kda = None
        if name:
            try:
                kda = await asyncio.to_thread(read_scoreboard, path, name)
            except Exception:  # noqa: BLE001
                kda = None
        # the frame is only needed until it has been read
        try:
            os.remove(path)
        except OSError:
            pass
        if kda and kda.complete:
            if _maybe_new_match(state, kda):
                log.info("new match detected (K/D/A 0/0/0) - per-match stats cleared")
            else:
                state["kills"] = kda.kills
                state["deaths"] = kda.deaths
                state["assists"] = kda.assists
                _apply_deaths(state, kda.deaths)
                log.info("scoreboard parsed: K/D/A %d/%d/%d",
                         kda.kills, kda.deaths, kda.assists)
            save_config(CONFIG)
            await _dl_broadcast()
            return
    log.info("tab monitor finished without a readable scoreboard")


def _apply_life_damage(state: dict, life_value: int) -> None:
    """Track the current life's damage without ever double-counting.

    The panel's "Total Damage" is scoped to your CURRENT LIFE and resets on
    respawn. Two rules keep the session total honest:

      * within a life the value only goes up, so we keep the max -- that
        survives a reset we have not seen yet instead of losing the total
      * the bank happens ONLY when a death is confirmed via the scoreboard,
        so the same life can never be rolled in twice
    """
    state["damage_life"] = max(state.get("damage_life", 0), max(0, int(life_value)))
    state["damage"] = state.get("damage_total", 0) + state["damage_life"]


def _apply_deaths(state: dict, deaths: int) -> None:
    """A confirmed death ends the life: bank it and start the next one at zero."""
    prev = state.get("last_deaths")
    if prev is not None and deaths > prev and state.get("damage_life", 0) > 0:
        state["damage_total"] = state.get("damage_total", 0) + state["damage_life"]
        state["damage_life"] = 0
        state["damage"] = state.get("damage_total", 0)
    state["last_deaths"] = deaths


def _maybe_new_match(state: dict, kda) -> bool:
    """Detect a match boundary from the scoreboard.

    The public API only knows about a match after it ends, and bot matches never
    appear in it at all, so the HUD is the reliable signal: a fresh match always
    shows 0/0/0. Mid-match that cannot legitimately happen once you have any
    kills, deaths or assists, so "back to 0/0/0" means the next game started.
    """
    prev = [int(state.get(k) or 0) for k in ("kills", "deaths", "assists")]
    if any(prev) and kda.complete and (kda.kills, kda.deaths, kda.assists) == (0, 0, 0):
        state.update({
            "kills": 0, "deaths": 0, "assists": 0,
            "damage": 0, "damage_life": 0, "damage_total": 0, "damage_in": 0,
            "last_deaths": 0,
            "items": [],
            "match_started": int(time.time()),
        })
        return True
    return False


async def _capture_scoreboard() -> None:
    """Grab the scoreboard once it has settled, then read the player's K/D/A."""
    await asyncio.sleep(0.45)
    path = await grab_game_frame("scoreboard", 1920, 1080)
    if not path:
        return
    state = _dl()
    name = state.get("player_name") or ""
    if not name:
        return
    try:
        kda = await asyncio.to_thread(read_scoreboard, path, name)
    except Exception:  # noqa: BLE001
        kda = None
    if kda and kda.complete:
        if _maybe_new_match(state, kda):
            log.info("new match detected (K/D/A back to 0/0/0) - per-match stats cleared")
            save_config(CONFIG)
            await _dl_broadcast()
        else:
            state["kills"] = kda.kills
            state["deaths"] = kda.deaths
            state["assists"] = kda.assists
            _apply_deaths(state, kda.deaths)
            save_config(CONFIG)
            await _dl_broadcast()
    # Damage readout removed: the panel's layout changes between modes and
    # could not be read reliably, and it was more trouble than it was worth.
    save_config(CONFIG)
    await _dl_broadcast()


async def _item_watch_loop() -> None:
    """Keep the item tower in sync with the bottom-left grid.

    Purchases are visible in the HUD at all times, so a slow poll is enough and
    avoids competing with the badge watcher for capture bandwidth.
    """
    while True:
        await asyncio.sleep(2.5)
        if int(_dl().get("account_id") or 0) == 0:
            continue
        path = await grab_game_frame("itemwatch", 1920, 1080)
        if not path:
            continue
        try:
            names = await asyncio.to_thread(read_items, path)
        except Exception:  # noqa: BLE001
            names = None
        try:
            os.remove(path)
        except OSError:
            pass
        if names is None:
            continue          # unreadable frame (e.g. shop screen) - keep last known
        state = _dl()
        current = [i.get("name") for i in state.get("items", [])]
        new_names = [d["name"] for d in names]
        if new_names != current:
            # carry the card art through so the tower shows real icons
            state["items"] = [
                {"name": d["name"],
                 "icon": f"/items/{d['file']}" if d.get("file") else None}
                for d in names
            ]
            save_config(CONFIG)
            await _dl_broadcast()
            log.info("items updated: %s", new_names)


async def _capture_janitor() -> None:
    """Delete capture frames after an hour.

    Tab holds produce a PNG every 0.8s, and the badge watcher runs constantly,
    so without this the captures folder grows without bound.
    """
    while True:
        await asyncio.sleep(600)
        try:
            cutoff = time.time() - 3600
            removed = 0
            for f in CAPTURES.glob("*.png"):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    pass
            if removed:
                log.info("capture janitor removed %d old frame(s)", removed)
        except Exception:  # noqa: BLE001
            pass


async def _kill_watch_loop() -> None:
    """Watch for the KILL / ASSIST badge and count each appearance once."""
    last_hit = 0.0
    while True:
        await asyncio.sleep(1.5)
        if int(_dl().get("account_id") or 0) == 0:
            continue
        path = await grab_game_frame("badgewatch", 1280, 720)
        if not path:
            continue
        try:
            kind, score = await asyncio.to_thread(find_badge, path)
        except Exception:  # noqa: BLE001
            kind, score = None, 0.0
        try:
            os.remove(path)          # keep the captures folder from filling up
        except OSError:
            pass
        if kind and (time.time() - last_hit) > 4.0:
            last_hit = time.time()
            state = _dl()
            field = "kills" if kind == "kill" else "assists"
            state[field] = int(state.get(field, 0)) + 1
            save_config(CONFIG)
            await _dl_broadcast()
            log.info("%s badge detected (%.2f) -> %s=%s", kind, score, field, state[field])


async def _input_pump() -> None:
    assert _INPUT_QUEUE is not None
    while True:
        event = await _INPUT_QUEUE.get()
        await HUB.to_overlays("input", event)
        # Tab: on press start passively watching for the damage panel; on
        # release parse the K/D/A scoreboard from one clean frame.
        if event.get("type") == "key" and event.get("key") == "TAB":
            global _TAB_TASK
            if event.get("down"):
                if _TAB_TASK and not _TAB_TASK.done():
                    _TAB_TASK.cancel()
                _TAB_TASK = asyncio.create_task(_tab_monitor())
            else:
                if _TAB_TASK and not _TAB_TASK.done():
                    _TAB_TASK.cancel()
                asyncio.create_task(_capture_scoreboard())
        # F9 = "capture that!" — grab whatever is on screen right now. Handy for
        # one-off frames like an assist badge we do not have a template for yet.
        if (event.get("type") == "key" and event.get("key") == "F9"
                and event.get("down")):
            asyncio.create_task(grab_game_frame("hotkey", 1920, 1080))


YT_CHAT_STATE: dict = {"state": "disabled", "seen": 0, "last_error": None}


async def _yt_chat_loop() -> None:
    """Poll YouTube live chat via Innertube (no OAuth, just the video id).

    Messages are emitted with the same shape as Twitch PRIVMSG, plus
    `source: "youtube"`. There is no logo, colour or branding in the payload:
    by the time it lands in the chat overlay it is plain text, so nothing on
    screen reveals where it came from. Overlays that should stay Twitch-only
    can filter on the `source` field.
    """
    token, seen, wait = None, set(), 8.0
    YT_CHAT_STATE.update(state="starting")
    while True:
        # re-read config every pass so /api/yt-chat/enable takes effect without a
        # server restart (it previously returned once and never came back)
        yt = CONFIG.get("youtube") or {}
        vid = str(yt.get("videoId") or "").strip()
        if not vid or not bool(yt.get("chatEnabled")):
            YT_CHAT_STATE.update(state="disabled" if vid else "no-video-id")
            token = None
            await asyncio.sleep(5.0)
            continue
        try:
            if token is None:
                token = await asyncio.to_thread(yt_chat.fetch_token, vid)
                if not token:
                    YT_CHAT_STATE.update(state="no-chat-on-page")
                    await asyncio.sleep(20.0)
                    continue
            msgs, nxt, status = await asyncio.to_thread(yt_chat.poll, token)
            if status != "ok":
                token = None          # page changed / replay: re-fetch the token
                YT_CHAT_STATE.update(state=status, last_error=status)
                await asyncio.sleep(15.0)
                continue
            for m in msgs:
                if m["id"] in seen:
                    continue
                seen.add(m["id"])
                if len(seen) > 5000:
                    seen = set(list(seen)[-2000:])
                YT_CHAT_STATE.update(state="ok", seen=len(seen), last_error=None)
                await _irc_emit({
                    "kind": "event", "type": "chat", "channel": "chat",
                    "user": m["user"], "message": m["text"],
                    "mod": m["is_mod"],
                    "badge": "MOD" if m["is_mod"] else "",
                    "source": "youtube",
                })
            token = nxt or token
            wait = 8.0
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            YT_CHAT_STATE.update(state=f"error: {exc}"[:80], last_error=str(exc)[:200])
            token = None
            await asyncio.sleep(30.0)
        await asyncio.sleep(wait)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _INPUT_QUEUE, _INPUT_LOOP, _INPUT

    _INPUT_QUEUE = asyncio.Queue(maxsize=512)
    _INPUT_LOOP = asyncio.get_running_loop()
    try:
        _INPUT = InputWatcher(_on_input_change)
        _INPUT.start()
        log.info("input watcher started (polling, no hooks)")
    except Exception as exc:  # noqa: BLE001 - overlay is optional
        log.warning("input watcher unavailable: %s", exc)
        _INPUT = None

    tasks = [asyncio.create_task(OBS.run(), name="obs-client")]
    if IRC:
        tasks.append(asyncio.create_task(IRC.run(), name="twitch-irc"))
    tasks.append(asyncio.create_task(_input_pump(), name="input-pump"))
    tasks.append(asyncio.create_task(_dl_poll_loop(), name="deadlock-poll"))
    tasks.append(asyncio.create_task(_kill_watch_loop(), name="kill-watch"))
    tasks.append(asyncio.create_task(_item_watch_loop(), name="item-watch"))
    tasks.append(asyncio.create_task(_capture_janitor(), name="capture-janitor"))
    tasks.append(asyncio.create_task(AUTOCLIP.run(), name="autoclip"))
    tasks.append(asyncio.create_task(_yt_chat_loop(), name="yt-chat"))
    tasks.append(asyncio.create_task(RAGE.run(HUB), name="rage"))
    tasks.append(asyncio.create_task(_rage_mute_watch(), name="rage-mute"))
    # probe clip durations once in the background; the player works without them
    try:
        clip_lib.start_duration_fill(CLIPS_ROOT, CLIPS_CACHE)
    except Exception:  # noqa: BLE001
        pass
    log.info("overlay server ready on http://127.0.0.1:7475")
    try:
        yield
    finally:
        if _INPUT:
            _INPUT.stop()
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass




# How much context a moment gets. Five seconds of lead-in is roughly one
# engagement's warning; three seconds of tail is enough to see the result without
# sitting through the reload.
PLAY_PAD_BEFORE = 5.0
PLAY_PAD_AFTER = 3.0
# Moments closer together than this play straight through rather than cutting
# away and back, which would feel choppier than leaving the gap in.
PLAY_MERGE_GAP = 30.0


def _play_windows(spans, duration=None, pad_before=PLAY_PAD_BEFORE,
                  pad_after=PLAY_PAD_AFTER, merge_gap=PLAY_MERGE_GAP):
    """Padded, merged play spans from raw [start, end] moment spans.

    Overlapping or near-adjacent spans are joined so the player never cuts out
    of something interesting only to cut back in a second later.
    """
    if not spans:
        return []
    padded = []
    for a, b in spans:
        try:
            a, b = float(a), float(b)
        except (TypeError, ValueError):
            continue
        if b < a:
            a, b = b, a
        x = max(0.0, a - pad_before)
        y = b + pad_after
        if duration:
            y = min(y, float(duration))
        if y - x >= 1.0:
            padded.append([x, y])
    if not padded:
        return []
    padded.sort(key=lambda r: r[0])
    merged = [padded[0]]
    for a, b in padded[1:]:
        if a - merged[-1][1] <= merge_gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [[round(a, 2), round(b, 2)] for a, b in merged]



# --------------------------------------------------------------------- checklists
# Pre-flight and post-flight lists. Deliberately exhaustive: the cost of reading
# a few extra lines is nothing next to going live with the wrong game selected
# or a bank tab on the second monitor.
CHECKLISTS_DEFAULT = {
    "startup": [
        "Dashboard category set - this sets Twitch AND YouTube",
        "Stream title set",
        "Scene collection is DikGun",
        "Horizontal scene matches the game (GAME_*)",
        "Vertical canvas scene matches the game (V_GAME_*)",
        "Game capture shows the game, not a black screen",
        "Camera framing ok - nothing embarrassing behind me",
        "Mic unmuted and levels moving",
        "Desktop/game audio audible in the mixer",
        "Mic is on AUDIO TRACK 1 - a stream only sends one track, so a mic left on track 2 is silent",
        "Recording tracks: game=1, mic=2, overlays=3 (local split only - this does NOT affect the stream)",
        "Streamer.bot running (alerts will not fire without it)",
        "Chat overlay connected and scrolling",
        "Clip player has content (Starting Soon shows footage)",
        "Windows Focus Assist / Do Not Disturb on",
        "Discord set to Do Not Disturb, DMs hidden from capture",
        "Phone silenced",
        "Closed: bank, email, personal tabs, private Discord channels",
        "Second monitor checked for anything that would show on stream",
        "Twitch output armed",
        "YouTube horizontal output armed",
        "YouTube vertical second stream key set (Encoder mode)",
        "Follower/sub goal values current",
        "BRB and Ending scenes ready",
    ],
    "shutdown": [
        "Switched to SHOW_Ending BEFORE stopping (so the VOD has an outro)",
        "Stopped the stream on Twitch",
        "Stopped the YouTube horizontal output",
        "Stopped the YouTube vertical output",
        "Stopped recording",
        "Mic muted",
        "Camera off",
        "Game closed",
        "Streamer.bot: no actions left running",
        "OBS closed gracefully (do not kill it - leaves a crash sentinel)",
        "Stream Deck / Stream Dock closed",
        "Ran restore to un-tile windows",
        "Checked the VOD is processing on Twitch",
        "Saved/exported any clips worth keeping",
        "Dashboard reset: title back to default",
        "Deadlock state cleared (K/D/A, items) ready for next session",
        "No private windows left open during the stream",
        "Deleting any accidental personal info captured on screen",
    ],
}


def _checklists() -> dict:
    """Ensure the checklist state exists and is well formed."""
    lists = CONFIG.setdefault("checklists", {})
    for key, defaults in CHECKLISTS_DEFAULT.items():
        current = lists.get(key)
        if not isinstance(current, list) or not current:
            lists[key] = [{"id": f"{key}-{i}", "text": t, "done": False}
                          for i, t in enumerate(defaults)]
            continue
        # keep stored "done" flags, but adopt any new default items
        have = {item.get("text") for item in current if isinstance(item, dict)}
        for i, t in enumerate(defaults):
            if t not in have:
                current.append({"id": f"{key}-new-{i}", "text": t, "done": False})
    return lists


app = FastAPI(title="DikGun overlays", lifespan=lifespan)

# Item card art for the tower, served straight from the web root.
_ITEMS_DIR = PUBLIC / "items"
_ITEMS_DIR.mkdir(parents=True, exist_ok=True)
from fastapi.staticfiles import StaticFiles  # noqa: E402

app.mount("/items", StaticFiles(directory=str(_ITEMS_DIR)), name="items")

# Clip library. OBS DVR recordings live in per-game folders; StaticFiles serves
# them with HTTP range support, which is what <video> needs to seek.
import clips as clip_lib  # noqa: E402

# Several folders hold recordings. Each gets its own mount so a clip's `rel`
# stays relative to its own root, and the player builds /<mount>/<rel>.
_CLIP_CANDIDATES = [
    ("videos", Path(os.environ.get("DIKGUN_CLIPS", r"C:\Users\JR\Videos"))),
    ("videosq", Path(os.environ.get("DIKGUN_CLIPS_Q", r"Q:\Game Clips"))),
]
CLIP_MOUNTS: list[tuple[str, Path]] = []
for _label, _path in _CLIP_CANDIDATES:
    if _path.is_dir():
        app.mount(f"/{_label}", StaticFiles(directory=str(_path)), name=f"mount-{_label}")
        CLIP_MOUNTS.append((_label, _path))
CLIPS_ROOT = CLIP_MOUNTS[0][1] if CLIP_MOUNTS else _CLIP_CANDIDATES[0][1]
CLIPS_CACHE = Path(__file__).with_name("clips_cache.json")

# Shared scene stylesheet/script. The /overlay/{name} route appends ".html", so
# asset files cannot live under /overlay and need their own mount.
_ASSETS_DIR = PUBLIC / "assets"
_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
# NO_STORE_MIDDLEWARE: browser sources (OBS, TikTok) cache aggressively and a
# stale overlay asset is indistinguishable from a broken overlay. Overlay pages
# and assets are tiny, so serve them uncached.
@app.middleware("http")
async def _no_store_overlays(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith(("/assets/", "/overlay/", "/o/")):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="assets")

# Synthesised Super Saiyan sfx (generated by tools/make_rage_sfx.py).
_SFX_DIR = PUBLIC / "sfx"
_SFX_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/sfx", StaticFiles(directory=str(_SFX_DIR)), name="sfx")


# --------------------------------------------------------------------------- models
class EventIn(BaseModel):
    type: str = "test"
    user: str = "TestViewer"
    amount: str | int | float | None = None
    message: str = ""
    channel: str | None = None


class ConfigIn(BaseModel):
    config: dict


class SceneIn(BaseModel):
    name: str


class ActionIn(BaseModel):
    action: str = Field(pattern="^(start|stop|toggle)$")


class VisibilityIn(BaseModel):
    scene: str
    source: str
    visible: bool


# ------------------------------------------------------------------------- REST api
class RageTriggerIn(BaseModel):
    action: str = Field(pattern="^(ss|z|ss2|charge|reset|revert|peak)$")


class RageConfigIn(BaseModel):
    mic: str | None = None
    floor_db: float | None = None
    full_db: float | None = None
    rise: float | None = None
    decay: float | None = None


class RageSimIn(BaseModel):
    db: float = -6.0
    seconds: float = 2.0


async def _rage_mute_watch() -> None:
    """Poll the picked mic's mute state so the dashboard can warn about it."""
    while True:
        try:
            if OBS.connected:
                r = await OBS.request("GetInputMute", {"inputName": RAGE.mic})
                RAGE.muted = bool(r.get("inputMuted"))
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(5.0)


async def _rage_simulate(db: float, seconds: float) -> None:
    end = time.time() + max(0.2, min(20.0, seconds))
    while time.time() < end:
        RAGE.feed({"inputs": [{"inputName": RAGE.mic, "inputVolumeDb": float(db),
                               "inputLevelsMul": [[1.0, 1.0]]}]})
        await asyncio.sleep(0.033)


async def _all_clips() -> list[dict]:
    """Index every mounted clip folder and tag each clip with its mount."""
    out: list[dict] = []
    for label, path in CLIP_MOUNTS:
        try:
            found = await asyncio.to_thread(clip_lib.scan, path, CLIPS_CACHE)
        except Exception:  # noqa: BLE001
            found = []
        for c in found:
            c = dict(c)
            c["mount"] = label
            c["rel"] = c["rel"].replace("\\", "/")
            out.append(c)
    return out


async def _dispatch(etype: str, user: str, amount, message: str, channel: str | None) -> dict:
    """Shared event fan-out used by both the POST and GET entry points."""
    channel = channel or ("chat" if etype == "chat" else "alerts")

    # Guard: if a caller's variable substitution failed, the literal placeholder
    # (e.g. "%user%") arrives intact. Never put that on stream.
    if not user or "%" in user:
        log.warning("unresolved placeholder in user field: %r", user)
        user = "Someone"

    event = {
        "kind": "event",
        "id": f"{int(time.time() * 1000)}",
        "type": etype,
        "user": user or "unknown",
        "amount": amount,
        "message": message or "",
        "ts": time.time(),
    }
    delivered = await HUB.to_overlays(channel, event)
    await HUB.to_controls({**event, "delivered": delivered})
    return {"ok": True, "channel": channel, "delivered": delivered, "event": event}


# ------------------------------------------------------------------------ OBS proxy
# ---------------------------------------------------------------------- admin API
class StreamInfoIn(BaseModel):
    title: str | None = None
    game: str | None = None
    # everything below is editable from the dashboard too, so one save updates
    # the scene (topic card), the platform metadata and the TikTok title at once
    topic_text: str | None = None
    topic_label: str | None = None
    tiktok_title: str | None = None
    tags: list[str] | None = None


class AudioSetIn(BaseModel):
    source: str
    volume_db: float | None = None
    muted: bool | None = None


class TopicIn(BaseModel):
    text: str = ""
    label: str = "Now Playing"


STREAMERBOT_HTTP = "http://127.0.0.1:7474"
STREAMERBOT_ACTION = "Set Stream Info"


def _sb_reachable() -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 7474), timeout=0.6):
            return True
    except OSError:
        return False


def _post_json_sync(url: str, payload: dict, timeout: float = 4.0) -> tuple[bool, str]:
    import urllib.request
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, str(resp.status)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


# ------------------------------------------------------- homogenised go-live (relay)
# TikTok receives OBS's rendered canvases through the local relay. That means a
# go-live has three more preconditions than it used to: the relay must be up, the
# read-only shim + tunnel must be up (the overlays and the feed player are served
# through them), and LIVE Studio's source URLs must point at the current tunnel.
TIKTOK_DIR = Path(__file__).resolve().parent.parent / "tiktok"
MEDIAMTX_DIR = TIKTOK_DIR / "tools" / "mediamtx"
MEDIAMTX_EXE = MEDIAMTX_DIR / "mediamtx.exe"


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=0.6):
            return True
    except OSError:
        return False


def _ensure_relay() -> dict:
    """Make sure the RTMP/WebRTC relay is running (it is what feeds LIVE Studio)."""
    if _port_open(1935):
        return {"ok": True, "already": True}
    if not MEDIAMTX_EXE.is_file():
        return {"ok": False, "error": f"relay binary missing: {MEDIAMTX_EXE}"}
    try:
        subprocess.Popen(
            [str(MEDIAMTX_EXE)], cwd=str(MEDIAMTX_DIR),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}
    deadline = time.time() + 12
    while time.time() < deadline:
        if _port_open(1935):
            return {"ok": True, "started": True}
        time.sleep(0.4)
    return {"ok": False, "error": "relay did not open :1935"}


def _ensure_tiktok_pipeline(repoint: bool = True) -> dict:
    """Bring up shim + tunnel, then repoint LIVE Studio's sources at it."""
    out: dict = {"steps": []}
    prep = TIKTOK_DIR / "start-tiktok-overlays.ps1"
    if not _port_open(7480):
        if not prep.is_file():
            out["steps"].append(f"missing {prep}")
            return out
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(prep)],
                cwd=str(TIKTOK_DIR), capture_output=True, text=True, timeout=240,
            )
            out["steps"].append(f"overlay prep rc={r.returncode}")
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", (r.stdout or "") + (r.stderr or ""))
            if m:
                out["tunnel"] = m.group(0)
        except Exception as exc:  # noqa: BLE001
            out["steps"].append(f"overlay prep failed: {str(exc)[:160]}")
    else:
        out["steps"].append("shim already listening on :7480")

    if repoint:
        feeds = TIKTOK_DIR / "livestudio_feed.py"
        py = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python312" / "python.exe"
        if feeds.is_file():
            try:
                r2 = subprocess.run(
                    [str(py) if py.is_file() else "python", "livestudio_feed.py"],
                    cwd=str(TIKTOK_DIR), capture_output=True, text=True, timeout=180,
                )
                out["steps"].append(f"feed repoint rc={r2.returncode}")
                out["feed_out"] = (r2.stdout or "")[-600:]
            except Exception as exc:  # noqa: BLE001
                out["steps"].append(f"feed repoint failed: {str(exc)[:160]}")
    return out


class LiveIn(BaseModel):
    action: str = "start"          # start | stop
    dryRun: bool = False
    prep: bool = True              # bring up relay + shim/tunnel and repoint feeds
    tiktok: bool = False           # also arm the TikTok pre-live panel


class HintRevealIn(BaseModel):
    id: str | None = None


class PollIn(BaseModel):
    question: str
    options: list[str]


class ChatSimIn(BaseModel):
    user: str = "TestViewer"
    message: str
    mod: bool = False


# --------------------------------------------------------------- tiktok (live studio)
# TikTok goes out through TikTok LIVE Studio (its own encoder), not through OBS:
# the app is driven over CDP by the scripts in <repo>/tiktok, and the
# overlays reach it as Link sources fed by the read-only shim + tunnel.
import subprocess as _sp

TIKTOK_DIR = Path(__file__).resolve().parent.parent / "tiktok"
TIKTOK_PY = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python312" / "python.exe"


def _tiktok_run(args: list[str], timeout: int = 180) -> dict:
    """Run one of the live-studio helper scripts and return its output."""
    if not TIKTOK_DIR.is_dir():
        return {"ok": False, "error": f"helper dir missing: {TIKTOK_DIR}"}
    py = str(TIKTOK_PY) if TIKTOK_PY.is_file() else "python"
    try:
        r = _sp.run([py, *args], cwd=str(TIKTOK_DIR), capture_output=True,
                    text=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}
    return {"ok": r.returncode == 0, "returncode": r.returncode,
            "stdout": (r.stdout or "")[-4000:], "stderr": (r.stderr or "")[-2000:]}


# ------------------------------------------------------------------ deadlock panel
# A presentation layer only. Nothing here reads the game: no memory access, no
# injection, no screen sampling. Values arrive from the dashboard or a local
# caller and are pushed to the overlay.
MAX_ITEMS = 12


def _dl() -> dict:
    state = CONFIG.setdefault("deadlock", {})
    for field in ("boon", "souls", "spirit", "gun", "vitality",
                  "kills", "assists", "damage", "damage_total", "damage_life",
                  "damage_in"):
        state.setdefault(field, 0)
    state.setdefault("items", [])
    state.setdefault("player_name", "")
    state.setdefault("match_started", 0)
    return state


async def _fanout_config() -> None:
    """Push the current config to every connected overlay.

    Scenes show the live game/category, so a change made on the dashboard has to
    reach already-open browser sources -- otherwise a scene keeps showing the
    game it was loaded with until OBS refreshes it.
    """
    async with HUB._lock:
        channels = list(HUB.overlays.keys())
    for ch in channels:
        try:
            await HUB.to_overlays(ch, {"kind": "config", "config": _redact_config(CONFIG)})
        except Exception:  # noqa: BLE001
            pass


async def _dl_broadcast() -> None:
    await HUB.to_overlays("deadlock", {"kind": "deadlock", "state": _dl(), "ts": time.time()})


class DeadlockStatsIn(BaseModel):
    boon: int | None = None
    souls: int | None = None
    spirit: int | None = None
    gun: int | None = None
    vitality: int | None = None
    kills: int | None = None
    assists: int | None = None
    damage: int | None = None


class DeadlockIncrementIn(BaseModel):
    field: str
    by: int = 1


class DeadlockItemIn(BaseModel):
    name: str
    icon: str | None = None


# --- session win/loss via the public Deadlock API -------------------------
# The game exposes nothing locally, so this uses deadlock-api.com's match
# history. It is a read of PUBLIC match records -- no memory, no injection,
# no screen sampling. Win is encoded as match_result == player_team (verified
# against player_match_outcome across 732 matches).
DEADLOCK_API = "https://api.deadlock-api.com"


def _fetch_match_history(account_id: int) -> list[dict]:
    import urllib.request

    req = urllib.request.Request(
        f"{DEADLOCK_API}/v1/players/{account_id}/match-history",
        headers={"User-Agent": "dikgun-overlay/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode())


def _fetch_steam_profile(account_id: int) -> dict | None:
    """Persona name from the Deadlock API (no Steam Web API key needed)."""
    import urllib.request

    req = urllib.request.Request(
        f"{DEADLOCK_API}/v1/players/steam?account_ids={account_id}",
        headers={"User-Agent": "dikgun-overlay/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode())
    return data[0] if isinstance(data, list) and data else None


def _tally_session(history: list[dict], session_start: float) -> dict:
    wins = losses = 0
    last = None
    for m in sorted(history, key=lambda x: x.get("start_time", 0)):
        if float(m.get("start_time") or 0) < session_start:
            continue
        won = m.get("match_result") == m.get("player_team")
        if won:
            wins += 1
        else:
            losses += 1
        last = {
            "match_id": m.get("match_id"),
            "won": won,
            "kills": m.get("player_kills"),
            "deaths": m.get("player_deaths"),
            "assists": m.get("player_assists"),
            "start_time": m.get("start_time"),
        }
    return {"wins": wins, "losses": losses, "last_result": last}


async def dl_sync() -> dict:
    state = _dl()
    account_id = int(state.get("account_id") or 0)
    if not account_id:
        return {"ok": False, "error": "no account_id set"}
    try:
        history = await asyncio.to_thread(_fetch_match_history, account_id)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}

    # The scoreboard shows the Steam persona name, so resolve it from the API
    # rather than making anyone type it in.
    if not state.get("player_name"):
        try:
            profile = await asyncio.to_thread(_fetch_steam_profile, account_id)
            if profile and profile.get("personaname"):
                state["player_name"] = profile["personaname"]
        except Exception:  # noqa: BLE001
            pass

    start = float(state.get("session_start") or 0)
    tally = _tally_session(history, start)
    state.update(tally)
    save_config(CONFIG)
    await _dl_broadcast()
    return {"ok": True, "state": state, "matches_total": len(history)}


class DeadlockSyncIn(BaseModel):
    account_id: int | None = None
    reset_session: bool = False


async def _dl_poll_loop() -> None:
    """Refresh session win/loss in the background; match history only changes
    when a game ends, so a slow poll is plenty."""
    await asyncio.sleep(8)
    while True:
        try:
            if int(_dl().get("account_id") or 0):
                await dl_sync()
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(120)


# ------------------------------------------------------------------ overlay clear
class ClearIn(BaseModel):
    channel: str = "all"          # chat | topic | alerts | all


# ------------------------------------------------------------------ input overlay
class InputSimIn(BaseModel):
    key: str
    down: bool = True


# --------------------------------------------------------------- twitch catalog
# Twitch's own web GQL endpoint. Needs no user token and no app registration, so
# the dashboard can search categories with zero setup -- unlike Helix, which
# would require a client id/secret and an app access token.
# Trade-off: unofficial. If Twitch reshapes the schema, only this query changes.
_GQL_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
_GQL_URL = "https://gql.twitch.tv/gql"
_CATEGORY_QUERY = """
query SearchCategories($query: String!) {
  searchFor(userQuery: $query, platform: "web", target: null) {
    games { edges { item { ... on Game { id name displayName boxArtURL } } } }
  }
}
"""


def _category_search_sync(query: str, limit: int = 12) -> list[dict]:
    import urllib.request

    payload = json.dumps({
        "operationName": "SearchCategories",
        "variables": {"query": query},
        "query": _CATEGORY_QUERY,
    }).encode()
    req = urllib.request.Request(
        _GQL_URL, data=payload, method="POST",
        headers={"Content-Type": "application/json", "Client-ID": _GQL_CLIENT_ID,
                 "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())

    edges = (((data.get("data") or {}).get("searchFor") or {}).get("games") or {}).get("edges") or []
    out: list[dict] = []
    for edge in edges[:limit]:
        item = (edge or {}).get("item") or {}
        if not item.get("displayName"):
            continue
        art = (item.get("boxArtURL") or "")
        art = art.replace("{width}", "72").replace("{height}", "96")
        out.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "display": item.get("displayName"),
            "boxArt": art,
        })
    return out


# ------------------------------------------------------------------- viewers
_VIEWERS_QUERY = """
query($login:String!) {
  user(login: $login) {
    displayName
    stream { viewersCount game { name } }
  }
}
"""


def _twitch_viewers_sync(login: str) -> dict:
    """Live viewer count straight from Twitch's public GraphQL.

    No OAuth: this is the same unauthenticated endpoint the category search uses,
    and it is what the web player itself calls.
    """
    import urllib.request

    payload = json.dumps({
        "query": _VIEWERS_QUERY,
        "variables": {"login": login},
    }).encode()
    req = urllib.request.Request(
        _GQL_URL, data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "Client-ID": _GQL_CLIENT_ID,
                 "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
    user = ((data.get("data") or {}).get("user") or {})
    stream = user.get("stream") or {}
    if not stream:
        return {"live": False, "viewers": 0, "game": None}
    return {
        "live": True,
        "viewers": stream.get("viewersCount"),
        "game": ((stream.get("game") or {}).get("name")),
    }


def _youtube_viewers_sync(video_id: str, api_key: str) -> dict:
    """Concurrent viewers for a YouTube live video.

    Needs `youtube.videoId` and `viewers.youtubeApiKey` in the config. Without
    them there is no unauthenticated way to read this - the public page does not
    include the numbers for an unlisted live stream.
    """
    import urllib.parse
    import urllib.request

    params = urllib.parse.urlencode({
        "part": "liveStreamingDetails,snippet",
        "id": video_id,
        "key": api_key,
    })
    url = f"https://www.googleapis.com/youtube/v3/videos?{params}"
    with urllib.request.urlopen(url, timeout=10) as resp:
        data = json.loads(resp.read().decode())

    items = data.get("items") or []
    if not items:
        return {"live": False, "viewers": 0, "title": None}
    details = items[0].get("liveStreamingDetails") or {}
    viewers = details.get("concurrentViewers")
    return {
        "live": viewers is not None,
        "viewers": int(viewers) if viewers is not None else None,
        "title": (items[0].get("snippet") or {}).get("title"),
    }


# ------------------------------------------------------------------------ websocket
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    role = ws.query_params.get("role", "control")
    ch = ws.query_params.get("ch", "alerts")

    if role == "overlay":
        await HUB.add_overlay(ch, ws)
        log.info("overlay connected: %s", ch)
        try:
            await ws.send_json({"kind": "config", "config": _redact_config(CONFIG)})
            if ch == "rage":
                await ws.send_json({"kind": "rage", "state": RAGE.snapshot(), "events": []})
            while True:
                # overlays can send acks/pings; we mostly ignore them
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001
            pass
        finally:
            await HUB.drop_overlay(ch, ws)
            log.info("overlay disconnected: %s", ch)
        return

    await HUB.add_control(ws)
    log.info("dashboard connected")
    try:
        await ws.send_json({"kind": "hello", "config": CONFIG, "obs": {"connected": OBS.connected}})
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if msg.get("kind") == "ping":
                await ws.send_json({"kind": "pong", "ts": time.time()})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        pass
    finally:
        await HUB.drop_control(ws)
        log.info("dashboard disconnected")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=7475, log_level="info")

# ------------------------------------------------------------------- routers
# Domain routers live in routers/ and inject this module's namespace, so the
# moved handlers keep working unchanged. server.py itself keeps the hub,
# lifespan, OBS proxy, TikTok orchestration and the live/tiktok/rage/deadlock
# routes (their split is a follow-up pass with the same pattern).
from routers import pages, control, obs, stream  # noqa: E402

app.include_router(pages.router)
app.include_router(control.router)
app.include_router(obs.router)
app.include_router(stream.router)
