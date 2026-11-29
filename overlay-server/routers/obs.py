"""OBS proxy routes - split out of server.py.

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


@router.get("/api/obs/scenes")
async def obs_scenes() -> dict:
    try:
        return await OBS.scenes()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc



@router.post("/api/obs/scene")
async def obs_set_scene(body: SceneIn) -> dict:
    try:
        await OBS.set_scene(body.name)
        return {"ok": True, "scene": body.name}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc



@router.get("/api/obs/stats")
async def obs_stats() -> dict:
    if not OBS.connected:
        raise HTTPException(503, "OBS not connected")
    return await OBS.stats()



@router.post("/api/obs/stream")
async def obs_stream(body: ActionIn) -> dict:
    mapping = {"start": "StartStream", "stop": "StopStream", "toggle": "ToggleStream"}
    try:
        await OBS.request(mapping[body.action])
        return {"ok": True, "action": body.action}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc



@router.post("/api/obs/record")
async def obs_record(body: ActionIn) -> dict:
    mapping = {"start": "StartRecord", "stop": "StopRecord", "toggle": "ToggleRecord"}
    try:
        await OBS.request(mapping[body.action])
        return {"ok": True, "action": body.action}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc



@router.get("/api/obs/sources")
async def obs_sources(scene: str) -> dict:
    try:
        data = await OBS.request("GetSceneItemList", {"sceneName": scene})
        items = [
            {
                "name": i.get("sourceName"),
                "id": i.get("sceneItemId"),
                "visible": bool(i.get("sceneItemEnabled")),
            }
            for i in data.get("sceneItems", [])
        ]
        return {"scene": scene, "sources": items}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc



@router.post("/api/obs/source_visibility")
async def obs_visibility(body: VisibilityIn) -> dict:
    try:
        item = await OBS.request("GetSceneItemId", {"sceneName": body.scene, "sourceName": body.source})
        await OBS.request(
            "SetSceneItemEnabled",
            {"sceneName": body.scene, "sceneItemId": item["sceneItemId"], "sceneItemEnabled": body.visible},
        )
        return {"ok": True, "scene": body.scene, "source": body.source, "visible": body.visible}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc



@router.get("/api/obs/audio")
async def obs_audio() -> dict:
    if not OBS.connected:
        raise HTTPException(503, "OBS not connected")
    # GetInputVolume answers for any input, so filter by kind or we list cameras
    # and captures as if they were faders.
    AUDIO_KINDS = (
        "wasapi_output_capture", "wasapi_input_capture", "wasapi_process_output_capture",
        "coreaudio_input_capture", "coreaudio_output_capture",
        "ffmpeg_source", "vlc_source", "dshow_input",
    )
    inputs = (await OBS.request("GetInputList")).get("inputs", [])
    out = []
    for inp in inputs:
        name = inp.get("inputName")
        kind = inp.get("inputKind", "")
        if not kind.startswith(AUDIO_KINDS):
            continue
        try:
            vol = await OBS.request("GetInputVolume", {"inputName": name})
            mute = await OBS.request("GetInputMute", {"inputName": name})
        except RuntimeError:
            continue          # not an audio-capable source
        db = vol.get("inputVolumeDb", 0.0)
        out.append({
            "name": name,
            "volumeDb": -60.0 if db < -60 else round(db, 1),
            "muted": bool(mute.get("inputMuted")),
        })
    out.sort(key=lambda x: x["name"])
    return {"sources": out}



@router.post("/api/obs/audio")
async def obs_audio_set(body: AudioSetIn) -> dict:
    if not OBS.connected:
        raise HTTPException(503, "OBS not connected")
    try:
        if body.volume_db is not None:
            await OBS.request("SetInputVolume", {
                "inputName": body.source, "inputVolumeDb": float(body.volume_db)
            })
        if body.muted is not None:
            await OBS.request("SetInputMute", {
                "inputName": body.source, "inputMuted": bool(body.muted)
            })
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"ok": True, "source": body.source}



@router.post("/api/panic")
async def panic() -> dict:
    """Mute the mic and cut to the BRB scene. One button, no thinking required."""
    if not OBS.connected:
        raise HTTPException(503, "OBS not connected")
    did = []
    for src in CONFIG["panic"]["muteSources"]:
        try:
            await OBS.request("SetInputMute", {"inputName": src, "inputMuted": True})
            did.append(f"muted {src}")
        except RuntimeError:
            pass
    try:
        await OBS.set_scene(CONFIG["panic"]["scene"])
        did.append(f"scene -> {CONFIG['panic']['scene']}")
    except RuntimeError as exc:
        did.append(f"scene failed: {exc}")
    await HUB.to_controls({"kind": "panic", "detail": did})
    return {"ok": True, "did": did}


