"""Apply a 'Gamma 1' colour lift to the Tarkov game capture.

RivaTuner's Day profile brightens the MONITOR output, which OBS never sees -
so the stream stays dark while the player's screen is readable. This tool adds
the same kind of lift as an OBS Color Correction filter on the capture source,
which is the only place the stream output can be brightened.

Works both ways:
  * OBS running: talks to obs-websocket (SetSourceFilterSettings).
  * OBS closed : edits the scene collection JSON directly (picked up on launch).

    python tarkov_brightness.py --set "0.12,-0.04,0.06,0.08"   # b,contrast,sat,gamma
    python tarkov_brightness.py --status
    python tarkov_brightness.py --off / --on
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

SOURCE = "SRC_Capture_Tarkov"
FILTER = "RT Gamma"
# gamma-first: additive brightness lifts the blacks and reads as a grey
# film; gamma raises the shadows while keeping 0 at 0.
DEFAULTS = {"brightness": 0.0, "contrast": 0.06, "saturation": 0.10, "gamma": 0.35}

COLLECTION = Path(os.environ["APPDATA"]) / "obs-studio" / "basic" / "scenes" / "DikGun.json"
REPO_COPY = Path(__file__).resolve().parent.parent / "obs" / "scenes" / "DikGun.json"


def filter_obj(values: dict, enabled: bool = True) -> dict:
    return {
        "name": FILTER,
        "id": "color_filter_v2",
        "versioned_id": "color_filter_v2",
        "settings": {
            "brightness": float(values.get("brightness", 0.0)),
            "contrast": float(values.get("contrast", 0.0)),
            "saturation": float(values.get("saturation", 0.0)),
            "hue_shift": 0.0,
            "opacity": 1.0,
            "color": 4294967295,          # white (ABGR)
            "key_color": 4278255360,      # green
            "key_color_type": "green",
            "key_color_similarity": 80,
            "key_color_smoothness": 80,
            "brightness_luma": True,
            "gamma": float(values.get("gamma", 0.0)),
        },
        "enabled": enabled,
    }


def patch_collection(path: Path, values: dict, enabled: bool) -> bool:
    data = json.loads(path.read_text(encoding="utf-8"))
    for src in data.get("sources", []):
        if src.get("name") != SOURCE:
            continue
        filters = src.setdefault("filters", [])
        existing = next((f for f in filters if f.get("name") == FILTER), None)
        if existing:
            existing["settings"].update(filter_obj(values, enabled)["settings"])
            existing["enabled"] = enabled
        else:
            filters.append(filter_obj(values, enabled))
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"  {path.name}: {SOURCE} now has '{FILTER}' (enabled={enabled})")
        return True
    print(f"  {SOURCE} not found in {path.name}")
    return False


async def via_websocket(values: dict, enabled: bool) -> bool:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "overlay-server"))
    import obs_client
    import server

    c = obs_client.OBSClient("ws://127.0.0.1:4455", password=server.obs_password())
    t = asyncio.create_task(c.run())
    for _ in range(40):
        await asyncio.sleep(0.3)
        if c.connected:
            break
    if not c.connected:
        t.cancel()
        return False
    try:
        try:
            await c.request("GetSourceFilter", {"sourceName": SOURCE, "filterName": FILTER})
        except Exception:
            await c.request("CreateSourceFilter", {"sourceName": SOURCE, "filterName": FILTER,
                                                   "filterKind": "color_filter_v2",
                                                   "filterSettings": filter_obj(values, enabled)["settings"]})
        await c.request("SetSourceFilterSettings", {"sourceName": SOURCE, "filterName": FILTER,
                                                    "filterSettings": filter_obj(values, enabled)["settings"]})
        await c.request("SetSourceFilterEnabled", {"sourceName": SOURCE, "filterName": FILTER,
                                                   "filterEnabled": enabled})
        print(f"  OBS (live): {SOURCE} -> '{FILTER}' set (enabled={enabled})")
    finally:
        t.cancel()
    return True


def status() -> None:
    for path in (COLLECTION, REPO_COPY):
        if not path.is_file():
            print(f"  {path.name}: absent")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for src in data.get("sources", []):
            if src.get("name") == SOURCE:
                f = next((x for x in src.get("filters", []) if x.get("name") == FILTER), None)
                if f:
                    s = f.get("settings", {})
                    print(f"  {path.name}: {FILTER} enabled={f.get('enabled')} "
                          f"brightness={s.get('brightness')} contrast={s.get('contrast')} "
                          f"saturation={s.get('saturation')} gamma={s.get('gamma')}")
                else:
                    print(f"  {path.name}: no '{FILTER}' on {SOURCE}")
                return
        print(f"  {path.name}: source {SOURCE} not found")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", help="brightness,contrast,saturation,gamma (e.g. 0.12,-0.04,0.06,0.08)")
    ap.add_argument("--on", action="store_true")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()

    if args.status:
        status()
        return 0

    values = dict(DEFAULTS)
    if args.set:
        parts = [float(x) for x in args.set.split(",")]
        if len(parts) != 4:
            print("  --set needs 4 comma values: brightness,contrast,saturation,gamma")
            return 2
        values = {"brightness": parts[0], "contrast": parts[1],
                  "saturation": parts[2], "gamma": parts[3]}
    enabled = False if args.off else True

    if asyncio.run(via_websocket(values, enabled)):
        return 0
    ok = patch_collection(COLLECTION, values, enabled)
    if REPO_COPY.is_file():
        patch_collection(REPO_COPY, values, enabled)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
