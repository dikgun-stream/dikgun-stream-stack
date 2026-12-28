#!/usr/bin/env python3
"""Squad Stream Wall - one-button Discord stream wall for squad play.

What it does when you press the deck button (or run `wall`):
  1. If you are not streaming, starts Go Live on the running game (Tarkov by
     default) in your current voice channel.
  2. Opens Discord's call popout window and puts it in GRID layout, or (tiles
     mode) opens one popout per streaming friend.
  3. Hides your own tile and non-video participants, mutes the stream audio of
     everything it displays (voice chat stays audible), and tiles the window(s)
     on the configured monitor.
  4. `watch` keeps re-applying all of the above while people join, leave, start
     or stop streaming.

Everything is driven through Chrome DevTools Protocol against the running
Discord client, using Discord's own Flux actions/stores. Those are discovered at
runtime from stable action strings, so this keeps working when Discord ships a
new bundle (as long as the action names do not change).

Requires Discord to be running with --remote-debugging-port; see
launch-discord-debug.ps1 / install-autostart.ps1.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

import cdp

APP_DIR = Path(os.environ["LOCALAPPDATA"]) / "SquadStream"
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "squad.log"
STOP_FLAG = APP_DIR / "stop"

DEFAULT_CONFIG = {
    "mode": "call",              # "call" = one call popout in grid; "tiles" = one popout per stream
    "monitor": "auto",           # "auto" | "primary" | 1-based index
    "start_stream": True,        # start Go Live on the game if not already streaming
    "game_match": "EscapeFromTarkov|Escape from Tarkov|EFT|Tarkov",
    "mute_streams": True,        # stream audio muted, voice untouched
    "hide_self": True,
    "hide_non_video": True,
    "grid_layout": True,
    "watch_interval": 5.0,
    "popout_width": 0,           # 0 = fill the monitor work area
    "popout_height": 0,
}


# --------------------------------------------------------------------- logging
def log(msg: str) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  {msg}"
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass  # pythonw has no stdout


def load_config(path: Path | None = None) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    p = path or CONFIG_PATH
    if p.exists():
        try:
            cfg.update(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            log(f"config: ignoring unreadable {p}: {exc}")
    return cfg


# -------------------------------------------------------------------- monitors
def _dpi_aware() -> None:
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", wintypes.DWORD)]


def monitors() -> list[dict]:
    _dpi_aware()
    user32 = ctypes.windll.user32
    out: list[dict] = []

    def _cb(hmon, hdc, lprc, data):
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            out.append({
                "rect": (mi.rcMonitor.left, mi.rcMonitor.top,
                         mi.rcMonitor.right - mi.rcMonitor.left,
                         mi.rcMonitor.bottom - mi.rcMonitor.top),
                "work": (mi.rcWork.left, mi.rcWork.top,
                         mi.rcWork.right - mi.rcWork.left, mi.rcWork.bottom - mi.rcWork.top),
                "primary": bool(mi.dwFlags & 1),
            })
        return True

    proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.POINTER(_RECT), ctypes.c_void_p)
    user32.EnumDisplayMonitors(0, 0, proto(_cb), 0)
    out.sort(key=lambda m: (m["rect"][0], m["rect"][1]))
    for i, m in enumerate(out, 1):
        m["index"] = i
    return out


def pick_monitor(cfg: dict) -> dict:
    mons = monitors()
    if not mons:
        raise RuntimeError("no monitors found")
    sel = cfg.get("monitor", "auto")
    if sel == "primary":
        return next((m for m in mons if m["primary"]), mons[0])
    if sel == "auto":
        # After the Dec-27 cable swap the streams wall lives on the HP P204
        # (1600x900 - the smallest non-primary screen, the "streaming screen").
        # The Hisense (largest non-primary) is the leftover screen where
        # Discord goes when the SQUAD wall opens.
        non_primary = [m for m in mons if not m["primary"]] or mons
        return min(non_primary, key=lambda m: m["work"][2] * m["work"][3])
    try:
        idx = int(sel)
        return next(m for m in mons if m["index"] == idx)
    except (ValueError, StopIteration):
        log(f"monitor {sel!r} not found; using auto")
        return pick_monitor({**cfg, "monitor": "auto"})


# --------------------------------------------------------------- the JS agent
# Injected once into the main Discord renderer. Everything it needs is
# discovered from the live webpack runtime; action types / store names are the
# stable anchors (module ids are not).
BOOTSTRAP_JS = r"""
(() => {
  const V = 6;
  const old = window.__SQUAD__;
  if (old && old.version === V) return {ok: true, reused: true};
  let req = null;
  try {
    webpackChunkdiscord_app.push([[Symbol('squad')], {}, (r) => { req = r; }]);
    webpackChunkdiscord_app.pop();
  } catch (e) {
    window.__SQUAD__ = {version: V, error: 'webpack capture failed: ' + String(e)};
    return {ok: false, error: String(e)};
  }
  if (!req || !req.m) {
    window.__SQUAD__ = {version: V, error: 'no webpack runtime'};
    return {ok: false, error: 'no webpack runtime'};
  }

  const S = {version: V, req: req};
  window.__SQUAD__ = S;

  const src = (id) => { try { return String(req.m[id]); } catch (e) { return ''; } };
  const ids = () => Object.keys(req.m || {});
  S.instantiate = (id) => {
    try { const m = {exports: {}}; req.m[id](m, m.exports, req); return m.exports; } catch (e) { return null; }
  };
  const idsWith = (needles) => {
    const out = [];
    for (const id of ids()) {
      const s = src(id);
      if (!s) continue;
      let ok = true;
      for (const n of needles) { if (!s.includes(n)) { ok = false; break; } }
      if (ok) out.push(id);
    }
    return out;
  };
  const deepFind = (root, pred, depth) => {
    const seen = new Set();
    const walk = (v, d) => {
      if (v === null || v === undefined) return null;
      const t = typeof v;
      if (t !== 'object' && t !== 'function') return null;
      if (seen.has(v) || d < 0) return null;
      seen.add(v);
      try { if (pred(v)) return v; } catch (e) { }
      if (d === 0) return null;
      let keys = [];
      try { keys = Object.keys(v); } catch (e) { return null; }
      for (const k of keys) {
        let child;
        try { child = v[k]; } catch (e) { continue; }
        const r = walk(child, d - 1);
        if (r) return r;
      }
      return null;
    };
    return walk(root, depth);
  };
  const byMethod = (method) => {
    for (const id of idsWith([method])) {
      const e = S.instantiate(id);
      const obj = deepFind(e, (v) => typeof v[method] === 'function', 2);
      if (obj) return obj;
    }
    return null;
  };
  const byDisplayName = (name, method) => {
    for (const id of idsWith(['displayName="' + name + '"'])) {
      const e = S.instantiate(id);
      const obj = deepFind(e, (v) => typeof v[method] === 'function', 2);
      if (obj) return obj;
    }
    return null;
  };
  const fnBySource = (needles) => {
    for (const id of idsWith(needles)) {
      const e = S.instantiate(id);
      if (!e) continue;
      let vals = [];
      try { vals = Object.values(e); } catch (e2) { continue; }
      for (const v of vals) {
        if (typeof v !== 'function') continue;
        let s = '';
        try { s = String(v); } catch (e3) { continue; }
        if (needles.every(n => s.includes(n))) return v;
      }
    }
    return null;
  };

  let R = null;
  S.resolve = (refresh) => {
    if (R && !refresh) return R;
    R = {
      meStore: byDisplayName('UserStore', 'getCurrentUser') || byMethod('getCurrentUser'),
      selectedStore: byDisplayName('SelectedChannelStore', 'getVoiceChannelId') || byMethod('getVoiceChannelId'),
      voiceStore: byDisplayName('VoiceStateStore', 'getVoiceStatesForChannel') || byMethod('getVoiceStatesForChannel'),
      channelStore: byDisplayName('ChannelStore', 'getChannel') || byMethod('getChannel'),
      streamStore: byDisplayName('VideoStreamStore', 'getStreamForUser') || byMethod('getStreamForUser'),
      gameStore: byMethod('getRunningGames'),
      popoutApi: null,
      streamStart: fnBySource(['"STREAM_START"', 'streamType:']),
      volumeAction: fnBySource(['"AUDIO_SET_LOCAL_VOLUME"', 'volume:']),
      layoutAction: fnBySource(['"CHANNEL_RTC_UPDATE_LAYOUT"', 'layout:']),
      contextEnum: null,
    };
    // popout API: module exposing POPOUT_WINDOW_CLOSE and the call-popout action
    for (const id of idsWith(['CHANNEL_CALL_POPOUT_WINDOW_OPEN', 'POPOUT_WINDOW_CLOSE'])) {
      const e = S.instantiate(id);
      if (!e) continue;
      const api = deepFind(e, (v) => typeof v.close === 'function', 1);
      if (!api) continue;
      const fns = {};
      for (const [k, v] of Object.entries(api)) {
        if (typeof v !== 'function') continue;
        let s = '';
        try { s = String(v); } catch (e2) { continue; }
        if (s.includes('CHANNEL_CALL_POPOUT_WINDOW_OPEN')) fns.openCall = v;
        if (s.includes('CALL_TILE_POPOUT_WINDOW_OPEN')) fns.openTile = v;
        if (s.includes('POPOUT_WINDOW_CLOSE')) fns.close = v;
        if (s.includes('POPOUT_WINDOW_SET_ALWAYS_ON_TOP')) fns.alwaysOnTop = v;
      }
      if (fns.close) { fns.raw = api; R.popoutApi = fns; break; }
    }
    // audio context enum {DEFAULT, STREAM}
    for (const id of idsWith(['STREAM', 'DEFAULT'])) {
      const s = src(id);
      if (!s || s.length > 40000) continue;
      const e = S.instantiate(id);
      const en = deepFind(e, (v) => v && typeof v === 'object' &&
        'DEFAULT' in v && 'STREAM' in v &&
        typeof v.DEFAULT !== 'object' && typeof v.STREAM !== 'object', 2);
      if (en && en.DEFAULT !== en.STREAM) { R.contextEnum = en; break; }
    }
    return R;
  };

  S.missing = () => {
    const r = S.resolve(true);
    const miss = [];
    for (const k of ['meStore', 'selectedStore', 'voiceStore', 'channelStore', 'streamStore']) {
      if (!r[k]) miss.push(k);
    }
    if (!r.popoutApi) miss.push('popoutApi');
    if (!r.streamStart) miss.push('streamStart');
    if (!r.volumeAction) miss.push('volumeAction');
    if (!r.layoutAction) miss.push('layoutAction');
    if (!r.contextEnum) miss.push('contextEnum');
    return miss;
  };

  S.state = () => {
    const r = S.resolve();
    const out = {ok: true, missing: S.missing(), me: null, voiceChannelId: null,
                 channel: null, participants: [], selfStreaming: false, games: []};
    const me = r.meStore ? r.meStore.getCurrentUser() : null;
    if (me) out.me = {id: me.id, username: me.username};
    let vc = null;
    try { vc = r.selectedStore ? (r.selectedStore.getVoiceChannelId() || null) : null; } catch (e) { }
    out.voiceChannelId = vc;
    let guildId = null;
    if (vc && r.channelStore) {
      try {
        const ch = r.channelStore.getChannel(vc);
        if (ch) { out.channel = {id: ch.id, guildId: ch.guild_id || null, type: ch.type, name: ch.name}; guildId = ch.guild_id || null; }
      } catch (e) { }
    }
    if (vc && r.voiceStore) {
      try {
        const vs = r.voiceStore.getVoiceStatesForChannel(vc) || {};
        const vals = Object.values(vs);
        for (const v of vals) {
          if (!v || v.userId === undefined) continue;
          let stream = null;
          if (r.streamStore && guildId !== null) {
            try { stream = r.streamStore.getStreamForUser(v.userId, guildId); } catch (e) { }
          }
          const isSelf = me && v.userId === me.id;
          out.participants.push({userId: v.userId, streaming: !!(v.self_stream || stream),
                                 self: !!isSelf});
          if (isSelf && (v.self_stream || stream)) out.selfStreaming = true;
        }
      } catch (e) { out.stateError = String(e); }
    }
    if (r.gameStore) {
      try {
        out.games = (r.gameStore.getRunningGames() || []).map(g => ({
          name: g.name, pid: g.pid, exeName: g.exeName, id: g.id,
        })).filter(g => g.pid !== undefined);
      } catch (e) { }
    }
    return out;
  };

  S.startStream = (gameRegex) => {
    const r = S.resolve();
    const st = S.state();
    if (st.selfStreaming) return {ok: true, already: true};
    if (!st.voiceChannelId || !st.channel) return {ok: false, error: 'not in a voice channel'};
    if (!r.streamStart) return {ok: false, error: 'STREAM_START action not loaded'};
    const re = new RegExp(gameRegex, 'i');
    const games = st.games || [];
    const game = games.find(g => re.test(g.name || '') || re.test(g.exeName || '') || re.test(String(g.id || '')));
    if (!game) {
      return {ok: false, error: 'game not detected by Discord yet',
              games: games.map(g => g.name).slice(0, 25)};
    }
    try {
      r.streamStart(st.channel.guildId, st.voiceChannelId, {pid: game.pid, sound: true});
      return {ok: true, started: true, game: {name: game.name, pid: game.pid}};
    } catch (e) { return {ok: false, error: 'dispatch failed: ' + String(e)}; }
  };

  S.openCallPopout = (channelId, guildId) => {
    const r = S.resolve(true);
    if (r.popoutApi && r.popoutApi.openCall) {
      try { r.popoutApi.openCall({id: channelId, type: 2, guild_id: guildId}); return {ok: true, via: 'action'}; }
      catch (e) { return {ok: false, error: String(e)}; }
    }
    // fallback: click the UI's own popout control
    const cand = [];
    const els = document.querySelectorAll('button,[role="button"]');
    for (const el of els) {
      const label = [el.getAttribute('aria-label'), el.getAttribute('title'), el.getAttribute('data-tooltip'),
                     (el.textContent || '').slice(0, 60)].filter(Boolean).join(' ');
      if (/pop\s*out/i.test(label)) cand.push({el, label});
    }
    if (cand.length) {
      try { cand[0].el.click(); return {ok: true, via: 'click', label: cand[0].label}; }
      catch (e) { return {ok: false, error: String(e)}; }
    }
    return {ok: false, error: 'popout API chunk not loaded and no popout control found'};
  };

  S.openTilePopout = (channelId, userId) => {
    const r = S.resolve(true);
    if (r.popoutApi && r.popoutApi.openTile) {
      try { r.popoutApi.openTile(channelId, userId); return {ok: true, via: 'action'}; }
      catch (e) { return {ok: false, error: String(e)}; }
    }
    return {ok: false, error: 'CALL_TILE_POPOUT action not loaded'};
  };

  S.closePopout = (key) => {
    const r = S.resolve();
    if (!r.popoutApi || !r.popoutApi.close) return {ok: false, error: 'no popout api'};
    try { r.popoutApi.close(key); return {ok: true}; } catch (e) { return {ok: false, error: String(e)}; }
  };

  S.setGrid = (channelId) => {
    const r = S.resolve();
    if (!r.layoutAction) return {ok: false, error: 'layout action not loaded'};
    try { r.layoutAction(channelId, 2, 2); return {ok: true}; } catch (e) { return {ok: false, error: String(e)}; }
  };

  S.muteStreamAudio = (userId) => {
    const r = S.resolve();
    if (!r.volumeAction) return {ok: false, error: 'volume action not loaded'};
    const ctx = r.contextEnum ? r.contextEnum.STREAM : null;
    if (ctx === null) return {ok: false, error: 'STREAM audio context not found'};
    try { r.volumeAction(userId, 0, ctx); return {ok: true, context: ctx}; }
    catch (e) { return {ok: false, error: String(e)}; }
  };

  S.windowKeys = () => {
    const r = S.resolve();
    return r.popoutApi ? Object.keys(r.popoutApi) : [];
  };

  return {ok: true, version: V};
})()
"""

# Runs inside a popout window: tag call tiles and inject the hide/mute CSS.
POPOUT_STYLE_JS = r"""
(() => {
  const SELF_ID = __SELF_ID__;
  const SELF_NAME = __SELF_NAME__;
  const OPT = __OPTIONS__;
  const id = '__squad_style__';
  let style = document.getElementById(id);
  if (!style) {
    style = document.createElement('style');
    style.id = id;
    (document.head || document.documentElement).appendChild(style);
  }
  document.querySelectorAll('[data-squad-video]').forEach(el => {
    el.removeAttribute('data-squad-video'); el.removeAttribute('data-squad-self');
  });

  // A call tile is the nearest ancestor that holds one video / avatar and is big
  // enough to be a tile. Class names are minified, so this is structural.
  function tileOf(node, minW, minH) {
    let el = node;
    for (let i = 0; i < 9 && el && el.parentElement; i++) {
      const r = el.getBoundingClientRect();
      if (r.width >= minW && r.height >= minH) return el;
      el = el.parentElement;
    }
    return null;
  }
  let videos = 0, avatars = 0, selfTagged = 0;
  document.querySelectorAll('video').forEach(v => {
    const t = tileOf(v, 120, 80);
    if (t) { t.setAttribute('data-squad-video', '1'); videos++; }
  });
  document.querySelectorAll('img[src*="/avatars/"]').forEach(img => {
    const m = /\/avatars\/(\d+)\//.exec(img.getAttribute('src') || '');
    if (!m) return;
    const t = tileOf(img, 90, 60);
    if (!t) return;
    if (!t.querySelector('video')) { t.setAttribute('data-squad-video', '0'); avatars++; }
    if (m[1] === String(SELF_ID)) { t.setAttribute('data-squad-self', '1'); selfTagged++; }
  });
  // last resort for self: an exact match on the display name inside a tile
  if (SELF_NAME && !selfTagged) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode())) {
      if ((n.nodeValue || '').trim() !== SELF_NAME) continue;
      const t = tileOf(n.parentElement, 90, 60);
      if (t) { t.setAttribute('data-squad-self', '1'); selfTagged++; break; }
    }
  }

  const rules = [];
  if (OPT.hide_non_video) rules.push('[data-squad-video="0"]{display:none !important}');
  if (OPT.hide_self) rules.push('[data-squad-self="1"]{display:none !important}');
  style.textContent = rules.join('\n');

  let mutedEls = 0;
  if (OPT.mute_dom) {
    document.querySelectorAll('video,audio').forEach(m => {
      try { m.muted = true; m.volume = 0; mutedEls++; } catch (e) { }
    });
  }
  return {videos, avatars, selfTagged, mutedEls, rules: rules.length, selfId: SELF_ID};
})()
"""


# ------------------------------------------------------------------ agent IO
class Discord:
    def __init__(self, timeout: float = 45.0):
        self.timeout = timeout

    def eval(self, js: str, page: dict | None = None, timeout: float | None = None) -> dict:
        return cdp.call(js, page=page or cdp.main_target(), timeout=timeout or self.timeout)

    def bootstrap(self) -> dict:
        res = self.eval("return " + BOOTSTRAP_JS.strip())
        if not res.get("ok"):
            raise RuntimeError(f"agent bootstrap failed: {res.get('error')}")
        return res["value"]

    def state(self) -> dict:
        res = self.eval("return window.__SQUAD__.state()")
        if not res.get("ok"):
            raise RuntimeError(f"state failed: {res.get('error')}")
        return res["value"]

    def call(self, method: str, *args) -> dict:
        arg_json = ",".join(json.dumps(a) for a in args)
        res = self.eval(f"return window.__SQUAD__.{method}({arg_json})")
        if not res.get("ok"):
            raise RuntimeError(f"{method} failed: {res.get('error')}")
        return res["value"]

    def popouts(self) -> list[dict]:
        return [t for t in cdp.pages() if "popout" in (t.get("url") or "")]

    def close_all_popouts(self) -> int:
        n = 0
        for t in self.popouts():
            cdp.close_target(t["id"])
            n += 1
        return n

    def style_popout(self, target: dict, self_id: str, self_name: str, opts: dict) -> dict:
        js = (POPOUT_STYLE_JS
              .replace("__SELF_ID__", json.dumps(self_id))
              .replace("__SELF_NAME__", json.dumps(self_name or ""))
              .replace("__OPTIONS__", json.dumps(opts)))
        res = self.eval(js, page=target, timeout=30)
        return res.get("value", res)

    def place(self, target: dict, left: int, top: int, width: int, height: int) -> dict:
        info = cdp.window_for_target(target["id"])
        win = info["windowId"]
        cdp.set_window_bounds(win, left, top, width, height)
        return info.get("bounds", {})


def require_agent() -> tuple[Discord, dict]:
    d = Discord()
    try:
        cdp.main_target()
    except Exception as exc:
        raise RuntimeError(f"Discord CDP not reachable: {exc}") from exc
    d.bootstrap()
    st = d.state()
    if st.get("missing"):
        log("discovery missing: " + ", ".join(st["missing"]))
    return d, st


def _self_id_name(st: dict) -> tuple[str, str]:
    me = st.get("me") or {}
    return str(me.get("id") or ""), str(me.get("username") or "")


def _wall_rect(cfg: dict, count: int = 1) -> tuple[int, int, int, int]:
    mon = pick_monitor(cfg)
    left, top, width, height = mon["work"]
    if cfg.get("popout_width") and cfg.get("popout_height"):
        return left, top, int(cfg["popout_width"]), int(cfg["popout_height"])
    return left, top, width, height


def _grid_rect(mon: dict, cols: int, rows: int, i: int, pad: int = 2) -> tuple[int, int, int, int]:
    left, top, width, height = mon["work"]
    cw = width // cols
    ch = height // rows
    return left + (i % cols) * cw + pad, top + (i // cols) * ch + pad, cw - pad * 2, ch - pad * 2


def sync(cfg: dict, start_stream: bool | None = None, dry_run: bool = False) -> dict:
    """Reconcile Discord's popout windows with who is currently streaming."""
    agent, st = require_agent()
    self_id, self_name = _self_id_name(st)
    result = {"ok": True, "selfId": self_id, "missing": st.get("missing", [])}
    if not st.get("voiceChannelId"):
        if len(st.get("missing") or []) >= 5:
            result.update(ok=False,
                          error="Discord's internals are not discoverable in this session - "
                                "run `calibrate` while in a voice call (see README)")
        else:
            result.update(ok=False, error="not in a voice channel - join your squad's call first")
        log("wall: " + result["error"])
        return result

    want_stream = cfg["start_stream"] if start_stream is None else start_stream
    if want_stream and not st.get("selfStreaming"):
        if dry_run:
            log("dry-run: would start Go Live")
        else:
            sr = agent.call("startStream", cfg["game_match"])
            result["startResult"] = sr
            log(f"wall: start own stream -> {json.dumps(sr)[:300]}")
            if sr.get("ok") and sr.get("started"):
                deadline = time.time() + 12
                while time.time() < deadline:
                    time.sleep(1.5)
                    st = agent.state()
                    if st.get("selfStreaming"):
                        break
    elif st.get("selfStreaming"):
        log("wall: already streaming")

    st = agent.state()
    channel = st.get("channel") or {}
    channel_id = st.get("voiceChannelId")
    guild_id = channel.get("guildId")
    streamers = [p for p in st.get("participants", []) if p.get("streaming") and p.get("userId") != self_id]
    result.update(streamers=[p["userId"] for p in streamers], channel=channel_id)

    if dry_run:
        log(f"dry-run: {len(streamers)} streaming friend(s), mode={cfg['mode']}, missing={result['missing']}")
        return result

    mon = pick_monitor(cfg)
    mode = cfg.get("mode", "call")
    existing = agent.popouts()
    opened: list[dict] = []

    if mode == "tiles" and streamers:
        # one window per streaming friend
        for p in streamers:
            r = agent.call("openTilePopout", channel_id, p["userId"])
            log(f"wall: tile popout {p['userId']} -> {json.dumps(r)[:160]}")
        time.sleep(2.5)
        popouts = agent.popouts()
        # map target -> user id via window key DISCORD_CALL_TILE_POPOUT_<channel>_<user>
        by_user = {}
        for t in popouts:
            key = cdp.page_key(t)
            m = re.search(r"CALL_TILE_POPOUT_\d+_(\d+)", key or "")
            if m:
                by_user[m.group(1)] = t
        keep_ids = {str(uid) for uid in streamers}
        for uid, t in by_user.items():
            if uid not in keep_ids:
                cdp.close_target(t["id"])
        targets = [by_user[u] for u in by_user if u in keep_ids]
        for t in targets:
            js = (POPOUT_STYLE_JS
                  .replace("__SELF_ID__", json.dumps(self_id))
                  .replace("__SELF_NAME__", json.dumps(self_name))
                  .replace("__OPTIONS__", json.dumps({
                      "hide_non_video": False, "hide_self": cfg["hide_self"],
                      "mute_dom": False})))
            agent.eval(js, page=t)
        if cfg.get("mute_streams"):
            for p in streamers:
                mr = agent.call("muteStreamAudio", p["userId"])
                if not mr.get("ok"):
                    log(f"wall: mute {p['userId']} -> {mr.get('error')}")
        result["windows"] = len(targets)
        if targets:
            cols = 1
            while cols * cols < len(targets):
                cols += 1
            rows = (len(targets) + cols - 1) // cols
            for i, t in enumerate(targets):
                x, y, w, h = _grid_rect(mon, cols, rows, i)
                agent.place(t, x, y, w, h)
        else:
            result.update(ok=False, error="no tile popout windows appeared (popout chunk not loaded?)")
    else:
        # one call popout showing the whole call in grid layout
        r = agent.call("openCallPopout", channel_id, guild_id)
        result["openResult"] = r
        log(f"wall: open call popout -> {json.dumps(r)[:180]}")
        time.sleep(2.2)
        popouts = agent.popouts()
        if not popouts:
            result.update(ok=False, error="call popout window did not appear")
            log("wall: " + result["error"])
            return result
        # keep exactly one popout window
        target = popouts[0]
        for extra in popouts[1:]:
            cdp.close_target(extra["id"])
        if cfg.get("grid_layout"):
            gr = agent.call("setGrid", channel_id)
            result["layout"] = gr
        if cfg.get("mute_streams"):
            muted = []
            for p in streamers:
                mr = agent.call("muteStreamAudio", p["userId"])
                muted.append({"userId": p["userId"], "ok": mr.get("ok"), "error": mr.get("error")})
            result["muted"] = muted
            log(f"wall: muted {sum(1 for m in muted if m['ok'])}/{len(muted)} stream(s)")
        styled = agent.style_popout(target, self_id, self_name, {
            "hide_non_video": cfg["hide_non_video"],
            "hide_self": cfg["hide_self"],
            "mute_dom": True,
        })
        result["styled"] = styled
        log(f"wall: popout styled -> {json.dumps(styled)[:300]}")
        x, y, w, h = _wall_rect(cfg)
        agent.place(target, x, y, w, h)
        result["windows"] = 1

    # close stale popouts in call mode is handled above; in tiles mode above too
    result["ok"] = result.get("ok", True) and not result.get("error")
    return result


# -------------------------------------------------------------------- commands
def cmd_doctor(_args) -> int:
    print(f"config: {CONFIG_PATH}")
    try:
        ver = cdp.targets and None
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{cdp.port()}/json/version", timeout=5) as r:
            v = json.loads(r.read().decode())
        print(f"CDP: OK on {cdp.port()}  {v.get('Browser')}")
    except Exception as exc:
        print(f"CDP: FAIL on {cdp.port()}: {exc}")
        print("  run: powershell -File launch-discord-debug.ps1")
        return 1
    try:
        agent, st = require_agent()
    except Exception as exc:
        print(f"Discord: {exc}")
        return 1
    print(f"main target: {cdp.main_target().get('url')}")
    print(f"voice channel: {st.get('voiceChannelId')}")
    print(f"missing internals: {st.get('missing')}")
    print(f"streaming friends: {[p['userId'] for p in st.get('participants', []) if p.get('streaming') and not p.get('self')]}")
    print(f"self streaming: {st.get('selfStreaming')}")
    print(f"detected games: {[g.get('name') for g in st.get('games', [])]}")
    print(f"pick monitor: {pick_monitor(load_config())}")
    return 0 if not st.get("missing") else 2


def cmd_status(_args) -> int:
    try:
        agent, st = require_agent()
    except Exception as exc:
        print(f"error: {exc}")
        return 1
    print(json.dumps(st, indent=2)[:6000])
    print("popouts:", [t.get("url") for t in agent.popouts()])
    return 0


def cmd_calibrate(_args) -> int:
    """Dump everything needed to tune selectors while in a real call."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    out = {}
    try:
        agent, st = require_agent()
    except Exception as exc:
        print(f"error: {exc}")
        return 1
    out["state"] = st
    out["windows"] = [{"url": t.get("url"), "id": t.get("id"), "key": cdp.page_key(t)} for t in cdp.pages()]
    out["mainDom"] = agent.eval(r"""
      return {
        aria: [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))].slice(0, 200),
        buttons: [...new Set([...document.querySelectorAll('button,[role="button"]')].map(e => (e.getAttribute('aria-label') || e.textContent || '').trim()).filter(Boolean))].slice(0, 120),
        videos: document.querySelectorAll('video').length,
        dialogs: [...document.querySelectorAll('[role="dialog"]')].map(d => ({
          label: d.getAttribute('aria-label'),
          buttons: [...d.querySelectorAll('button')].map(b => (b.getAttribute('aria-label') || b.textContent || '').trim()).slice(0, 20)
        })),
        tileish: [...document.querySelectorAll('[class*="tile" i],[class*="call" i]')].slice(0, 40).map(e => ({
          tag: e.tagName, cls: String(e.className).slice(0, 160), role: e.getAttribute('role'),
          label: e.getAttribute('aria-label'), w: e.getBoundingClientRect().width
        }))
      }
    """).get("value")
    for i, t in enumerate(agent.popouts()):
        info = agent.eval(r"""
          return {
            name: window.name, href: location.href, title: document.title,
            bodyLen: document.body ? document.body.innerHTML.length : -1,
            aria: [...new Set([...document.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(Boolean))].slice(0, 120),
            videoCount: document.querySelectorAll('video').length,
            audioCount: document.querySelectorAll('audio').length,
            buttons: [...new Set([...document.querySelectorAll('button,[role="button"]')].map(e => (e.getAttribute('aria-label') || e.textContent || '').trim()).filter(Boolean))].slice(0, 80),
            tiles: [...document.querySelectorAll('[class*="tile" i]')].slice(0, 30).map(e => ({
              cls: String(e.className).slice(0, 160), w: e.getBoundingClientRect().width,
              h: e.getBoundingClientRect().height,
              hasVideo: !!e.querySelector('video'),
              img: (e.querySelector('img[src*="/avatars/"]') || {}).src || null
            }))
          }
        """, page=t).get("value", {})
        out[f"popout{i}"] = info
        try:
            agent.style_popout(t, *_self_id_name(st), {"hide_non_video": False, "hide_self": False, "mute_dom": False})
        except Exception:
            pass
    path = APP_DIR / f"calibration-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(out, indent=2)[:2000000], encoding="utf-8")
    print(f"wrote {path}")
    print(f"missing: {st.get('missing')}")
    print(f"voice: {st.get('voiceChannelId')}  streamers: {[p['userId'] for p in st.get('participants', []) if p.get('streaming') and not p.get('self')]}")
    print("windows:", list(out.keys()))
    return 0


def cmd_wall(args) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    try:
        r = sync(cfg, start_stream=(False if args.no_start_stream else None), dry_run=args.dry_run)
    except Exception as exc:
        log(f"wall: error: {exc}")
        return 1
    print(json.dumps(r, indent=2)[:4000])
    return 0 if r.get("ok") else 2


def cmd_loop(args) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if STOP_FLAG.exists():
        STOP_FLAG.unlink()
    log(f"watch: start (mode={cfg['mode']}, every {cfg['watch_interval']}s)")
    failures = 0
    last_note = 0.0
    try:
        while True:
            if STOP_FLAG.exists():
                STOP_FLAG.unlink()
                log("watch: stop flag")
                break
            try:
                r = sync(cfg)
                if not r.get("ok"):
                    # "not in a voice channel" is a normal state for a watcher:
                    # the user pressed the button before joining the call, or
                    # dropped out between rounds. Wait for them, don't exit.
                    now = time.time()
                    if now - last_note > 60:
                        last_note = now
                        log(f"watch: waiting - {r.get('error')}")
            except Exception as exc:
                failures += 1
                log(f"watch: error: {exc}")
                if failures >= 15:
                    log("watch: too many hard failures, exiting")
                    break
                time.sleep(min(30, 3 * failures))
            time.sleep(max(2.0, float(cfg["watch_interval"])))
    except KeyboardInterrupt:
        log("watch: interrupted")
    try:
        agent, _ = require_agent()
        n = agent.close_all_popouts()
        log(f"watch: closed {n} popout window(s)")
    except Exception as exc:
        log(f"watch: cleanup skipped: {exc}")
    return 0


def cmd_stop(_args) -> int:
    STOP_FLAG.parent.mkdir(parents=True, exist_ok=True)
    STOP_FLAG.write_text("stop", encoding="utf-8")
    try:
        agent, _ = require_agent()
        n = agent.close_all_popouts()
        log(f"stop: closed {n} popout window(s)")
        return 0
    except Exception as exc:
        log(f"stop: {exc}")
        return 1


def main() -> int:
    p = argparse.ArgumentParser(description="Discord squad stream wall")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("doctor")
    sub.add_parser("status")
    sub.add_parser("calibrate")
    sub.add_parser("stop")
    w = sub.add_parser("wall")
    w.add_argument("--dry-run", action="store_true")
    w.add_argument("--no-start-stream", action="store_true")
    w.add_argument("--config")
    lo = sub.add_parser("watch")
    lo.add_argument("--config")
    args = p.parse_args()

    handlers = {"doctor": cmd_doctor, "status": cmd_status, "calibrate": cmd_calibrate,
                "wall": cmd_wall, "watch": cmd_loop, "stop": cmd_stop}
    if args.cmd not in handlers:
        p.print_help()
        return 1
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
