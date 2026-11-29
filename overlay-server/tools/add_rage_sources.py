"""Add the Super Saiyan overlay to OBS as browser sources - on both canvases.

The vertical scenes are not plain OBS scenes: they live on Aitum Vertical's own
canvas, identified by a canvas UUID in the scene collection. obs-websocket's
CreateInput / CreateSceneItem accept `canvasUuid`, so one source goes on the main
canvas (landscape 1920x1080) and another on the vertical canvas (1080x1920).

Idempotent: re-running only adds what is missing.

    python add_rage_sources.py            # add
    python add_rage_sources.py --remove   # take it back out
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import obs_client  # noqa: E402
import server  # noqa: E402

LAND = ("OVL_Rage", "http://127.0.0.1:7475/overlay/rage?sfx=1", 1920, 1080)
PORT = ("OVL_Rage_V", "http://127.0.0.1:7475/overlay/rage?layout=portrait&sfx=1", 1080, 1920)


def collection_scenes() -> tuple[dict[str, list[str]], Path]:
    """{canvas_uuid_or_'main': [scene names]} straight from the collection file."""
    base = Path(os.environ["APPDATA"]) / "obs-studio" / "basic" / "scenes"
    # the active collection name is in the OBS config; fall back to DikGun
    active = "DikGun"
    try:
        ini = (Path(os.environ["APPDATA"]) / "obs-studio" / "user.ini").read_text(
            encoding="utf-8", errors="replace")
        for line in ini.splitlines():
            if line.startswith("SceneCollection="):
                active = line.split("=", 1)[1].strip()
                break
    except Exception:  # noqa: BLE001
        pass
    path = base / f"{active}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    groups: dict[str, list[str]] = {}
    for src in data.get("sources", []):
        if src.get("id") != "scene":
            continue
        canvas = src.get("canvas_uuid") or src.get("canvas") or "main"
        groups.setdefault(canvas, []).append(str(src.get("name")))
    return groups, path


async def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args(argv)

    groups, path = collection_scenes()
    # every scene carries a canvas_uuid, including the main canvas, so pick the
    # target canvases by their scene naming instead of assuming "main"
    land_uuid = next((u for u, names in groups.items()
                      if any(n.startswith("GAME_") for n in names)), None)
    land_scenes = [n for n in groups.get(land_uuid, []) if n.startswith("GAME_")]
    vertical = [(u, [n for n in names if n.startswith("V_GAME_")])
                for u, names in groups.items()
                if u != land_uuid and any(n.startswith("V_GAME_") for n in names)]
    vertical = [(u, names) for u, names in vertical if names]
    print(f"  collection: {path.name}")
    print(f"  landscape canvas {str(land_uuid)[:8]}: {land_scenes}")
    for uuid, names in vertical:
        print(f"  vertical  canvas {uuid[:8]}: {names}")
    if not land_scenes:
        print("  no GAME_* scenes found - nothing to do")
        return 2

    c = obs_client.OBSClient("ws://127.0.0.1:4455", password=server.obs_password())
    task = asyncio.create_task(c.run())
    for _ in range(40):
        await asyncio.sleep(0.3)
        if c.connected:
            break
    if not c.connected:
        print("  OBS not connected")
        return 2
    current = (await c.request("GetCurrentProgramScene")).get("currentProgramSceneName")

    jobs: list[tuple[str, str, int, int, list[str], str | None]] = [
        (*LAND, land_scenes, None),
    ]
    for uuid, v_scenes in vertical:
        jobs.append((*PORT, v_scenes, uuid))

    for name, url, w, h, scenes, canvas_uuid in jobs:
        if args.remove:
            for scene in scenes:
                data = {"sceneName": scene, "sourceName": name}
                if canvas_uuid:
                    data["canvasUuid"] = canvas_uuid
                try:
                    item = await c.request("GetSceneItemId", data)
                    await c.request("RemoveSceneItem",
                                    {**data, "sceneItemId": item["sceneItemId"]})
                    print(f"  removed {name} from {scene}")
                except Exception:  # noqa: BLE001
                    pass
            continue

        settings = {"url": url, "width": w, "height": h, "fps": 30,
                    "reroute_audio": True, "restart_when_active": False,
                    "shutdown": False, "css": ""}
        create = {"inputName": name, "inputKind": "browser_source",
                  "inputSettings": settings, "sceneItemEnabled": False,
                  "sceneName": scenes[0]}
        if canvas_uuid:
            create["canvasUuid"] = canvas_uuid
        try:
            await c.request("CreateInput", create)
            print(f"  created input {name}" + (f" on canvas {canvas_uuid[:8]}" if canvas_uuid else ""))
        except Exception as exc:  # noqa: BLE001
            print(f"  {name}: exists or refused ({str(exc)[:70]}) - syncing settings")
            upd = {"inputName": name, "inputSettings": settings, "overlay": True}
            if canvas_uuid:
                upd["canvasUuid"] = canvas_uuid
            await c.request("SetInputSettings", upd)
        vol = {"inputName": name, "inputVolumeMul": 0.35}
        if canvas_uuid:
            vol["canvasUuid"] = canvas_uuid
        try:
            await c.request("SetInputVolume", vol)
        except Exception:  # noqa: BLE001
            pass

        for scene in scenes:
            data = {"sceneName": scene, "sourceName": name}
            if canvas_uuid:
                data["canvasUuid"] = canvas_uuid
            try:
                await c.request("GetSceneItemId", data)
                print(f"  {scene}: already has {name}")
                continue
            except Exception:  # noqa: BLE001
                pass
            if not canvas_uuid:  # only the main canvas can be made program
                await c.request("SetCurrentProgramScene", {"sceneName": scene})
                await asyncio.sleep(0.15)
            await c.request("CreateSceneItem", {**data, "sceneItemEnabled": True})
            print(f"  {scene}: added {name}")

    if current:
        await c.request("SetCurrentProgramScene", {"sceneName": current})
        print(f"  restored program scene: {current}")
    task.cancel()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
