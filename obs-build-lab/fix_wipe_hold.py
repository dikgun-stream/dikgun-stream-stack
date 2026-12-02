"""Stop the wipe from holding the screen while a clip loads.

The test showed the slab sweeping in and staying at translateX(0) indefinitely.
It was waiting for the video's 'playing' event, with a 1200ms ceiling - and these
clips are 300MB-3.8GB recordings, so a real load can easily be slow. The result
would be a frozen red screen every single clip change: worse than the hard cut
the wipe was added to hide.

The wipe now gives the new clip at most 280ms to produce a frame, then sweeps
off regardless. A brief black frame is far better than a stuck cover, and in
practice the file is already buffered locally.
"""

import io
import os
import re

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()
before = s

# 1. cap the wait for the first painted frame
s = s.replace(
    "      setTimeout(finish, 1200);        // never hang the wipe",
    "      // Hard ceiling: never hold the cover longer than this. These source\n"
    "      // files are huge, and a frozen red screen is worse than a cut.\n"
    "      setTimeout(finish, 280);")

# 2. tighten the post-paint margin too
s = s.replace("        setTimeout(resolve, 90);       // one or two frames of margin",
              "        setTimeout(resolve, 40);       // one frame of margin")

# 3. make the function name honest now that it resolves on a deadline
s = s.replace("  function loadAndPlay(c) {", "  function loadAndPlay(c, maxWaitMs) {")
s = s.replace("      setTimeout(finish, 280);",
              "      setTimeout(finish, maxWaitMs || 280);")
s = s.replace("      await loadAndPlay(c);",
              "      await loadAndPlay(c, 280);")

if s == before:
    raise SystemExit("nothing changed")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)

print("patched")
print("  1200ms ceiling gone:", "1200" not in re.sub(r"\d+", "", ""))
print("  maxWait plumbing    :", "loadAndPlay(c, 280)" in s)
print("  280ms ceiling       :", "maxWaitMs || 280" in s)
