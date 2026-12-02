"""Slow the transition down so the game name can actually be read.

Two things were making it illegible:

1. Each sweep was 300ms, and the easing is fast through the middle, so the name
   spent almost none of that time where the eye can catch it.
2. The full-cover hold was bounded by how long the incoming video took to paint
   (capped at 250ms). On a fast local file that is close to zero, so the name
   appeared and was gone again.

Now: 600ms per sweep (twice as long), plus a guaranteed 350ms hold at full cover
so the name sits still long enough to read.

The total is roughly 1.5s per clip change. That is deliberate - it is a title
card, not a flicker - and it is two variables to tune if it feels slow.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()
before = s

if "WIPE_MS = 600" in s:
    print("already tuned")
    raise SystemExit(0)

s = s.replace("  const WIPE_MS = 300;",
              "  const WIPE_MS = 600;          // one sweep; long enough to read")
s = s.replace("  const PRELOAD_TIMEOUT = 1500;",
              "  const PRELOAD_TIMEOUT = 1500;\n"
              "  const HOLD_MS = 350;          // guaranteed still time at full cover")

OLD = """      // Do not uncover until the incoming video has painted something. Without
      // this the sweep-out can reveal a black frame on a cold cache, because
      // metadata alone does not guarantee a decoded picture.
      await Promise.race([
        new Promise((r) => incoming.addEventListener('playing', r, { once: true })),
        new Promise((r) => setTimeout(r, 250)),
      ]);"""

NEW = """      // Do not uncover until the incoming video has painted something. Without
      // this the sweep-out can reveal a black frame on a cold cache, because
      // metadata alone does not guarantee a decoded picture.
      await Promise.race([
        new Promise((r) => incoming.addEventListener('playing', r, { once: true })),
        new Promise((r) => setTimeout(r, 250)),
      ]);

      // Then hold regardless. Painting can happen in a few milliseconds, which
      // left the game name on screen for barely a frame - it was unreadable.
      await new Promise((r) => setTimeout(r, HOLD_MS));"""

if OLD not in s:
    raise SystemExit("anchor not found")

s = s.replace(OLD, NEW, 1)

if s == before:
    raise SystemExit("nothing changed")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)

print("transition retimed")
print("  WIPE_MS = 600 :", "WIPE_MS = 600" in s)
print("  HOLD_MS = 350 :", "HOLD_MS = 350" in s)
