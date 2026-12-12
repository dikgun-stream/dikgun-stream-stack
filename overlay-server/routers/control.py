"""Control routes (status / config / events / checklists)

This module was split out of server.py. It imports server (safe: by the time
this runs, server.py has bound every global) and copies that namespace in, so
the handlers below run verbatim against the shared CONFIG/HUB/OBS/... state.
"""

import server  # noqa: F401  (namespace injection, then routers use its globals)

_globals = {k: getattr(server, k) for k in dir(server) if not k.startswith("__")}
globals().update(_globals)

from fastapi import APIRouter, HTTPException, Request  # noqa: E402

router = APIRouter()


@router.get("/api/deck")
async def deck_web(request: Request, action: str = "", k: str = "") -> dict:
    """Deck buttons arrive as built-in Website-action GETs.

    The dock's hotkey action drops modifiers unreliably (observed: a
    Ctrl+Shift+Option key arriving as WIN+key or SHIFT+key depending on the
    press), but its Website action is deterministic. Every primary key opens
    this URL; the server runs the same _deck_run the hotkey bridge used.

    `dry=1` validates the route without executing the action (for tests - some
    actions start streams or re-arrange windows).
    """
    if k != DECK_KEY:
        raise HTTPException(403, "bad key")
    if action not in _DECK_ACTIONS.values():
        raise HTTPException(400, f"unknown action {action!r}")
    dry = request.query_params.get("dry") == "1"
    log.info("deck web %s%s", action, " (dry)" if dry else "")
    if not dry:
        asyncio.ensure_future(_deck_run(action))
    return {"ok": True, "action": action, "dry": dry}


@router.get("/api/status")
async def status() -> dict:
    counts = await HUB.counts()
    return {
        "ok": True,
        "serverTime": time.time(),
        "overlays": counts,
        "controls": len(HUB.controls),
        "obs": {
            "connected": OBS.connected,
            "url": OBS.url,
            "lastError": OBS.last_error,
        },
        "twitch": {
            "enabled": IRC is not None,
            "channel": IRC.channel if IRC else None,
            "connected": IRC.connected if IRC else False,
            "lastError": IRC.last_error if IRC else None,
        },
    }




@router.get("/api/checklists")
async def get_checklists() -> dict:
    lists = _checklists()
    summary = {}
    for key, items in lists.items():
        done = sum(1 for i in items if i.get("done"))
        summary[key] = {"done": done, "total": len(items)}
    return {"lists": lists, "summary": summary}


@router.post("/api/checklists/toggle")
async def toggle_checklist(body: dict) -> dict:
    """body: {"list": "startup", "id": "startup-3", "done": true}"""
    key = str(body.get("list", ""))
    item_id = str(body.get("id", ""))
    lists = _checklists()
    if key not in lists:
        raise HTTPException(400, f"unknown list '{key}'")
    for item in lists[key]:
        if item.get("id") == item_id:
            item["done"] = bool(body.get("done", not item.get("done")))
            save_config(CONFIG)
            return {"ok": True, "list": key, "id": item_id, "done": item["done"]}
    raise HTTPException(404, f"no item '{item_id}' in '{key}'")


@router.post("/api/checklists/reset")
async def reset_checklist(body: dict) -> dict:
    """body: {"list": "startup"} - unticks everything for the next session."""
    key = str(body.get("list", ""))
    lists = _checklists()
    if key not in lists:
        raise HTTPException(400, f"unknown list '{key}'")
    for item in lists[key]:
        item["done"] = False
    save_config(CONFIG)
    return {"ok": True, "list": key, "count": len(lists[key])}




@router.get("/api/config")
async def get_config() -> dict:
    return CONFIG


@router.put("/api/config")
async def put_config(body: ConfigIn) -> dict:
    # Mutate in place: ChatEngine / the IRC hook hold a reference to this dict,
    # so rebinding the global would leave them pointing at a stale copy.
    merged = _deep_merge(CONFIG, body.config)
    CONFIG.clear()
    CONFIG.update(merged)
    save_config(CONFIG)
    for ch in ("alerts", "goals", "labels", "starting-soon", "chat"):
        await HUB.to_overlays(ch, {"kind": "config", "config": _redact_config(CONFIG)})
    return {"ok": True, "config": CONFIG}




@router.post("/api/event")
async def post_event(body: EventIn) -> dict:
    return await _dispatch(
        body.type.lower(), body.user, body.amount, body.message, body.channel
    )




@router.get("/api/hook")
async def get_hook(
    type: str = "test",
    user: str = "unknown",
    amount: str | None = None,
    message: str = "",
    channel: str | None = None,
) -> dict:
    """
    GET entry point.

    Exists because Streamer.bot's native `Core -> Network -> Fetch URL` sub-action
    only supports GET. That lets the follow alert be wired with no C#, no
    assembly references, and no POST support required.

        /api/hook?type=follow&user=%user%
    """
    amt: Any = amount
    if isinstance(amount, str) and amount.isdigit():
        amt = int(amount)
    return await _dispatch(type.lower(), user, amt, message, channel)


