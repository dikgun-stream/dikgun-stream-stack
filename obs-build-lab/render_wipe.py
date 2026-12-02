"""Render the wipe at a few sweep positions so it can be eyeballed.

Builds throwaway copies of clips.html with the slab frozen at a given
translateX, screenshots each with headless Chrome, and stitches them into one
sheet. The originals are untouched.
"""

import os
import shutil
import subprocess
import sys
import tempfile

OVERLAYS = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
            r"\overlay-server\public\overlays")
BASE = "http://127.0.0.1:7475/overlay/wipe-test"
OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
       r"\obs-build\wipe")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

# sweep positions: -100 parked left, -40 entering, 0 covering, +40 leaving
POSITIONS = [-100, -62, -18, 0, 40, 100]

os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    os.remove(os.path.join(OUT, f))

src = open(os.path.join(OVERLAYS, "clips.html"), encoding="utf-8").read()

shots = []
for x in POSITIONS:
    page = "wipe-test.html"
    target = os.path.join(OVERLAYS, page)
    inject = (
        "<script>"
        "window.addEventListener('load',()=>{"
        "const w=document.getElementById('wipe');"
        "w.style.transition='none';"
        f"w.style.transform='translateX({x}%)';"
        "});"
        "</script>"
    )
    open(target, "w", encoding="utf-8").write(src.replace("</body>", inject + "</body>"))

    shot = os.path.join(OUT, f"wipe-{x:+04d}.png")
    profile = tempfile.mkdtemp(prefix="wipe-")
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--no-first-run", f"--user-data-dir={profile}",
        "--window-size=1920,1080", "--virtual-time-budget=5000",
        f"--screenshot={shot}", BASE + "?source=all&mute=0",
    ], check=False, capture_output=True)
    shutil.rmtree(profile, ignore_errors=True)
    shots.append((x, shot))
    print(f"  translateX({x}%) -> {os.path.basename(shot)} "
          f"{'ok' if os.path.isfile(shot) else 'FAILED'}")

# clean up page copies
for f in os.listdir(OVERLAYS):
    if f == "wipe-test.html":
        os.remove(os.path.join(OVERLAYS, f))

# stitch
try:
    import cv2
    import numpy as np
    tiles = []
    for x, p in shots:
        if not os.path.isfile(p):
            continue
        img = cv2.imread(p)
        img = cv2.resize(img, (640, 360))
        cv2.putText(img, f"translateX({x}%)", (8, 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
        cv2.putText(img, f"translateX({x}%)", (8, 22),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
        tiles.append(img)
    cols = 3
    rows = (len(tiles) + cols - 1) // cols
    sheet = np.full((rows * 360, cols * 640, 3), 25, np.uint8)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        sheet[r * 360:(r + 1) * 360, c * 640:(c + 1) * 640] = t
    out = os.path.join(OUT, "wipe-sweep.png")
    cv2.imwrite(out, sheet)
    print("  sheet:", out)
except Exception as exc:
    print("  stitch failed:", exc)
