"""Watch the clip player for 75 seconds and report whether it advances.

The previous check only proved the current scene wasn't frozen, but the scene had
been switched to a game capture. This drives the clip player itself in a headless
browser and samples the clip index, currentTime and player state, so a freeze is
detected even if the frame happens to look plausible.

A healthy run shows currentTime climbing and eventually the index changing.
"""

import os
import shutil
import subprocess
import tempfile

OVERLAYS = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
            r"\overlay-server\public\overlays")
OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

PROBE = r"""
<script>
window.addEventListener('load', function () {
  const log = [];
  const vids = [document.getElementById('vid'), document.getElementById('vid2')];
  const idxEl = document.getElementById('idx');
  const t0 = performance.now();
  let lastIdx = '';
  let changes = 0;

  function live() {
    return vids.find((v) => v.classList.contains('live')) || null;
  }

  const timer = setInterval(() => {
    const a = live();
    const idx = idxEl ? idxEl.textContent : '?';
    if (idx !== lastIdx) { changes++; lastIdx = idx; }
    log.push(
      't=' + String(((performance.now() - t0) / 1000) | 0).padStart(3) + 's' +
      '  idx=' + idx.padEnd(9) +
      '  time=' + (a ? a.currentTime.toFixed(1).padStart(8) : '    none') +
      '  ended=' + (a ? (a.ended ? 'Y' : 'n') : '-') +
      '  paused=' + (a ? (a.paused ? 'Y' : 'n') : '-') +
      '  changes=' + changes
    );
    if (log.length >= 16) {
      clearInterval(timer);
      const pre = document.createElement('pre');
      pre.style.cssText = 'color:#0f0;font:14px monospace;padding:18px;white-space:pre;';
      pre.textContent = 'CLIP PLAYER RUN\n\n' + log.join('\n') +
        '\n\nRESULT: ' + (changes > 1 ? 'ADVANCED THROUGH ' + changes + ' CLIPS'
                                     : 'NEVER ADVANCED - STILL BROKEN');
      document.body.innerHTML = '';
      document.body.appendChild(pre);
    }
  }, 5000);
});
</script>
"""

src = open(os.path.join(OVERLAYS, "clips.html"), encoding="utf-8").read()
target = os.path.join(OVERLAYS, "freeze-probe.html")
open(target, "w", encoding="utf-8").write(src.replace("</body>", PROBE + "</body>"))

shot = os.path.join(OUT, "freeze-probe.png")
if os.path.isfile(shot):
    os.remove(shot)

profile = tempfile.mkdtemp(prefix="frz-")
subprocess.run([
    CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
    "--no-first-run", f"--user-data-dir={profile}",
    "--window-size=1280,720", "--virtual-time-budget=120000",
    f"--screenshot={shot}",
    "http://127.0.0.1:7475/overlay/freeze-probe?source=all&mute=1&shuffle=0",
], check=False, capture_output=True)
shutil.rmtree(profile, ignore_errors=True)
os.remove(target)
print("probe:", "ok" if os.path.isfile(shot) else "FAILED")
