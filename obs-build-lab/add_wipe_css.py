"""Insert the wipe styles into clips.html.

The first attempt anchored on '\\n  </style>' and silently did nothing, because
the real text is '\\n</style>' - the leading spaces I had seen came from the
formatter that printed the file, not from the file. This version asserts that the
anchor was found instead of assuming it.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

src = io.open(P, encoding="utf-8").read()

if "#wipe {" in src:
    print("styles already present - nothing to do")
    raise SystemExit(0)

ANCHOR = "\n</style>"
if ANCHOR not in src:
    raise SystemExit("anchor not found: " + repr(ANCHOR))

CSS = """
/* ---------------------------------------------------------------------- wipe
   A slab that sweeps across the frame between clips. The source swap happens
   while the screen is covered, so changing clip does not read as a hard jump.

   Geometry: 124% wide and offset -12%, so translateX(0) covers the viewport
   with room for the leading edge, and +-100% parks it fully off either side. */
#wipe {
  position: fixed; top: -1px; bottom: -1px;
  left: -12%; width: 124%;
  z-index: 90; pointer-events: none;
  background: var(--red);
  transform: translateX(-100%);
  will-change: transform;
}
/* ink edge so the sweep reads as a moving object rather than a flash */
#wipe::before {
  content: '';
  position: absolute; top: 0; bottom: 0; right: 0;
  width: calc(var(--rule-slab) + 8px);
  background: var(--ink);
}
/* paper hairline beside it, matching the plate rules */
#wipe::after {
  content: '';
  position: absolute; top: 0; bottom: 0;
  right: calc(var(--rule-slab) + 8px);
  width: var(--rule-thin);
  background: var(--paper);
}
/* vertical scenes are narrower: keep the edge proportional */
.v #wipe::before, .v #wipe::after { width: calc(var(--rule-mid) + 6px); }
"""

src = src.replace(ANCHOR, CSS + ANCHOR, 1)
io.open(P, "w", encoding="utf-8", newline="\n").write(src)

print("styles inserted")
print("  '#wipe {' present:", "#wipe {" in src)
print("  bytes:", len(src))
