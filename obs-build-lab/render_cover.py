"""Screenshot the banner at full cover, with the game name set.

The player parks the slab in a `finally` block after each clip starts, so setting
the transform once on load gets overwritten. The injected script re-asserts it on
an interval instead, which wins.
"""

import os
import shutil
import subprocess
import tempfile

OVERLAYS = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
            r"\overlay-server\public\overlays")
OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\wipe")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

os.makedirs(OUT, exist_ok=True)

NAMES = ["RAINBOW SIX SIEGE", "ESCAPE FROM TARKOV", "DEADLOCK"]
src = open(os.path.join(OVERLAYS, "clips.html"), encoding="utf-8").read()

INJECT = (
    "<script>window.addEventListener('load',function(){"
    "var w=document.getElementById('wipe');"
    "var n=document.getElementById('wipeName');"
    "n.textContent=__NAME__;"
    "setInterval(function(){"
    "w.style.transition='none';"
    "w.style.transform='translateX(0%)';"
    "},40);"
    "});</script>"
)

shots = []
for label in NAMES:
    inject = INJECT.replace("__NAME__", repr(label))
    target = os.path.join(OVERLAYS, "wipe-cover.html")
    open(target, "w", encoding="utf-8").write(
        src.replace("</body>", inject + "</body>"))

    shot = os.path.join(OUT, "cover-" + label.split()[0].lower() + ".png")
    profile = tempfile.mkdtemp(prefix="cover-")
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--no-first-run", f"--user-data-dir={profile}",
        "--window-size=1920,1080", "--virtual-time-budget=9000",
        f"--screenshot={shot}",
        "http://127.0.0.1:7475/overlay/wipe-cover?source=all&mute=0",
    ], check=False, capture_output=True)
    shutil.rmtree(profile, ignore_errors=True)
    shots.append((label, shot))
    print("  ", label, "->", os.path.basename(shot),
          "ok" if os.path.isfile(shot) else "FAILED")

cleanup = os.path.join(OVERLAYS, "wipe-cover.html")
if os.path.isfile(cleanup):
    os.remove(cleanup)

import cv2
import numpy as np

tiles = []
for label, p in shots:
    if not os.path.isfile(p):
        continue
    img = cv2.resize(cv2.imread(p), (960, 540))
    tiles.append(img)

if tiles:
    sheet = np.vstack(tiles)
    out = os.path.join(OUT, "cover-sheet.png")
    cv2.imwrite(out, sheet)
    print("sheet:", out, sheet.shape)
