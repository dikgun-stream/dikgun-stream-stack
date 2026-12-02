"""Wait for a painted frame before uncovering.

`loadInto` resolves on `loadedmetadata` (readyState 1), which guarantees duration
and dimensions but not a decoded picture. The probe showed the incoming video at
readyState 1 at the moment the banner covered, and 4 shortly after - so it is
usually fine, but on a cold cache the trailing edge could uncover black.

Now the player waits briefly for `playing` (or 250ms) after calling play(),
before swapping which video is visible. Capped, so a slow file cannot hold the
banner.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "public", "overlays", "clips.html")

s = io.open(P, encoding="utf-8").read()
before = s

OLD = """      incoming.play().catch(() => {
        incoming.muted = true;
        incoming.play().catch(() => {
          msgEl.textContent = 'CLICK TO PLAY';
          msgEl.classList.remove('hide');
        });
      });

      winList = windowsFor(clip) || [];
      winIdx = 0;
"""

NEW = """      incoming.play().catch(() => {
        incoming.muted = true;
        incoming.play().catch(() => {
          msgEl.textContent = 'CLICK TO PLAY';
          msgEl.classList.remove('hide');
        });
      });

      winList = windowsFor(clip) || [];
      winIdx = 0;

      // Do not uncover until the incoming video has painted something. Without
      // this the sweep-out can reveal a black frame on a cold cache, because
      // metadata alone does not guarantee a decoded picture.
      await Promise.race([
        new Promise((r) => incoming.addEventListener('playing', r, { once: true })),
        new Promise((r) => setTimeout(r, 250)),
      ]);
"""

if OLD not in s:
    raise SystemExit("anchor not found")

s = s.replace(OLD, NEW, 1)
io.open(P, "w", encoding="utf-8", newline="\n").write(s)

print("patched: wait for a painted frame")
print("  present:", "addEventListener('playing', r, { once: true })" in s)
