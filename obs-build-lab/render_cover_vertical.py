"""Same cover capture, but on the vertical canvas (1080x1920).

The vertical scenes run the same player with ?v=1, which swaps the name to
6.2vmin. Long game names are the risk, so this renders the two worst ones.
"""

import os
import shutil
import subprocess
import tempfile

OVERLAYS = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
            r"\overlay-server\public\overlays")
OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\wipe")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

NAMES = ["ESCAPE FROM TARKOV", "RAINBOW SIX SIEGE"]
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
    target = os.path.join(OVERLAYS, "wipe-cover-v.html")
    open(target, "w", encoding="utf-8").write(
        src.replace("</body>", inject + "</body>"))

    shot = os.path.join(OUT, "vert-" + label.split()[0].lower() + ".png")
    profile = tempfile.mkdtemp(prefix="coverv-")
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--no-first-run", f"--user-data-dir={profile}",
        "--window-size=1080,1920", "--virtual-time-budget=9000",
        f"--screenshot={shot}",
        "http://127.0.0.1:7475/overlay/wipe-cover-v?source=all&v=1&mute=0",
    ], check=False, capture_output=True)
    shutil.rmtree(profile, ignore_errors=True)
    shots.append((label, shot))
    print("  ", label, "->", os.path.basename(shot),
          "ok" if os.path.isfile(shot) else "FAILED")

cleanup = os.path.join(OVERLAYS, "wipe-cover-v.html")
if os.path.isfile(cleanup):
    os.remove(cleanup)

import cv2
import numpy as np

tiles = []
for label, p in shots:
    if os.path.isfile(p):
        tiles.append(cv2.resize(cv2.imread(p), (540, 960)))
if tiles:
    sheet = np.hstack(tiles)
    out = os.path.join(OUT, "cover-vertical.png")
    cv2.imwrite(out, sheet)
    print("sheet:", out, sheet.shape)
