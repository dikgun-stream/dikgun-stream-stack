"""Fix the freeze: a clip that reaches the end of its file never advances.

`tickPlayback` began with `if (!winList.length || active.paused) return;`. When a
clip's last window sits near the end of the file, the video element reaches the
end, fires `ended`, and sets `paused = true`. From then on tickPlayback returns
immediately every 200ms and `advance()` is never called. The frame stays on
screen forever.

The rewrite also dropped the `ended` listener the old single-video player had, so
nothing else caught it either.

Three fixes:
  1. handle `ended` explicitly, before the paused check
  2. listen for `ended` on both videos
  3. a stall watchdog, so any future wedge of this kind self-heals instead of
     sitting frozen on a live stream
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()
before = s

# ---- 1. tickPlayback: ended first, and never blocked by a pause at the boundary
OLD_TICK = """  function tickPlayback() {
    if (!winList.length || active.paused) return;
    const w = winList[winIdx];
    if (!w) return;
    progress();
    if (active.currentTime >= w[1] - 0.06) {"""

NEW_TICK = """  let lastTime = -1;
  let lastMoveAt = Date.now();

  function tickPlayback() {
    if (!winList.length || !active) return;

    // A clip whose window runs to the end of the file stops being 'playing'.
    // Checking this BEFORE the paused guard is what stops it freezing forever.
    if (active.ended) {
      advance();
      return;
    }
    if (active.paused) return;

    // Stall watchdog: if the playhead has not moved for 10s while supposedly
    // playing, the decode has wedged. Skip on rather than sit frozen on stream.
    if (active.currentTime !== lastTime) {
      lastTime = active.currentTime;
      lastMoveAt = Date.now();
    } else if (Date.now() - lastMoveAt > 10000) {
      lastMoveAt = Date.now();
      advance();
      return;
    }

    const w = winList[winIdx];
    if (!w) return;
    progress();
    if (active.currentTime >= w[1] - 0.06) {"""

if OLD_TICK not in s:
    raise SystemExit("tickPlayback anchor not found")
s = s.replace(OLD_TICK, NEW_TICK, 1)

# ---- 2. listen for ended on both videos
OLD_ERR = """  for (const v of vids) {
    v.addEventListener('error', () => {
      if (v !== active) return;
      setTimeout(advance, 1200);      // a missing codec must not stall the loop
    });
  }"""

NEW_ERR = """  for (const v of vids) {
    v.addEventListener('error', () => {
      if (v !== active) return;
      setTimeout(advance, 1200);      // a missing codec must not stall the loop
    });

    // The old single-video player advanced on 'ended'. The rewrite lost that,
    // so a clip that ran to the end of its file simply stopped.
    v.addEventListener('ended', () => {
      if (v !== active) return;
      advance();
    });
  }"""

if OLD_ERR not in s:
    raise SystemExit("error-listener anchor not found")
s = s.replace(OLD_ERR, NEW_ERR, 1)

# ---- 3. reset the stall clock whenever a clip starts
OLD_START = """      winList = windowsFor(clip) || [];
      winIdx = 0;"""
NEW_START = """      winList = windowsFor(clip) || [];
      winIdx = 0;
      lastTime = -1;
      lastMoveAt = Date.now();"""
if OLD_START not in s:
    raise SystemExit("winList anchor not found")
s = s.replace(OLD_START, NEW_START, 1)

if s == before:
    raise SystemExit("nothing changed")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("freeze fixed")
