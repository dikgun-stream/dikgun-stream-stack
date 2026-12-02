"""Add the second video element and the banner label.

Two changes to the markup:

1. A second <video>. The transition currently destroys the outgoing frame the
   instant src is swapped, so whatever the slab reveals on its trailing edge is
   black until the new clip paints. With two videos the incoming clip can be
   loaded and seeked while the outgoing one is still playing, and the swap
   happens entirely under the cover.

2. A label inside the wipe, so the incoming clip's game name rides the banner in
   and out instead of the banner being a blank red block.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()
before = s

# ---------------------------------------------------------------- 1. styles
CSS = """
/* second video, so the incoming clip can be prepared under the cover */
#vid2 {
  position: absolute; inset: 0;
  width: 100%; height: 100%;
  object-fit: cover;
  z-index: 1;
  background: #000;
}
/* whichever video is idle sits behind and does not paint */
#vid:not(.live), #vid2:not(.live) { opacity: 0; }

/* the incoming game name, carried on the banner */
#wipeName {
  position: absolute; left: 0; right: 0; top: 50%;
  transform: translateY(-50%);
  text-align: center;
  font-family: 'Oswald', 'Rubik', sans-serif;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: .03em;
  font-size: 8.5vmin;
  line-height: 1.02;
  color: var(--paper-hi);
  padding: 0 5%;
  word-break: break-word;
}
/* vertical scenes are narrower: less of the name fits */
.v #wipeName { font-size: 6.2vmin; }
"""

anchor = "\n</style>"
if "#vid2 {" not in s:
    if anchor not in s:
        raise SystemExit("style anchor missing")
    s = s.replace(anchor, CSS + anchor, 1)

# ---------------------------------------------------------------- 2. markup
s = s.replace(
    '  <video id="vid" playsinline preload="auto"></video>\n'
    '  <div id="wipe"></div>',
    '  <video id="vid" class="live" playsinline preload="auto"></video>\n'
    '  <video id="vid2" playsinline preload="auto"></video>\n'
    '  <div id="wipe"><div id="wipeName"></div></div>')

if s == before:
    raise SystemExit("nothing changed")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)

print("markup + styles patched")
print("  #vid2 present   :", 'id="vid2"' in s)
print("  #wipeName       :", 'id="wipeName"' in s)
print("  #vid2 css       :", "#vid2 {" in s)
print("  #wipeName css   :", "#wipeName {" in s)
