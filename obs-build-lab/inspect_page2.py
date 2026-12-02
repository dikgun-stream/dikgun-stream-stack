import json
import os
import sys

base = os.path.join(
    os.environ["APPDATA"],
    "HotSpot", "StreamDock", "profiles",
    "MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA.sdProfile",
)
page2 = os.path.join(
    base, "Images", "profiles",
    "8H3YBY19-GGHR-N6ZG-BWVG-AKGGKZKRV16E.sdProfile",
)

print("page2 dir exists:", os.path.isdir(page2))
if os.path.isdir(page2):
    print("files:", os.listdir(page2))

    man = os.path.join(page2, "manifest.json")
    if os.path.isfile(man):
        j = json.load(open(man, encoding="utf-8"))
        print("Name:", j.get("Name"))
        acts = j.get("Actions") or {}
        print("slots used:", len(acts))
        print("keys:", ", ".join(sorted(acts.keys())))
        print()
        for k in sorted(acts.keys()):
            a = acts[k]
            st = (a.get("States") or [{}])[0]
            print("  {:5} {:18} {:36} title={!r}".format(
                k, str(a.get("Name", ""))[:16], str(a.get("UUID", ""))[:34],
                st.get("Title") or ""))
    else:
        print("no manifest.json in page2")

# also check the top-level backup to see if it differs
bak = os.path.join(base, "manifest.json.A.bak")
if os.path.isfile(bak):
    b = json.load(open(bak, encoding="utf-8"))
    print()
    print("backup Name:", b.get("Name"), "slots:", len(b.get("Actions") or {}))
