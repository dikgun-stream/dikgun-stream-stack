#!/usr/bin/env python3
"""STREAM MODE staging for the DikGun Command Center.

"Stream mode" should mean: press one button, and the only thing left is GO LIVE.
This module does that staging against the live stack - it starts whatever is
missing, then puts every component in the state the stream needs:

    OBS      running, on the game's scene
    backend  overlay server, shim, relay, tunnel all up
    TL       running with the debug port, in Studio view, preview enabled,
             overlays repointed at the live tunnel, facecam staged, on the
             game's scene

Everything is reported as a checklist so a failed step is visible instead of
being discovered mid-stream. The helpers come from cc.py (passed in as a
namespace) to avoid importing the app module from itself.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path


def _port_open(host: str, port: int, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def await_cdp(timeout_s: float) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _port_open("127.0.0.1", 9222):
            return True
        time.sleep(2)
    return False


def detect_game_scene(process_running) -> str:
    """Pick the scene for the game that is actually running."""
    for proc, scene in (("EscapeFromTarkov", "GAME_Tarkov"),
                        ("Deadlock", "GAME_Deadlock"),
                        ("r5apex", "GAME_Apex")):
        try:
            if process_running(proc):
                return scene
        except Exception:  # noqa: BLE001
            continue
    return "GAME_Tarkov"


def launch_obs(obs_exe: Path) -> bool:
    if not obs_exe.is_file():
        return False
    subprocess.Popen([str(obs_exe), "--disable-shutdown-check",
                      "--profile", "Untitled", "--collection", "DikGun"],
                     cwd=str(obs_exe.parent),
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


def launch_tl(repo: Path) -> bool:
    ps1 = repo / "tiktok" / "launch-debug.ps1"
    if not ps1.is_file():
        return False
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


def enter_studio() -> dict:
    """Get TL out of home/onboarding and into Studio view."""
    import golive as gl
    try:
        import livestudio_rebuild as rebuild
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": f"helper import failed: {exc}"}

    def body_text() -> str:
        try:
            import lsclient as ls
            r = ls.eval_probe("(() => (document.body.innerText||'').slice(0,4000))()")
            return str(r.get("value") or "")
        except Exception:  # noqa: BLE001
            return ""

    # A cold launch can take 60-90s before the studio UI exists; wait for it
    # instead of declaring failure while the app is still booting.
    for _ in range(12):
        if rebuild.ensure_studio_view():
            return {"ok": True}
        txt = body_text()
        if "Add source" in txt:
            return {"ok": True}
        # fresh store: LIVE Studio shows its onboarding wizard before the studio
        for label in ("Skip setup", "Get started", "Lets Go LIVE", "Go LIVE"):
            if label.lower() not in txt.lower():
                continue
            btns = [b for b in gl.find_text(label, contains=True, max_w=520)
                    if str(b.get("tag", "")).upper() == "BUTTON"]
            if not btns:
                continue
            b = min(btns, key=lambda x: x.get("w", 0))
            gl.click(b["x"], b["y"])
            time.sleep(3)
            # onboarding asks to confirm "Skip setup?"
            confirms = [c for c in gl.find_text("Skip", contains=False, max_w=400)
                        if str(c.get("tag", "")).upper() == "BUTTON"]
            if confirms:
                c = min(confirms, key=lambda x: x.get("w", 0))
                gl.click(c["x"], c["y"])
                time.sleep(4)
            break
        time.sleep(5)
    return {"ok": rebuild.ensure_studio_view()}


def ensure_preview_on() -> bool:
    """TL can be left in 'LIVE preview turned off' - the canvas then looks black."""
    import golive as gl
    try:
        import lsclient as ls
        r = ls.eval_probe("(() => (document.body.innerText||'').slice(0,4000))()")
        txt = str(r.get("value") or "")
    except Exception:  # noqa: BLE001
        return False
    if "preview and volume level display turned off" not in txt:
        return True
    btns = [b for b in gl.find_text("Turn on", contains=False, max_w=400)
            if str(b.get("tag", "")).upper() == "BUTTON"]
    if not btns:
        return False
    b = min(btns, key=lambda x: x.get("w", 0))
    gl.click(b["x"], b["y"])
    time.sleep(3)
    return True


def sync_overlay_urls(base: str, token: str) -> dict:
    """Point the LIVE scene's browser sources at the current tunnel.

    The quick tunnel rotates its hostname, and the store-based repoint tool
    walks scene ids that may not exist in the running app, so this updates the
    sources in the scene that is actually live. The relay feed source is removed:
    TikTok flags relayed video as non-allowed content.
    """
    if not base or not token:
        return {"ok": False, "detail": "no tunnel url/token"}
    import lsclient as ls
    js = f"""
    (async () => {{
      const S = {ls.SERVICE};
      const snap = await S.source.getCurrentSceneSourceParamsSnapshot() || [];
      const base = {json.dumps(base.rstrip('/'))}, token = {json.dumps(token)};
      const out = {{changed: [], removed: [], kept: []}};
      for (const x of snap) {{
        if (x.type !== 'browser') continue;
        const p = Object.assign({{}}, x.payload || {{}});
        const url = String(p.url || '');
        const name = String(x.name || '');
        if (/feed/i.test(name)) {{
          try {{ await S.source.removeSource(x.id, x.track); out.removed.push(name); }} catch (e) {{}}
          continue;
        }}
        let newUrl = null;
        const oi = url.indexOf('/o/');
        if (oi >= 0) {{
          const rest = url.slice(oi + 3);
          const slash = rest.indexOf('/');
          const pageQ = slash >= 0 ? rest.slice(slash + 1) : rest;
          newUrl = base + '/o/' + token + '/' + pageQ;
        }} else {{
          const m = url.match(/\/overlay\/(.*)$/);
          if (m) newUrl = base + '/o/' + token + '/' + m[1];
        }}
        if (!newUrl) {{ out.kept.push(name); continue; }}
        if (newUrl !== url) {{
          p.url = newUrl;
          try {{ await S.source.updateSource(x.id, {{payload: p}}); out.changed.push(name); }}
          catch (e) {{ out.kept.push(name + ': ' + String(e).slice(0, 40)); }}
        }} else out.kept.push(name);
      }}
      return JSON.stringify(out);
    }})()
    """
    try:
        r = ls.run(js, 60)
        v = r.get("value")
        out = json.loads(v) if isinstance(v, str) else (v or {})
        return {"ok": True, "detail": f"{len(out.get('changed', []))} updated, "
                                      f"{len(out.get('removed', []))} removed"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:160]}


def game_exe(scene: str) -> str:
    return {"GAME_Tarkov": "EscapeFromTarkov.exe",
            "GAME_Deadlock": "Deadlock.exe",
            "GAME_Apex": "r5apex.exe"}.get(scene, "EscapeFromTarkov.exe")


def run_tool(repo: Path, script: str, args: list[str], timeout: int = 240) -> dict:
    path = repo / "tiktok" / script
    if not path.is_file():
        return {"ok": False, "detail": f"{script} missing"}
    try:
        r = subprocess.run([sys.executable, str(path)] + args, cwd=str(path.parent),
                           capture_output=True, text=True, timeout=timeout)
        out = (r.stdout or "").strip().splitlines()
        tail = out[-1] if out else (r.stderr or "").strip()[-120:]
        return {"ok": r.returncode == 0, "detail": tail[:180]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": str(exc)[:160]}


def stage(ns: dict, game: str = "", camera: bool = True, launch: bool = True) -> dict:
    """Run the whole staging checklist. ns carries cc.py's helpers/constants."""
    obs_status = ns["obs_status"]
    obs_request = ns["obs_request"]
    process_running = ns["process_running"]
    simple_health = ns["simple_health"]
    start_overlay = ns["start_overlay"]
    start_shim = ns["start_shim"]
    tunnel_status = ns["tunnel_status"]
    all_status = ns["all_status"]
    overlay_url_mode = ns["overlay_url_mode"]
    tl_switch_scene = ns["tl_switch_scene"]
    OBS_EXE = ns["OBS_EXE"]
    OVERLAY = ns["OVERLAY"]
    REPO = ns["REPO"]

    steps: list[dict] = []

    def rec(name: str, ok: bool, detail: str = "") -> None:
        steps.append({"name": name, "ok": bool(ok), "detail": str(detail)[:200]})

    scene = game.strip() or detect_game_scene(process_running)
    rec("Target scene", True, scene)

    # 1. OBS -----------------------------------------------------------------
    st = obs_status()
    if not st.get("connected") and launch:
        launch_obs(OBS_EXE)
        for _ in range(40):
            time.sleep(2)
            st = obs_status()
            if st.get("connected"):
                break
    rec("OBS connected", st.get("connected"))
    if st.get("connected"):
        r = obs_request("SetCurrentProgramScene", {"sceneName": scene})
        rec(f"OBS scene -> {scene}", r.get("ok"), r.get("error") or "")

    # 2. backend services ----------------------------------------------------
    if not simple_health(f"{OVERLAY}/overlay/chat"):
        ok = start_overlay()
        rec("Overlay server", ok, "started" if ok else "failed to start")
    else:
        rec("Overlay server", True, "already up")
    if not _port_open("127.0.0.1", 7480):
        start_shim()
    rec("Tunnel shim", _port_open("127.0.0.1", 7480))
    rec("RTMP relay", _port_open("127.0.0.1", 1935))
    tun = tunnel_status() or {}
    rec("Public tunnel", bool(tun.get("reachable")), str(tun.get("url") or "")[:80])

    # 3. LIVE Studio ---------------------------------------------------------
    if launch and not await_cdp(1):
        launch_tl(REPO)
        cdp = await_cdp(120)
    else:
        cdp = await_cdp(1)
    rec("LIVE Studio debug port", cdp)
    if cdp:
        studio = enter_studio()
        rec("LIVE Studio in Studio view", studio.get("ok"), studio.get("detail") or "")
        if studio.get("ok"):
            rec("LIVE preview enabled", ensure_preview_on())
        tun = tunnel_status() or {}
        sync = sync_overlay_urls(str(tun.get("url") or ""), str(tun.get("token") or ""))
        rec("Overlays point at the live tunnel", sync.get("ok"), sync.get("detail") or "")
        if studio.get("ok"):
            # Only rebuild the scene when it is actually missing its content.
            # A restored/working scene (the user's original arrangement) must be
            # left alone: the staging tool would re-create game/camera sources
            # and overwrite geometry that is already correct.
            have_game = False
            try:
                import lsclient as _ls
                snap = _ls.eval_probe("const s = await " + _ls.SERVICE +
                                      ".source.getCurrentSceneSourceParamsSnapshot() || [];"
                                      "return JSON.stringify(s.map(x => x.type));")
                types = snap.get("value")
                have_game = isinstance(types, str) and '"game"' in types
            except Exception:  # noqa: BLE001
                have_game = False
            if have_game:
                rec("TikTok scene content", True, "already present - left untouched")
            elif camera:
                cam = run_tool(REPO, "livestudio_stage_scene.py",
                               ["--scene", scene, "--game", game_exe(scene)], timeout=300)
                detail = cam.get("detail") or ""
                rec("TikTok portrait scene staged", cam.get("ok"), detail)
                try:
                    obs_request("StartVirtualCam")
                except Exception:  # noqa: BLE001
                    pass
            ok = tl_switch_scene(scene)
            rec(f"LIVE Studio scene -> {scene}", ok)

    # 4. verdict -------------------------------------------------------------
    status = all_status()
    mode = overlay_url_mode() or {}
    ready = bool(
        (status.get("obs") or {}).get("connected")
        and (status.get("tl") or {}).get("cdp")
        and (status.get("overlay") or {}).get("up")
        and (status.get("shim") or {}).get("up")
        and (status.get("relay") or {}).get("up")
        and mode.get("mode") in ("tunnel", "mixed")
        and all(s.get("ok") for s in steps if not s["name"].startswith("LIVE preview"))
    )
    return {
        "ok": ready,
        "ready": ready,
        "game": scene,
        "steps": steps,
        "next": "Everything is staged - press GO LIVE (or the 🚀 button) to start the stream.",
    }
