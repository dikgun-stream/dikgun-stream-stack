import json
import os

APPDATA = os.environ["APPDATA"]
SCENES = os.path.join(APPDATA, "obs-studio", "basic", "scenes")
path = os.path.join(SCENES, "DikGun.json")
j = json.load(open(path, encoding="utf-8"))

print("=== canvases defined in the collection ===")
canvases = j.get("canvases") or []
print("count:", len(canvases))
for c in canvases:
    if isinstance(c, dict):
        print("  name={!r} uuid={} keys={}".format(
            c.get("name"), c.get("uuid"), list(c.keys())))

print()
print("=== which canvas each scene belongs to ===")
# OBS stores the canvas uuid on the scene's settings or as a sibling field
for s in j.get("sources") or []:
    if s.get("id") != "scene":
        continue
    name = s.get("name")
    canvas = (
        s.get("canvas_uuid")
        or (s.get("settings") or {}).get("canvas_uuid")
        or s.get("canvasUuid")
    )
    print("  {:26} canvas={}".format(str(name)[:26], canvas))

print()
print("=== resolution / version ===")
print("  resolution:", j.get("resolution"))
print("  version   :", j.get("version"))
print("  current_program_scene:", j.get("current_program_scene"))
