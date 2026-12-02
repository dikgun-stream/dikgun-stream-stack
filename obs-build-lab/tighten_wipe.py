"""Tighten the wipe: snappier timing, and never let the guard get stuck.

1. Two 360ms sweeps means 720ms of solid red per clip change, which is a long
   time on screen. 260ms each way is 520ms total - still fully hides the swap.

2. `switching` was set true and cleared at the end of play(). Any exception in
   between (a decode error, a missing element) would leave it true forever and
   the player would stop advancing with no visible error. Wrapped in try/finally.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()
before = s

s = s.replace("  const WIPE_MS = 360;          // one sweep, in or out",
              "  const WIPE_MS = 260;          // one sweep, in or out")

OLD = """  async function play(index, opts) {
    opts = opts || {};
    if (switching) return;
    if (!order.length) {
      msgEl.textContent = 'NO CLIPS FOUND';
      msgEl.classList.remove('hide');
      return;
    }

    // The very first clip loads without a wipe - there is nothing to transition
    // from, and a sweep before the stream has started looks like a fault.
    const instant = opts.instant === true || firstClip;

    if (!instant) {
      switching = true;
      await wipeTo(0, WIPE_MS);        // sweep in, fully covering the frame
    }

    pos = ((index % order.length) + order.length) % order.length;
    const c = order[pos];

    labelGame(c.game);
    titleEl.textContent = c.title || c.file;
    idxEl.textContent = `${pos + 1} / ${order.length}`;
    msgEl.classList.add('hide');
    progEl.style.width = '0%';

    await loadAndPlay(c);
    firstClip = false;

    if (!instant) {
      await wipeTo(100, WIPE_MS);      // sweep off to the right
      await wipeTo(-100, 0);           // park left again, unseen
      switching = false;
    }
  }"""

NEW = """  async function play(index, opts) {
    opts = opts || {};
    if (switching) return;
    if (!order.length) {
      msgEl.textContent = 'NO CLIPS FOUND';
      msgEl.classList.remove('hide');
      return;
    }

    // The very first clip loads without a wipe - there is nothing to transition
    // from, and a sweep before the stream has started looks like a fault.
    const instant = opts.instant === true || firstClip;

    try {
      if (!instant) {
        switching = true;
        await wipeTo(0, WIPE_MS);      // sweep in, fully covering the frame
      }

      pos = ((index % order.length) + order.length) % order.length;
      const c = order[pos];

      labelGame(c.game);
      titleEl.textContent = c.title || c.file;
      idxEl.textContent = `${pos + 1} / ${order.length}`;
      msgEl.classList.add('hide');
      progEl.style.width = '0%';

      await loadAndPlay(c);
      firstClip = false;

      if (!instant) {
        await wipeTo(100, WIPE_MS);    // sweep off to the right
        await wipeTo(-100, 0);         // park left again, unseen
      }
    } finally {
      // Always release the guard and always leave the slab off-screen. Without
      // this, one thrown error would set switching=true forever and the player
      // would silently stop advancing.
      switching = false;
      if (wipeEl && wipeEl.style.transform !== 'translateX(-100%)') {
        wipeTo(-100, 0);
      }
    }
  }"""

if OLD not in s:
    raise SystemExit("play() body not found - aborting rather than guessing")

s = s.replace(OLD, NEW, 1)

if s == before:
    raise SystemExit("no changes applied")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched")
print("  WIPE_MS =", "260" if "WIPE_MS = 260" in s else "UNCHANGED")
print("  try/finally present:", "} finally {" in s)
print("  bytes:", len(s))
