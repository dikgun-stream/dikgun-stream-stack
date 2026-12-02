"""Copy the live Stream Dock profile into the repo and add a BOT button.

The installed profile lives under %APPDATA%\\HotSpot\\StreamDock\\profiles and is
a folder tree, not a single file:

    <profile>/
        manifest.json              page 1
        Images/                    page 1 icons
        profiles/<page2>.sdProfile/
            manifest.json          page 2
            Images/                page 2 icons

Absolute paths to .bat files are baked into the manifests, which is why an
installer is needed rather than just copying the folder: those paths have to be
rewritten for wherever the repo actually sits.
"""

import json
import os
import shutil

APPDATA = os.environ["APPDATA"]
SRC = os.path.join(APPDATA, "HotSpot", "StreamDock", "profiles",
                   "MRX4M90L-GH25-1C1J-QU4E-HBQZCSII3GQA.sdProfile")
REPO = r"C:\Users\JR\Documents\deepseek-harness\default-workspace\dikgun-stream"
DST = os.path.join(REPO, "streamdeck", "profile", "DikGun Stream.sdProfile")

PAGE2 = "8H3YBY19-GGHR-N6ZG-BWVG-AKGGKZKRV16E.sdProfile"

# where the new button goes on the admin page (empty slot, next to DEV MODE)
BOT_SLOT = "3,1"


def copy_tree():
    if os.path.isdir(DST):
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST)
    print("copied profile ->", DST)


def add_bot_button():
    path = os.path.join(DST, "profiles", PAGE2, "manifest.json")
    j = json.load(open(path, encoding="utf-8"))
    acts = j.setdefault("Actions", {})

    if BOT_SLOT in acts:
        print("slot", BOT_SLOT, "already used by",
              acts[BOT_SLOT].get("Name"), "- not overwriting")
        return

    # mirror an existing system.open button so the styling matches
    template = None
    for k, a in acts.items():
        if a.get("UUID") == "com.hotspot.streamdock.system.open":
            template = json.loads(json.dumps(a))
            break
    if template is None:
        template = {
            "ActionID": "bot0t0gg-1e00-0000-000000000000",
            "Controller": "Keypad",
            "Name": "BOT",
            "Settings": {},
            "State": 0,
            "States": [{"FontFamily": "Arial", "FontSize": 10,
                        "Title": "BOT", "TitleAlignment": "middle",
                        "TitleColor": "#ffffff"}],
            "UUID": "com.hotspot.streamdock.system.open",
        }

    template["ActionID"] = "b0t70ggl-3e00-0000-000000000000"
    template["Name"] = "BOT"
    template["Settings"] = {"path": "__REPO__\\discord-bot\\Toggle Bot.bat"}
    template["State"] = 0
    states = template.get("States") or [{}]
    states[0]["Title"] = "BOT"
    states[0].pop("Image", None)          # no icon: title-only button
    template["States"] = [states[0], dict(states[0])]

    acts[BOT_SLOT] = template
    json.dump(j, open(path, "w", encoding="utf-8"), indent=4)
    print("added BOT button at slot", BOT_SLOT, "on the admin page")


def summarise():
    p1 = json.load(open(os.path.join(DST, "manifest.json"), encoding="utf-8"))
    p2 = json.load(open(os.path.join(DST, "profiles", PAGE2, "manifest.json"),
                        encoding="utf-8"))
    print()
    print("page 1:", len(p1.get("Actions") or {}), "buttons")
    print("page 2:", len(p2.get("Actions") or {}), "buttons")
    print()
    print("absolute paths the installer must rewrite:")
    for label, man in (("page1", p1), ("page2", p2)):
        for k, a in sorted((man.get("Actions") or {}).items()):
            p = (a.get("Settings") or {}).get("path")
            if p:
                print("  {} {:5} {}".format(label, k, p))


if __name__ == "__main__":
    copy_tree()
    add_bot_button()
    summarise()
