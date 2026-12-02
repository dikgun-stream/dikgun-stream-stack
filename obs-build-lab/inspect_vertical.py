"""Why are the vertical scenes not in the Vertical Canvas dock?

The scenes exist in the collection with canvas_uuid
c70dca39-1325-4243-9e11-14d60cb38f29. If that does not match a canvas the
plugin actually defines, the scenes load but are never attached to any canvas,
so the dock shows nothing - which is the reported symptom.
"""

import json
import os

APPDATA = os.environ["APPDATA"]
path = os.path.join(APPDATA, "obs-studio", "basic", "scenes", "DikGun.json")
j = json.load(open(path, encoding="utf-8"))

print("=== raw 'canvases' block ===")
print(json.dumps(j.get("canvases"), indent=2)[:2000])

print()
print("=== canvas uuids referenced by scenes ===")
from collections import Counter
c = Counter()
for s in j.get("sources") or []:
    if s.get("id") != "scene":
        continue
    u = s.get("canvas_uuid") or s.get("canvasUuid")
    c[u] += 1
for u, n in c.items():
    print("  {}  -> {} scenes".format(u, n))

print()
print("=== vertical canvas config files on disk ===")
for sub in ("plugin_config", "modules", "basic"):
    d = os.path.join(APPDATA, "obs-studio", sub)
    if not os.path.isdir(d):
        continue
    for root, dirs, files in os.walk(d):
        if "vertical" in root.lower():
            print("  dir:", root)
            for f in files[:10]:
                print("     ", f)
            break
