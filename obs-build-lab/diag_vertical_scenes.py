"""Why does the Vertical Scenes dock list 1 scene when the file has 11?

OBS keys sources by name and silently drops duplicates, so a repeated scene name
is the usual reason a scene exists in the file but never appears. This checks for
that, plus missing canvases and malformed scenes.
"""

import json
import os
from collections import Counter

APPDATA = os.environ["APPDATA"]
path = os.path.join(APPDATA, "obs-studio", "basic", "scenes", "DikGun.json")
j = json.load(open(path, encoding="utf-8"))

sources = j.get("sources") or []
names = [s.get("name") for s in sources]
dupes = {n: c for n, c in Counter(names).items() if c > 1 and n}

print("=== duplicate source names (OBS drops these) ===")
if dupes:
    for n, c in dupes.items():
        print("  {!r} x{}".format(n, c))
else:
    print("  none")

print()
print("=== vertical scenes as stored ===")
VERT = "c70dca39-1325-4243-9e11-14d60cb38f29"
vert = [s for s in sources
        if s.get("id") == "scene"
        and (s.get("canvas_uuid") or s.get("canvasUuid")) == VERT]
print("  count:", len(vert))
for s in vert:
    items = (s.get("settings") or {}).get("items") or []
    print("   {:24} items={:2}  uuid_field={}".format(
        str(s.get("name"))[:24], len(items),
        "yes" if s.get("canvas_uuid") else "no"))

print()
print("=== every scene, with its canvas ===")
for s in sources:
    if s.get("id") != "scene":
        continue
    u = s.get("canvas_uuid") or s.get("canvasUuid") or "(none)"
    print("   {:22} {}".format(str(s.get("name"))[:22], u))

print()
print("=== scene_order block ===")
print(json.dumps(j.get("scene_order"), indent=1)[:1500])
