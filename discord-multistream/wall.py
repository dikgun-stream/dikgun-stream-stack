#!/usr/bin/env python3
"""Squad Stream Wall - real Discord UI automation (no client modifications).

Press SQUAD (deck) or run `wall`:
  1. If you are not streaming, starts Go Live on Escape from Tarkov
     (Share Your Screen -> EscapeFromTarkov card -> Go Live).
  2. Opens a live popout window for every friend streaming in your voice
     channel (tile menu -> Pop Out Stream), skipping your own stream.
  3. Arranges the windows in a gap-free 16:9 grid on the wall monitor.
  4. Mutes the audio of every popped-out stream (media elements), leaving voice
     chat untouched.
  5. `watch` re-runs the sync while people join/leave/start/stop streaming.

All selectors are structural / English labels verified against Discord
1.0.9270 (Chrome 152) on 2026-11-29.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from pathlib import Path

import cdp
import win32 as w32
from multistream import (APP_DIR, STOP_FLAG, load_config, log, pick_monitor)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass  # pythonw: no stdout object at all

STREAM_PREFIX = "Call tile, stream, "
PID_FILE = APP_DIR / "watch.pid"


def _pythonw() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        cand = exe.with_name("pythonw.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def _watch_pid() -> int | None:
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return None
    if pid <= 0:
        return None
    try:
        import subprocess
        out = subprocess.check_output(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], stderr=subprocess.DEVNULL,
            text=True, creationflags=0x08000000)
        if str(pid) in (out or ""):
            return pid
    except Exception:
        return pid
    try:
        PID_FILE.unlink()
    except OSError:
        pass
    return None


def toggle() -> int:
    """Deck button: start the watcher if stopped, stop it if running."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    pid = _watch_pid()
    if pid:
        log(f"toggle: stopping watcher pid {pid}")
        try:
            STOP_FLAG.write_text("stop", encoding="utf-8")
        except OSError:
            pass
        deadline = time.time() + 6
        while time.time() < deadline and _watch_pid():
            time.sleep(0.3)
        if _watch_pid():
            try:
                import subprocess
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
            except Exception:
                pass
        try:
            PID_FILE.unlink()
        except OSError:
            pass
        try:
            _close_popout_targets(None)
        except Exception:
            pass
        log("toggle: stopped")
        return 0
    import subprocess
    cfg = load_config()
    log_path = APP_DIR / "watch.out.log"
    out = open(log_path, "ab")
    try:
        proc = subprocess.Popen(
            [_pythonw(), str(Path(__file__).resolve()), "watch"],
            cwd=str(Path(__file__).resolve().parent),
            stdin=subprocess.DEVNULL, stdout=out, stderr=out,
            creationflags=0x00000008 | 0x00000200 | 0x08000000,  # DETACHED | NEW_GROUP | NO_WINDOW
            close_fds=True,
        )
    finally:
        out.close()
    PID_FILE.write_text(str(proc.pid), encoding="ascii")
    log(f"toggle: watcher started pid {proc.pid}")
    return 0


# ---------------------------------------------------------------- JS snippets
STATE_JS = r"""
const call = !!document.querySelector('[class*="callContainer"]');
const canShare = !!document.querySelector('button[aria-label="Share Your Screen"]');
const tiles = [];
for (const t of document.querySelectorAll('[class*="tile_xFRALB"]')) {
  const l = t.querySelector('[aria-label^="Call tile"]');
  if (l) tiles.push({aria: l.getAttribute('aria-label'), stream: !!t.querySelector('[class*="streamPreview"]')});
}
let ownId = null, ownName = null;
const panels = document.querySelector('[class*="panels_"]') || document;
const av = panels.querySelector('img[src*="/avatars/"]');
if (av) { const m = /\/avatars\/(\d+)\//.exec(av.getAttribute('src') || ''); if (m) ownId = m[1]; }
for (const t of document.querySelectorAll('[class*="tile_xFRALB"]')) {
  const l = t.querySelector('[aria-label^="Call tile"]');
  const img = t.querySelector('img[src*="/avatars/"]');
  if (!l || !img || !ownId) continue;
  const m = /\/avatars\/(\d+)\//.exec(img.getAttribute('src') || '');
  if (m && m[1] === ownId) ownName = l.getAttribute('aria-label').replace(/^Call tile, (stream, )?/, '');
}
const streams = tiles.filter(t => t.aria.startsWith('Call tile, stream, '))
  .map(t => t.aria.slice('Call tile, stream, '.length));
return {
  href: location.href, callView: call, canShare: canShare,
  inVoice: !!document.querySelector('[class*="rtcConnectionStatus"], [class*="connection_9U6LUN"]'),
  ownId: ownId, ownName: ownName, streams: streams,
  selfStreaming: !!(ownName && streams.includes(ownName)),
  modal: !!document.querySelector('[role="dialog"]'),
  hasOptions: !!document.querySelector('[class*="tile_xFRALB"] [aria-label="Options"]')
};
"""

ENSURE_CALL_JS = r"""
if (document.querySelector('button[aria-label="Share Your Screen"]')) return {ok: true, already: true};
const candidates = [...document.querySelectorAll('[role="button"],[class*="rtcConnectionStatus"]')].filter(e => {
  const r = e.getBoundingClientRect();
  return r.width > 100 && r.height > 8 && r.top > 250 && (e.innerText || '').includes('Voice Connected');
});
if (!candidates.length) {
  // maybe the voice panel is elsewhere: any small "Voice Connected" element
  const alt = [...document.querySelectorAll('*')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 80 && r.height > 8 && (e.innerText || '').trim() === 'Voice Connected';
  });
  if (!alt.length) return {ok: false, error: 'voice connection panel not found'};
  candidates.push(alt[0]);
}
candidates[0].click();
await new Promise(r => setTimeout(r, 1400));
return {ok: !!document.querySelector('button[aria-label="Share Your Screen"]')};
"""

START_STREAM_JS = r"""
const gameRe = new RegExp(__GAME__, 'i');
function findDialog() { return document.querySelector('[role="dialog"]'); }
if (!findDialog()) {
  const b = document.querySelector('button[aria-label="Share Your Screen"]');
  if (!b) return {ok: false, error: 'call view / Share Your Screen button not available'};
  b.click();
  await new Promise(r => setTimeout(r, 1800));
}
let d = findDialog();
if (!d) return {ok: false, error: 'Go Live dialog did not open'};
// Step 1: pick the game application card.
let cards = [...d.querySelectorAll('[role="button"]')].filter(e => {
  const r = e.getBoundingClientRect();
  return r.width > 80 && r.height > 60 && gameRe.test(e.innerText || '');
});
if (cards.length) {
  cards.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return ra.width * ra.height - rb.width * rb.height;
  });
  cards[0].click();
  await new Promise(r => setTimeout(r, 1800));
  d = findDialog();
}
// Step 2: Go Live.
if (!d) return {ok: false, error: 'dialog closed after selecting the game'};
const buttons = [...d.querySelectorAll('button')].map(b => ({
  text: (b.innerText || '').trim().slice(0, 40), aria: b.getAttribute('aria-label'), disabled: !!b.disabled
}));
const go = [...d.querySelectorAll('button')].find(b =>
  /go live/i.test((b.innerText || '') + ' ' + (b.getAttribute('aria-label') || '')) && !b.disabled);
if (!go) return {ok: false, error: 'Go Live button not found/enabled', buttons,
                 dialogText: (d.innerText || '').replace(/\s+/g, ' ').slice(0, 500)};
go.click();
await new Promise(r => setTimeout(r, 3000));
return {ok: true, clicked: 'Go Live', dialogStillOpen: !!findDialog()};
"""

OPEN_POPOUTS_JS = r"""
const selfName = __SELF__;
const opened = [], skipped = [];
for (const tile of document.querySelectorAll('[class*="tile_xFRALB"]')) {
  const labelEl = tile.querySelector('[aria-label^="Call tile, stream, "]');
  if (!labelEl) continue;
  const name = labelEl.getAttribute('aria-label').slice('Call tile, stream, '.length);
  if (selfName && name === selfName) { skipped.push(name); continue; }
  const opts = tile.querySelector('[aria-label="Options"]');
  if (!opts) { skipped.push(name + ' (no options)'); continue; }
  opts.click();
  await new Promise(r => setTimeout(r, 180));
  let done = false;
  for (const menu of document.querySelectorAll('[role="menu"]')) {
    for (const item of menu.querySelectorAll('[role="menuitem"]')) {
      if ((item.textContent || '').includes('Pop Out Stream')) {
        item.click(); done = true; break;
      }
    }
    if (done) break;
  }
  if (!done) document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true, code: 'Escape', keyCode: 27}));
  opened.push(name);
  await new Promise(r => setTimeout(r, 900));
}
return {opened, skipped};
"""

MUTE_POPOUT_JS = r"""
let n = 0;
for (const m of document.querySelectorAll('video,audio')) {
  try { m.muted = true; m.volume = 0; n++; } catch (e) { }
}
return n;
"""


def _agent_state() -> dict:
    main = cdp.main_target()
    res = cdp.call(STATE_JS, page=main, timeout=45)
    if not res.get("ok"):
        raise RuntimeError(f"state failed: {res.get('error')}")
    return res["value"]


def _ensure_call_view() -> dict:
    main = cdp.main_target()
    res = cdp.call(ENSURE_CALL_JS, page=main, timeout=45)
    return res.get("value", res)


def _start_stream(game_match: str) -> dict:
    main = cdp.main_target()
    js = START_STREAM_JS.replace("__GAME__", json.dumps(game_match))
    res = cdp.call(js, page=main, timeout=120)
    return res.get("value", res)


def _open_popouts(self_name: str | None) -> dict:
    main = cdp.main_target()
    js = OPEN_POPOUTS_JS.replace("__SELF__", json.dumps(self_name or ""))
    res = cdp.call(js, page=main, timeout=180)
    return res.get("value", res)


RETURN_popout_js = r"""
const b = [...document.querySelectorAll('button')].find(x => x.getAttribute('aria-label') === 'Return to Discord');
if (b) { b.click(); return 1; }
window.close();
return 0;
"""


def _close_popout_targets(names: set[str] | None = None) -> int:
    closed = 0
    for t in [p for p in cdp.pages() if "popout" in (p.get("url") or "")]:
        title = t.get("title") or ""
        # decode HTML entities Discord puts in the target title
        title = re.sub(r"&#39;", "'", title)
        if names is None or any(title.startswith(n + "'s Stream") for n in names):
            try:
                # "Return to Discord" restores the tile to the call view before
                # the window goes away, so Discord's state stays consistent.
                cdp.call(RETURN_popout_js, page=t, timeout=15)
                time.sleep(0.3)
            except Exception:
                pass
            cdp.close_target(t["id"])
            closed += 1
    return closed


def _mute_popouts() -> int:
    n = 0
    for t in [p for p in cdp.pages() if "popout" in (p.get("url") or "")]:
        try:
            res = cdp.call(MUTE_POPOUT_JS, page=t, timeout=20)
            n += int(res.get("value") or 0)
        except Exception:
            pass
    return n


def _grid_rects(mon: dict, count: int, pad: int = 3) -> list[tuple[int, int, int, int]]:
    L, T, W, H = mon["work"]
    cols = max(1, math.ceil(math.sqrt(count)))
    rows = max(1, math.ceil(count / cols))
    cw = W // cols
    ch = int(cw * 9 / 16)
    if ch * rows > H:
        ch = H // rows
        cw = int(ch * 16 / 9)
    ox = (W - cw * cols) // 2
    oy = (H - ch * rows) // 2
    return [(L + ox + (i % cols) * cw + pad, T + oy + (i // cols) * ch + pad,
             cw - pad * 2, ch - pad * 2) for i in range(count)]


def sync(cfg: dict, start_stream: bool = True, dry_run: bool = False) -> dict:
    out: dict = {"ok": False}
    ensure = _ensure_call_view()
    if not ensure.get("ok"):
        out["error"] = f"join a voice channel first ({ensure.get('error', 'call view unavailable')})"
        log("wall: " + out["error"])
        return out
    time.sleep(0.8)
    st = _agent_state()
    if not st.get("inVoice"):
        out["error"] = "not connected to a voice channel"
        log("wall: " + out["error"])
        return out
    out.update(ownName=st.get("ownName"), streams=st.get("streams"), selfStreaming=st.get("selfStreaming"))

    if start_stream and not st.get("selfStreaming"):
        if dry_run:
            log("dry-run: would start Go Live")
        else:
            r = _start_stream(cfg["game_match"])
            out["startResult"] = r
            log("wall: start own stream -> " + json.dumps(r)[:300])
            time.sleep(1.5)
            st = _agent_state()
            out["selfStreaming"] = st.get("selfStreaming")

    wanted = [s for s in st.get("streams", []) if not (st.get("ownName") and s == st["ownName"])]
    out["wall"] = wanted
    if dry_run:
        out["ok"] = True
        return out
    if not wanted:
        out["error"] = "no friends are streaming right now"
        log("wall: " + out["error"])
        _close_popout_targets(None)
        return out

    # close windows for people who stopped, then open missing ones
    _close_popout_targets({w["streamer"] for w in w32.stream_popouts()} - set(wanted))
    existing = {w["streamer"] for w in w32.stream_popouts()}
    missing = [n for n in wanted if n not in existing]
    if missing:
        res = _open_popouts(st.get("ownName"))
        out["open"] = res
        log("wall: popout request -> " + json.dumps(res)[:300])
        time.sleep(2.0)
    popped = w32.stream_popouts()
    desired = [w for w in popped if w["streamer"] in set(wanted)]
    desired.sort(key=lambda w: wanted.index(w["streamer"]) if w["streamer"] in wanted else 99)
    mon = pick_monitor(cfg)
    rects = _grid_rects(mon, len(desired))
    placed = []
    for w, (x, y, cw, ch) in zip(desired, rects):
        ok, got = w32.place_window(w["hwnd"], x, y, cw, ch, w["streamer"])
        placed.append({"streamer": w["streamer"], "ok": ok, "rect": got})
    out["windows"] = placed
    out["mutedMedia"] = _mute_popouts()
    out["monitor"] = mon["work"]
    out["ok"] = bool(placed)
    if not placed:
        out["error"] = "stream popout windows did not appear"
    log(f"wall: {len(placed)} window(s) on monitor {mon['work']}, muted {out['mutedMedia']} media element(s)")
    return out


def watch(cfg: dict) -> int:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if STOP_FLAG.exists():
        STOP_FLAG.unlink()
    log(f"watch: start (every {cfg['watch_interval']}s)")
    last = 0.0
    while True:
        if STOP_FLAG.exists():
            STOP_FLAG.unlink()
            log("watch: stop requested")
            break
        try:
            r = sync(cfg)
            if not r.get("ok"):
                now = time.time()
                if now - last > 60:
                    last = now
                    log(f"watch: waiting - {r.get('error')}")
        except Exception as exc:
            log(f"watch: error: {exc}")
            time.sleep(5)
        time.sleep(max(2.0, float(cfg["watch_interval"])))
    _close_popout_targets(None)
    return 0


def stop() -> int:
    STOP_FLAG.parent.mkdir(parents=True, exist_ok=True)
    STOP_FLAG.write_text("stop", encoding="utf-8")
    n = _close_popout_targets(None)
    log(f"stop: closed {n} popout window(s)")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Discord squad stream wall")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("status")
    sub.add_parser("stop")
    sub.add_parser("toggle")
    sub.add_parser("watch")
    w = sub.add_parser("wall")
    w.add_argument("--dry-run", action="store_true")
    w.add_argument("--no-start-stream", action="store_true")
    args = p.parse_args()
    cfg = load_config()
    if args.cmd == "toggle":
        return toggle()
    if args.cmd == "status":
        print(json.dumps(_agent_state(), indent=2)[:5000])
        print("windows:", [(x["streamer"], x["visible_rect"]) for x in w32.stream_popouts()])
        return 0
    if args.cmd == "stop":
        return stop()
    if args.cmd == "watch":
        return watch(cfg)
    if args.cmd == "wall":
        r = sync(cfg, start_stream=not args.no_start_stream, dry_run=args.dry_run)
        print(json.dumps(r, indent=2)[:5000])
        return 0 if r.get("ok") else 2
    p.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
