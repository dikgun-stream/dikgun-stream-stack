"""Live/stream/clips/tiktok/rage routes - split out of server.py.

Imports server (safe: by the time this runs every server global is bound) and
copies that namespace in, so these handlers run verbatim against the shared
CONFIG / HUB / OBS / IRC / RAGE / AUTOCLIP state. Helpers and pydantic models
stay in server.py.
"""

import server  # noqa: F401

_globals = {k: getattr(server, k) for k in dir(server) if not k.startswith("__")}
globals().update(_globals)

from fastapi import APIRouter  # noqa: E402

router = APIRouter()


@router.get("/api/rage")
async def rage_state() -> dict:
    return {"ok": True, "state": RAGE.snapshot(),
            "inputs": sorted(RAGE.seen_inputs)}



@router.post("/api/rage/trigger")
async def rage_trigger(body: RageTriggerIn) -> dict:
    state = RAGE.trigger(body.action)
    payload = {"kind": "rage", "state": state, "events": RAGE.events[-2:]}
    await HUB.to_overlays("rage", payload)
    await HUB.to_controls(payload)
    return {"ok": True, "state": state}



@router.post("/api/rage/simulate")
async def rage_simulate(body: RageSimIn) -> dict:
    """Pretend the mic is at `db` for `seconds` - lets the effect be tested
    end-to-end (detector -> websocket -> overlay) without any real audio."""
    asyncio.ensure_future(_rage_simulate(body.db, body.seconds))
    return {"ok": True, "db": body.db, "seconds": body.seconds}



@router.post("/api/rage/config")
async def rage_config(body: RageConfigIn) -> dict:
    if body.mic:
        RAGE.mic = body.mic
    if body.floor_db is not None:
        rage_mod.FLOOR_DB = float(body.floor_db)
    if body.full_db is not None:
        rage_mod.FULL_DB = float(body.full_db)
    if body.rise is not None:
        rage_mod.RISE_PER_SEC = float(body.rise)
    if body.decay is not None:
        rage_mod.DECAY_PER_SEC = float(body.decay)
    return {"ok": True, "mic": RAGE.mic,
            "floor_db": rage_mod.FLOOR_DB, "full_db": rage_mod.FULL_DB,
            "rise": rage_mod.RISE_PER_SEC, "decay": rage_mod.DECAY_PER_SEC}



@router.get("/api/clips")
async def api_clips(game: str | None = None, limit: int = 400) -> dict:
    """Index of local recordings, grouped by the game folder they came from."""
    items = await _all_clips()
    total = len(items)
    if game:
        items = [c for c in items if c["game"].lower() == game.lower()]
    return {
        "root": str(CLIPS_ROOT),
        "mounts": [{"name": l, "path": str(p)} for l, p in CLIP_MOUNTS],
        "available": bool(CLIP_MOUNTS),
        "total": total,
        "count": len(items),
        "games": clip_lib.games(items),
        "clips": items[: max(1, limit)],
    }



@router.get("/api/clips/highlights")
async def api_clip_highlights(source: str = "all", limit: int = 400) -> dict:
    """Playable highlight windows, from laughter, kills, or both.

    Each entry is a window inside a full recording: the player seeks to `start`
    and plays for `len` seconds. Records are never cut on disk -- the source
    files are hundreds of MB to several GB and copying them is not worth it.

    Kills and laughter are different shapes of moment (a kill wants ~20s of
    context, a laugh wants ~70s), so the windows arrive already sized by their
    own scanner and the player simply shuffles them together.
    """
    want = (source or "all").lower()
    clips = await _all_clips()
    by_rel = {c["rel"]: c for c in clips}

    def load(name: str) -> dict:
        path = Path(__file__).with_name(name)
        if not path.is_file():
            return {"files": {}}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {"files": {}}

    out: list[dict] = []
    sources = []
    if want in ("all", "laughter"):
        sources.append(("laughter", load("laughter_index.json"), None))
    if want in ("all", "kills", "kill"):
        sources.append(("kill", load("kill_index.json"), None))
    if want in ("all", "markers"):
        # generic marker scan (Deadlock's red ring). Only high-confidence hits:
        # the 2024 Deadlock clips peak ~0.93 while the 2025 ones peak ~0.60,
        # i.e. the marker changed between versions, so a low bar admits noise.
        markers = load("marker_index.json")
        filtered = {"files": {}}
        for rel, res in (markers.get("files") or {}).items():
            if not isinstance(res, dict):
                continue
            if (res.get("peak") or 0) < 0.75:
                continue
            filtered["files"][rel] = res
        sources.append(("marker", filtered, None))
    if want in ("all", "curated"):
        sources.append(("curated", load("curated_highlights.json"), None))

    # Auto-clipped files: the clipper knows the kill offsets at save time and
    # writes them beside the clip, so these are usable by the promo pipeline
    # without a rescan. Everything else in the pool comes from indexes built by
    # scanning recordings; this is the only source whose moments are known a priori.
    if want in ("all", "kills", "kill", "autoclip", "autoclips"):
        SHORT_TO_FULL = {
            "apex": "Apex Legends", "deadlock": "Deadlock", "bf6": "Battlefield 6",
            "finals": "The Finals", "r6": "Rainbow Six Siege",
        }
        for label, root in CLIP_MOUNTS:
            adir = Path(root) / "AutoClips"
            if not adir.is_dir():
                continue
            for side in sorted(adir.glob("*.json")):
                clip = side.with_suffix(".mp4")
                if not clip.is_file():
                    continue
                try:
                    meta = json.loads(side.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    continue
                dur = float(meta.get("duration") or 0)
                if dur < 5:
                    continue
                g = str(meta.get("game") or "")
                out.append({
                    "rel": f"AutoClips/{clip.name}",
                    "mount": label,
                    "game": SHORT_TO_FULL.get(g.lower(), g),
                    "title": clip.stem,
                    "start": 0.0,
                    "len": round(dur, 2),
                    # `kills` is a COUNT everywhere else in this response (the sort
                    # below multiplies it), so the offsets go in their own field.
                    "kills": len(meta.get("kills") or []) or None,
                    "kill_times": meta.get("kills") or None,
                    "laugh_at": None,
                    "peak": None,
                    "source": "autoclip",
                    "windows": [[0.0, round(dur, 2)]],
                    "label": None,
                })

    scanned = 0
    for label, data, _ in sources:
        if label == "curated":
            # hand-labelled moments use a flat list, not the per-file index shape
            entries = data.get("items") or []
            scanned += len(entries)
            for it in entries:
                rel = str(it.get("rel", "")).replace("\\", "/")
                meta = by_rel.get(rel)
                try:
                    start = float(it["start"])
                    end = float(it["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if end - start < 5:
                    continue
                out.append({
                    "rel": rel,
                    "mount": (meta or {}).get("mount", "videos"),
                    "game": (meta or {}).get("game") or it.get("game", ""),
                    "title": (meta or {}).get("title") or rel.split("/")[-1],
                    "start": round(start, 2),
                    "len": round(end - start, 2),
                    "kills": None,
                    "laugh_at": None,
                    "peak": None,
                    "source": "curated",
                    "windows": [[round(start, 2), round(end, 2)]],
                    "label": it.get("label"),
                })
            continue

        files = data.get("files") or {}
        scanned += len(files)
        for rel, res in files.items():
            meta = by_rel.get(rel)
            if not meta or not isinstance(res, dict) or not res.get("ok"):
                continue
            for seg in res.get("segments") or []:
                try:
                    start = float(seg["start"])
                    end = float(seg["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if end - start < 5:
                    continue

                # The moment itself, not the padded segment: the player seeks
                # here so a clip opens on the action rather than on whatever
                # was on screen when the recording started.
                #
                # The indexes only persist the first and last hit of a segment,
                # not each one, so a dense stretch (Deadlock with 30 hits) is
                # covered by one continuous span rather than invented interior
                # timestamps.
                if label == "laughter":
                    moment_a = seg.get("laugh_at")
                    moment_b = max(float(seg.get("laugh_at") or 0),
                                     float(seg.get("laugh_until") or 0)) or None
                else:
                    moment_a = seg.get("first_at")
                    moment_b = seg.get("last_at")

                spans = []
                if moment_a is not None:
                    spans.append((moment_a, moment_b if moment_b is not None
                                           else moment_a))
                windows = _play_windows(spans, res.get("duration"))

                out.append({
                    "rel": rel,
                    "mount": meta.get("mount", "videos"),
                    "game": meta["game"],
                    "title": meta["title"],
                    "start": round(start, 2),
                    "len": round(end - start, 2),
                    "kills": seg.get("kills") if label != "marker" else seg.get("hits"),
                    "laugh_at": seg.get("laugh_at"),
                    "peak": res.get("peak") or res.get("peak_score"),
                    "source": label,
                    "windows": windows,
                })

    out.sort(key=lambda x: -(x.get("kills") or 0) * 10 - (x.get("laugh_at") or 0))
    by_source = {}
    for e in out:
        by_source[e["source"]] = by_source.get(e["source"], 0) + 1
    return {
        "count": len(out),
        "source": want,
        "scanned": scanned,
        "bySource": by_source,
        "highlights": out[: max(1, limit)],
    }





@router.get("/api/live/status")
async def live_status() -> dict:
    """Is the stream actually up, and what is it showing?

    Exists so other processes -- the Discord bot, monitors -- can tell whether a
    stream is live without talking to OBS themselves and without holding the
    websocket password.
    """
    out = {
        "ok": True,
        "live": False,
        "recording": False,
        "scene": None,
        "title": CONFIG["stream"]["title"],
        "game": CONFIG["stream"]["game"],
        "twitch": "https://twitch.tv/" + str(CONFIG.get("twitch", {}).get("channel", "dikgun")),
        "obs_connected": False,
    }
    try:
        stream = await OBS.request("GetStreamStatus")
        out["live"] = bool(stream.get("outputActive"))
        out["obs_connected"] = True
        out["uptime_ms"] = stream.get("outputDuration", 0)
    except Exception:  # noqa: BLE001
        return out
    try:
        rec = await OBS.request("GetRecordStatus")
        out["recording"] = bool(rec.get("outputActive"))
    except Exception:  # noqa: BLE001
        pass
    try:
        out["scene"] = (await OBS.request("GetCurrentProgramScene")).get("currentProgramSceneName")
    except Exception:  # noqa: BLE001
        pass
    return out



@router.get("/api/stream/info")
async def get_stream_info() -> dict:
    return {
        "title": CONFIG["stream"]["title"],
        "game": CONFIG["stream"]["game"],
        "topic": CONFIG["topic"]["text"],
        "topic_label": CONFIG["topic"].get("label"),
        "tiktok_title": CONFIG["stream"].get("tiktok_title"),
        "tags": CONFIG["stream"].get("tags") or [],
        "streamerbot": _sb_reachable(),
    }



@router.post("/api/stream/info")
async def set_stream_info(body: StreamInfoIn) -> dict:
    """
    Update title / category.

    Both platforms are driven through Streamer.bot rather than by us holding
    Twitch and YouTube OAuth tokens: it already has authorised accounts, and its
    HTTP server exposes DoAction. That keeps credentials in one place.
    """
    if body.title is not None:
        CONFIG["stream"]["title"] = body.title
    if body.game is not None:
        CONFIG["stream"]["game"] = body.game
    if body.tiktok_title is not None:
        CONFIG["stream"]["tiktok_title"] = body.tiktok_title
    if body.tags is not None:
        CONFIG["stream"]["tags"] = body.tags
    topic_changed = False
    if body.topic_text is not None:
        CONFIG["topic"]["text"] = body.topic_text
        topic_changed = True
    if body.topic_label is not None:
        CONFIG["topic"]["label"] = body.topic_label
        topic_changed = True
    save_config(CONFIG)
    await _fanout_config()
    if topic_changed:
        # the topic card on the overlay follows the dashboard immediately
        event = {"kind": "event", "type": "topic", "channel": "topic",
                 "user": CONFIG["topic"].get("label"),
                 "message": CONFIG["topic"]["text"], "ts": time.time()}
        await HUB.to_overlays("topic", event)
        await HUB.to_controls({**event, "source": "stream-info"})

    result: dict = {"ok": True, "title": CONFIG["stream"]["title"],
                    "game": CONFIG["stream"]["game"], "delivered": []}

    if not _sb_reachable():
        result["ok"] = False
        result["hint"] = (
            "Streamer.bot HTTP server not reachable on 127.0.0.1:7474. "
            "In Streamer.bot: Servers/Clients -> HTTP Server -> Start "
            "(or set Settings -> HTTP Server -> Auto Start so it survives restarts). "
            f"Then create an action named '{STREAMERBOT_ACTION}' containing: "
            "Twitch -> Channel -> Set Title with %dashTitle%, and "
            "Twitch -> Channel -> Set Game with %dashGame%. "
            "Do NOT use %title% / %game% - those are Streamer.bot built-ins and "
            "shadow the arguments we send."
        )
        return result

    payload = {
        "action": {"name": STREAMERBOT_ACTION},
        "args": {"dashTitle": CONFIG["stream"]["title"], "dashGame": CONFIG["stream"]["game"]},
    }
    ok, info = await asyncio.to_thread(
        _post_json_sync, f"{STREAMERBOT_HTTP}/DoAction", payload
    )
    result["streamerbot"] = {"ok": ok, "detail": info}
    if not ok:
        result["ok"] = False
        result["hint"] = (
            f"DoAction failed ({info}). The action must be named exactly "
            f"'{STREAMERBOT_ACTION}'."
        )
    return result



@router.post("/api/topic")
async def set_topic(body: TopicIn) -> dict:
    CONFIG["topic"]["text"] = body.text
    CONFIG["topic"]["label"] = body.label
    save_config(CONFIG)
    event = {
        "kind": "event", "type": "topic", "channel": "topic",
        "user": body.label, "message": body.text, "ts": time.time(),
    }
    delivered = await HUB.to_overlays("topic", event)
    await HUB.to_controls({**event, "delivered": delivered})
    return {"ok": True, "delivered": delivered}



@router.post("/api/prep")
async def prep_pipeline() -> dict:
    """Bring the TikTok delivery pipeline up WITHOUT going live.

    Relay + read-only shim + tunnel + repointed LIVE Studio sources. Safe to run
    any time; the deck's go-live calls the same helpers itself.
    """
    relay = await asyncio.to_thread(_ensure_relay)
    pipe = await asyncio.to_thread(_ensure_tiktok_pipeline, True)
    return {"ok": bool(relay.get("ok")), "relay": relay, "pipeline": pipe}



@router.get("/api/relay/state")
async def relay_state() -> dict:
    """Relay health plus which paths OBS is currently publishing."""
    st = {"rtmp": _port_open(1935), "webrtc": _port_open(8889),
          "hls": _port_open(8888), "paths": []}
    if st["webrtc"]:
        try:
            import urllib.request
            with urllib.request.urlopen("http://127.0.0.1:9997/v3/paths/list", timeout=3) as r:
                data = json.loads(r.read().decode())
            for it in data.get("items") or []:
                st["paths"].append({"name": it.get("name"), "ready": it.get("ready"),
                                    "tracks": len(it.get("tracks") or [])})
        except Exception:  # noqa: BLE001
            pass
    return st



@router.post("/api/live")
async def live_control(body: LiveIn) -> dict:
    """
    One-button go-live / go-off across every output.

    Both destinations are fully programmatic:
      * Twitch            -> OBS native stream output
      * YouTube vertical  -> Aitum Vertical hotkey

    The horizontal YouTube output was removed from Aitum Multistream because that
    plugin exposes no start/stop hotkey, so it could never have been part of a
    single-button flow.
    """
    if not OBS.connected:
        raise HTTPException(503, "OBS not connected")

    start = body.action.lower() != "stop"
    vertical_hotkey = "VerticalCanvasDockStartStreaming" if start else "VerticalCanvasDockStopStreaming"

    hotkeys = (await OBS.request("GetHotkeyList")).get("hotkeys", [])
    have_vertical = vertical_hotkey in hotkeys

    plan = [
        f"OBS native stream {'START' if start else 'STOP'}  (Twitch)",
    ]
    plan.append(
        f"trigger {vertical_hotkey}  (YouTube vertical)" if have_vertical
        else "vertical hotkey NOT available"
    )

    if body.prep and start:
        plan.append("ensure relay (mediamtx) + shim/tunnel + repoint LIVE Studio feeds")
    if body.tiktok and start:
        plan.append("arm TikTok pre-live panel (no broadcast)")

    if body.dryRun:
        return {"ok": True, "dryRun": True, "action": body.action,
                "verticalHotkeyAvailable": have_vertical, "plan": plan}

    results = []
    preflight: dict = {}
    if body.prep:
        try:
            relay = await asyncio.to_thread(_ensure_relay) if start else {"ok": _port_open(1935)}
            preflight["relay"] = relay
            results.append(f"relay {'ok' if relay.get('ok') else 'FAILED'}")
        except Exception as exc:  # noqa: BLE001
            preflight["relay"] = {"ok": False, "error": str(exc)[:200]}
            results.append("relay preflight failed")
        if start:
            try:
                pipe = await asyncio.to_thread(_ensure_tiktok_pipeline, True)
                preflight["pipeline"] = pipe
                results.extend(pipe.get("steps") or [])
            except Exception as exc:  # noqa: BLE001
                preflight["pipeline"] = {"error": str(exc)[:200]}
                results.append("pipeline preflight failed")
    try:
        await OBS.request("StartStream" if start else "StopStream")
        results.append("native stream ok")
    except RuntimeError as exc:
        results.append(f"native stream failed: {exc}")

    if have_vertical:
        try:
            await OBS.request("TriggerHotkeyByName", {"hotkeyName": vertical_hotkey})
            results.append("vertical ok")
        except RuntimeError as exc:
            results.append(f"vertical failed: {exc}")

    if body.tiktok and start:
        try:
            arm = await asyncio.to_thread(_tiktok_run, ["livestudio_live.py", "panel"], 120)
            results.append("tiktok armed" if arm.get("ok") else "tiktok arm failed")
            preflight["tiktok"] = {"ok": arm.get("ok"), "out": (arm.get("stdout") or "")[-300:]}
        except Exception as exc:  # noqa: BLE001
            results.append(f"tiktok arm error: {str(exc)[:120]}")

    await HUB.to_controls({"kind": "live", "action": body.action,
                           "results": results, "preflight": preflight})
    return {"ok": True, "action": body.action, "results": results,
            "plan": plan, "preflight": preflight}



@router.post("/api/chat/simulate")
async def chat_simulate(body: ChatSimIn) -> dict:
    """Feed a synthetic chat line through the exact same path as real IRC."""
    await _irc_emit({
        "kind": "event", "type": "chat", "channel": "chat",
        "user": body.user, "message": body.message, "mod": body.mod,
    })
    return {"ok": True, "hints": len(CHAT.unrevealed())}



@router.get("/api/chat/state")
async def chat_state() -> dict:
    return {
        "hints": CHAT.unrevealed(),
        "hintsTotal": len(CONFIG.get("hints", [])),
        "counters": CONFIG.get("counters", {}),
        "poll": CHAT.poll_results(),
    }



@router.post("/api/hints/reveal")
async def hint_reveal(body: HintRevealIn) -> dict:
    """Pop a hint and put it on the topic card so only it appears on stream."""
    hint = CHAT.reveal(body.id)
    if not hint:
        raise HTTPException(404, "no hints in the jar")

    CONFIG["topic"] = {"label": f"Hint from {hint['user']}", "text": hint["text"]}
    save_config(CONFIG)
    event = {"kind": "event", "type": "topic", "channel": "topic",
             "user": CONFIG["topic"]["label"], "message": hint["text"], "ts": time.time()}
    delivered = await HUB.to_overlays("topic", event)
    await HUB.to_controls({**event, "delivered": delivered, "source": "hint"})
    return {"ok": True, "hint": hint, "delivered": delivered}



@router.post("/api/hints/clear")
async def hint_clear(onlyRevealed: bool = False) -> dict:
    n = CHAT.clear_hints(only_revealed=onlyRevealed)
    return {"ok": True, "removed": n, "remaining": len(CHAT.unrevealed())}



@router.post("/api/poll/start")
async def poll_start(body: PollIn) -> dict:
    p = CHAT.start_poll(body.question, body.options)
    ev = {"kind": "event", "type": "poll", "channel": "poll",
          "user": body.question, "message": "|".join(p["options"]), "ts": time.time()}
    await HUB.to_overlays("poll", ev)
    await HUB.to_controls({**ev, "source": "poll"})
    return {"ok": True, "poll": p}



@router.post("/api/poll/end")
async def poll_end() -> dict:
    CHAT.end_poll()
    return {"ok": True, "results": CHAT.poll_results()}



@router.get("/api/tiktok/state")
async def tiktok_state() -> dict:
    """Is TikTok live, which account, and is the overlay tunnel healthy?"""
    r = await asyncio.to_thread(_tiktok_run, ["livestudio_live.py", "status", "--json"], 60)
    state = {}
    for line in (r.get("stdout") or "").splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                state = json.loads(line)
            except Exception:  # noqa: BLE001
                pass
    # tunnel/shim health, read from the shim's own state file
    shim = {"url": None, "token": None}
    sf = TIKTOK_DIR / "tiktok-overlays.json"
    if sf.is_file():
        try:
            d = json.loads(sf.read_text(encoding="utf-8-sig"))
            shim = {"url": d.get("url"), "token": d.get("token")}
        except Exception:  # noqa: BLE001
            pass
    return {"ok": r.get("ok", False), "live": state, "overlays": shim,
            "error": r.get("error") or (None if r.get("ok") else (r.get("stderr") or "")[-300:])}



@router.post("/api/tiktok/live")
async def tiktok_live(body: dict) -> dict:
    """Arm or start the TikTok live via LIVE Studio's own UI.

    action=panel  -> open the pre-live panel and stop (safe)
    action=start  -> open the panel; presses broadcast ONLY when confirm is true
    action=stop   -> end the live (confirm required, same rule)
    """
    action = str(body.get("action") or "panel").lower()
    confirm = bool(body.get("confirm"))
    wait = int(body.get("wait") or 60)
    if action in ("start", "stop"):
        args = ["livestudio_live.py", "start" if action == "start" else "stop"]
        if confirm:
            args.append("--confirm")
        args += ["--wait", str(wait)]
    elif action == "panel":
        args = ["livestudio_live.py", "panel"]
    elif action == "status":
        return await tiktok_state()
    else:
        raise HTTPException(400, f"unknown action {action}")
    r = await asyncio.to_thread(_tiktok_run, args, wait + 90)
    await HUB.to_controls({"kind": "tiktok", "action": action, "ok": r.get("ok")})
    return r



@router.post("/api/tiktok/prep")
async def tiktok_prep(body: dict | None = None) -> dict:
    """Bring up overlay server + shim + tunnel and repoint the Link sources."""
    pages = (body or {}).get("pages") or "chat,alerts,topic,goals"
    ps = TIKTOK_DIR / "start-tiktok-overlays.ps1"
    if not ps.is_file():
        return {"ok": False, "error": f"missing {ps}"}
    try:
        r = await asyncio.to_thread(
            _sp.run,
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps),
             "-Pages", pages],
            capture_output=True, text=True, timeout=300)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}
    return {"ok": r.returncode == 0, "stdout": (r.stdout or "")[-3000:],
            "stderr": (r.stderr or "")[-1500:]}



@router.post("/api/deadlock/grab")
async def deadlock_grab() -> dict:
    path = await grab_game_frame("manual")
    return {"ok": bool(path), "path": path}



@router.get("/api/autoclip/state")
async def autoclip_state() -> dict:
    """What the watcher is doing right now, and the clips it has made."""
    return AUTOCLIP.state()



@router.post("/api/autoclip/enable")
async def autoclip_enable(body: dict) -> dict:
    """Turn the watcher on or off. OBS does not need to restart."""
    on = bool(body.get("enabled"))
    AUTOCLIP.cfg["enabled"] = on
    CONFIG.setdefault("autoclip", {})["enabled"] = on
    save_config(CONFIG)
    return {"ok": True, "enabled": on, "state": AUTOCLIP.state()}



@router.get("/api/yt-chat/state")
async def yt_chat_state() -> dict:
    """YouTube chat poller state, and the config it depends on."""
    yt = CONFIG.get("youtube") or {}
    return {**YT_CHAT_STATE, "videoId": yt.get("videoId") or "",
            "chatEnabled": bool(yt.get("chatEnabled"))}



@router.post("/api/yt-chat/enable")
async def yt_chat_enable(body: dict) -> dict:
    on = bool(body.get("enabled"))
    CONFIG.setdefault("youtube", {})["chatEnabled"] = on
    if body.get("videoId"):
        CONFIG["youtube"]["videoId"] = str(body["videoId"]).strip()
    save_config(CONFIG)
    return {"ok": True, "state": await yt_chat_state()}



@router.get("/api/deadlock/state")
async def deadlock_state() -> dict:
    return {"ok": True, "state": _dl()}


DL_FIELDS = ("boon", "souls", "spirit", "gun", "vitality",
             "kills", "assists", "damage")



@router.post("/api/deadlock/state")
async def deadlock_set(body: DeadlockStatsIn) -> dict:
    state = _dl()
    for field in DL_FIELDS:
        value = getattr(body, field, None)
        if value is not None:
            state[field] = max(0, int(value))
    # boon / souls are the only ones worth showing in config-driven places
    save_config(CONFIG)
    await _dl_broadcast()
    return {"ok": True, "state": state}



@router.post("/api/deadlock/increment")
async def deadlock_increment(body: DeadlockIncrementIn) -> dict:
    """Bump a stat -- this is the deck button path (kill, assist, ...)."""
    if body.field not in DL_FIELDS:
        raise HTTPException(400, f"field must be one of {', '.join(DL_FIELDS)}")
    state = _dl()
    state[body.field] = max(0, int(state.get(body.field, 0)) + int(body.by))
    save_config(CONFIG)
    await _dl_broadcast()
    return {"ok": True, "field": body.field, "value": state[body.field], "state": state}



@router.post("/api/deadlock/item")
async def deadlock_add_item(body: DeadlockItemIn) -> dict:
    state = _dl()
    items = state["items"]
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "item name required")
    items.append({"name": name[:48], "icon": body.icon})
    if len(items) > MAX_ITEMS:
        state["items"] = items[-MAX_ITEMS:]
    save_config(CONFIG)
    await _dl_broadcast()
    return {"ok": True, "items": state["items"]}



@router.delete("/api/deadlock/item")
async def deadlock_pop_item() -> dict:
    state = _dl()
    if state["items"]:
        state["items"].pop()
        save_config(CONFIG)
        await _dl_broadcast()
    return {"ok": True, "items": state["items"]}



@router.post("/api/deadlock/reset")
async def deadlock_reset() -> dict:
    prev = _dl()
    CONFIG["deadlock"] = {"boon": 0, "souls": 0, "spirit": 0, "gun": 0,
                          "vitality": 0, "kills": 0, "assists": 0, "damage": 0,
                          "damage_total": 0, "damage_life": 0, "damage_in": 0,
                          "last_deaths": None,
                          "items": [],
                          # keep identity, start a fresh win/loss session now
                          "account_id": prev.get("account_id", 0),
                          "session_start": int(time.time()),
                          "wins": 0, "losses": 0, "last_result": None}
    save_config(CONFIG)
    await _dl_broadcast()
    return {"ok": True, "state": CONFIG["deadlock"]}



@router.post("/api/deadlock/sync")
async def deadlock_sync(body: DeadlockSyncIn) -> dict:
    state = _dl()
    if body.account_id is not None:
        state["account_id"] = int(body.account_id)
    if body.reset_session or not state.get("session_start"):
        state["session_start"] = int(time.time())
    return await dl_sync()



@router.post("/api/overlay/clear")
async def overlay_clear(body: ClearIn) -> dict:
    """Wipe stale content from live overlays without reloading OBS sources.

    Matters for the vertical canvases: their browser sources cannot be reached
    through obs-websocket, so broadcasting is the only way to clear them.
    """
    channels = ["chat", "topic", "alerts"] if body.channel == "all" else [body.channel]
    if "topic" in channels:
        CONFIG["topic"] = {"label": "Now Playing", "text": ""}
        save_config(CONFIG)

    delivered: dict[str, int] = {}
    for ch in channels:
        delivered[ch] = await HUB.to_overlays(ch, {"kind": "clear", "channel": ch,
                                                   "ts": time.time()})
    # Overlay pages that were already open before the 'clear' handler existed will
    # ignore that message, so also re-push config -- every overlay already knows
    # how to apply it, and for topic an empty text hides the card.
    for ch in channels:
        await HUB.to_overlays(ch, {"kind": "config", "config": _redact_config(CONFIG)})
    return {"ok": True, "cleared": channels, "delivered": delivered}



@router.get("/api/input/state")
async def input_state() -> dict:
    """Current held keys, used by the overlay to seed itself on load."""
    return {"available": _INPUT is not None,
            "pressed": _INPUT.snapshot() if _INPUT else {}}



@router.post("/api/input/simulate")
async def input_simulate(body: InputSimIn) -> dict:
    """Push a synthetic key event, for testing the overlay without a keyboard."""
    await HUB.to_overlays("input", {"kind": "input", "type": "key",
                                    "key": body.key, "down": body.down, "ts": time.time()})
    return {"ok": True, "key": body.key, "down": body.down}



@router.get("/api/viewers")
async def api_viewers() -> dict:
    """How many people are watching, by source.

    Each entry carries a `state` so the UI can tell "nobody is watching" apart
    from "we cannot know": a monitor that shows 0 when it simply failed is worse
    than one that admits it does not know.
    """
    cfg = CONFIG.get("viewers") or {}
    twitch_cfg = CONFIG.get("twitch") or {}
    yt_cfg = CONFIG.get("youtube") or {}

    sources = []

    # ---- Twitch
    login = str(twitch_cfg.get("channel") or "").strip()
    if login:
        try:
            tw = await asyncio.to_thread(_twitch_viewers_sync, login)
            sources.append({
                "id": "twitch",
                "label": "TWITCH",
                "live": tw["live"],
                "viewers": tw["viewers"],
                "state": "ok" if tw["live"] else "offline",
                "game": tw["game"],
            })
        except Exception as exc:  # noqa: BLE001
            sources.append({"id": "twitch", "label": "TWITCH", "live": None,
                            "viewers": None, "state": "error",
                            "detail": str(exc)[:120]})
    else:
        sources.append({"id": "twitch", "label": "TWITCH", "live": None,
                        "viewers": None, "state": "unconfigured"})

    # ---- YouTube (horizontal + vertical)
    api_key = str(cfg.get("youtubeApiKey") or "").strip()
    videos = {
        "youtube": ("YOUTUBE", yt_cfg.get("videoId")),
        "vertical": ("VERTICAL", yt_cfg.get("verticalVideoId")),
    }
    for key, (label, vid) in videos.items():
        vid = str(vid or "").strip()
        if not api_key:
            sources.append({"id": key, "label": label, "live": None,
                            "viewers": None, "state": "no-api-key"})
        elif not vid:
            sources.append({"id": key, "label": label, "live": None,
                            "viewers": None, "state": "no-video-id"})
        else:
            try:
                yt = await asyncio.to_thread(_youtube_viewers_sync, vid, api_key)
                sources.append({
                    "id": key, "label": label, "live": yt["live"],
                    "viewers": yt["viewers"],
                    "state": "ok" if yt["live"] else "offline",
                })
            except Exception as exc:  # noqa: BLE001
                sources.append({"id": key, "label": label, "live": None,
                                "viewers": None, "state": "error",
                                "detail": str(exc)[:120]})

    known = [x["viewers"] for x in sources
             if x["state"] == "ok" and isinstance(x.get("viewers"), int)]
    return {
        "ok": True,
        "sources": sources,
        "total": sum(known) if known else None,
        "known": len(known),
    }



@router.get("/api/twitch/categories")
async def twitch_categories(q: str = "") -> dict:
    """Search Twitch categories. The name returned is what Twitch itself calls it,
    which is what makes the category actually land in the right bucket."""
    q = (q or "").strip()
    if len(q) < 2:
        return {"ok": True, "query": q, "results": []}
    try:
        results = await asyncio.to_thread(_category_search_sync, q)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"category search failed: {exc}") from exc
    return {"ok": True, "query": q, "results": results}


