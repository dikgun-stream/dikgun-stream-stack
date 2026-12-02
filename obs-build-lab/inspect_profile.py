import json
import os

base = os.path.join(
    os.environ["APPDATA"],
    "HotSpot", "StreamDock", "profiles",
    "MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA.sdProfile",
)


def describe(manifest_path, label):
    print("=" * 68)
    print(label, "->", manifest_path)
    if not os.path.isfile(manifest_path):
        print("  MISSING")
        return
    j = json.load(open(manifest_path, encoding="utf-8"))
    print("  Name:", j.get("Name"), "| Pages:", j.get("Pages"))
    acts = j.get("Actions") or {}
    print("  slots used:", len(acts))
    for k in sorted(acts.keys()):
        a = acts[k]
        st = (a.get("States") or [{}])[0]
        path = (a.get("Settings") or {}).get("path", "")
        short = os.path.basename(path) if path else ""
        print("   {:5} {:16} {:36} {:22} {}".format(
            k, str(a.get("Name", ""))[:14], str(a.get("UUID", ""))[:34],
            str(st.get("Title") or "")[:20], short))


describe(os.path.join(base, "manifest.json"), "PAGE 1 (main)")
describe(os.path.join(base, "profiles",
                      "8H3YBY19-GGHR-N6ZG-BWVG-AKGGKZKRV16E.sdProfile",
                      "manifest.json"), "PAGE 2 (admin)")

# what slots does the device actually have? a 15-key device is 5 rows x 3 cols
p1 = json.load(open(os.path.join(base, "manifest.json"), encoding="utf-8"))
keys = list((p1.get("Actions") or {}).keys())
rows = sorted({int(k.split(",")[0]) for k in keys if "," in k})
cols = sorted({int(k.split(",")[1]) for k in keys if "," in k})
print()
print("page1 rows:", rows, "cols:", cols,
      "=> {} cells".format(len(rows) * len(cols)))
print("device:", p1.get("DeviceModel"), p1.get("DeviceUUID"))
