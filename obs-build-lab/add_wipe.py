"""Add a sweeping transition between clips in the clip player.

The player swaps `vid.src` the instant a clip ends, which reads as a hard jump.
This adds a red slab that sweeps across the frame, hides the swap behind it, and
sweeps off the other side - so the cut happens while the screen is covered.

Design notes:
- The slab is 124% wide and offset -12%, so it fully covers the viewport at
  translateX(0) and can park completely off either side.
- It resets from right to left while off-screen (ms=0, no transition), so the
  next transition always enters from the left.
- Uncovering waits for the video's `playing` event, not a fixed delay, so a slow
  decode does not reveal a black frame. A timeout guarantees it never hangs.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

src = io.open(P, encoding="utf-8").read()
original = src

# ---------------------------------------------------------------- 1. styles
CSS = """
    /* ---------------------------------------------------------------- wipe
       A slab that sweeps across the frame between clips. The cut happens while
       the screen is covered, so switching does not read as a hard jump.

       Geometry: 124% wide and offset -12%, so translateX(0) covers the whole
       viewport with room for the angled edge, and +-100% parks it fully off
       either side. */
    #wipe {
      position: fixed; top: -1px; bottom: -1px;
      left: -12%; width: 124%;
      z-index: 90; pointer-events: none;
      background: var(--red);
      transform: translateX(-100%);
      will-change: transform;
    }
    /* ink leading edge so the sweep reads as a moving object, not a flash */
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
    /* the vertical window honours the same cover */
    .v #wipe::before, .v #wipe::after { width: calc(var(--rule-mid) + 6px); }

"""
src = src.replace("\n  </style>", CSS + "  </style>", 1)

# ---------------------------------------------------------------- 2. markup
src = src.replace(
    '  <video id="vid" playsinline preload="auto"></video>',
    '  <video id="vid" playsinline preload="auto"></video>\n'
    '  <div id="wipe"></div>', 1)

# ---------------------------------------------------------------- 3. logic
OLD_PLAY_START = "  function play(index) {"
OLD_PLAY_END = "  function advance() { play(pos + 1); }"

start = src.index(OLD_PLAY_START)
end = src.index(OLD_PLAY_END)

NEW = '''  // ------------------------------------------------------------ transitions
  const wipeEl = document.getElementById('wipe');
  const WIPE_MS = 360;          // one sweep, in or out
  let switching = false;        // guards against overlapping transitions
  let firstClip = true;

  function wipeTo(xPercent, ms) {
    return new Promise((resolve) => {
      if (ms <= 0) {
        // park instantly: only safe while the slab is off-screen
        wipeEl.style.transition = 'none';
        wipeEl.style.transform = `translateX(${xPercent}%)`;
        void wipeEl.offsetWidth;        // flush, so the next move animates
        resolve();
        return;
      }
      wipeEl.style.transition = `transform ${ms}ms cubic-bezier(.65,.06,.36,1)`;
      wipeEl.style.transform = `translateX(${xPercent}%)`;
      setTimeout(resolve, ms + 15);
    });
  }

  /* Load a clip and resolve once it is actually painting a frame. Resolving on
     the transfer rather than a fixed delay means a slow decode does not reveal
     a black frame; the timeout means a broken file cannot stall the loop. */
  function loadAndPlay(c) {
    return new Promise((resolve) => {
      let settled = false;
      const finish = () => {
        if (settled) return;
        settled = true;
        setTimeout(resolve, 90);       // one or two frames of margin
      };

      vid.addEventListener('playing', finish, { once: true });

      try { vid.src = encPath(c); } catch { /* fall through to the timeout */ }

      const seek = () => {
        // jump into the recording so clips do not always open on a menu screen
        const dur = Number.isFinite(vid.duration) && vid.duration > 30 ? vid.duration : 0;
        const from = Number.isFinite(startFrac) && startFrac > 0 ? startFrac : 0;
        const maxStart = Math.max(0, dur - Math.max(20, playLen || 20));
        const target = Math.min(maxStart, dur * from + Math.random() * 30);
        if (target > 1 && dur) {
          try { vid.currentTime = target; } catch { /* not seekable yet */ }
        }
        deadline = playLen > 0 ? Date.now() + playLen * 1000 : 0;
      };

      if (vid.readyState >= 1) seek();
      else vid.addEventListener('loadedmetadata', seek, { once: true });

      vid.play().catch(() => {
        // autoplay refused: retry muted once, then give up quietly
        vid.muted = true;
        vid.play().catch(() => {
          msgEl.textContent = 'CLICK TO PLAY';
          msgEl.classList.remove('hide');
          finish();
        });
      });

      setTimeout(finish, 1200);        // never hang the wipe
    });
  }

  async function play(index, opts) {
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
  }

'''

src = src[:start] + NEW + src[end:]

# first load must be instant
src = src.replace("  play(0);", "  play(0, { instant: true });", 1)

if src == original:
    raise SystemExit("nothing changed - check the anchors")

io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("clips.html patched")
print("  bytes:", len(src))
