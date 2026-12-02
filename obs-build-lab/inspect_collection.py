import json
import os
import sys

APPDATA = os.environ["APPDATA"]
SCENES = os.path.join(APPDATA, "obs-studio", "basic", "scenes")

target = sys.argv[1] if len(sys.argv) > 1 else "DikGun.json"
path = os.path.join(SCENES, target)

print("file:", path)
print("size:", round(os.path.getsize(path) / 1024, 1), "KB")
print()

try:
    j = json.load(open(path, encoding="utf-8"))
except Exception as exc:
    print("!! INVALID JSON:", exc)
    raise SystemExit(1)

sources = j.get("sources") or []
scenes = [s for s in sources if s.get("id") == "scene"]
groups = [s for s in sources if s.get("id") == "group"]
groupset = j.get("groups") or []

print("top-level keys:", list(j.keys()))
print("sources total :", len(sources))
print("scenes        :", len(scenes))
print("groups        :", len(groupset))
print()

print("scene names:")
for s in scenes:
    items = s.get("settings", {}).get("items") or []
    print("  {:34} {} items".format(str(s.get("name"))[:34], len(items)))

print()
cur = j.get("current_scene")
print("current_scene in file:", cur)
print("preview in file      :", j.get("preview_scene"))

# what a healthy collection had, from the README/notes
expect_prefixes = ("GAME_", "SHOW_", "SCREEN_", "CODE_", "JC_")
print()
print("prefix breakdown:")
from collections import Counter
c = Counter()
for s in scenes:
    n = str(s.get("name") or "")
    c[n.split("_")[0] + "_"] += 1
for k, v in sorted(c.items()):
    print("  {:10} {}".format(k, v))
