"""Probe the rebuilt player: does it seek to the highlight, and does the swap
reveal a live frame?

Renders its findings into the page so a screenshot captures them. Two things are
checked that a screenshot alone cannot show:

1. After the first clip starts, `currentTime` should be near the first play
   window, not 0-30s. That is the bug that made R6 clips open on drone shooting.
2. During a transition the incoming video should already be the live one, with a
   readyState that indicates a decoded frame, before the banner uncovers.
"""

import os
import shutil
import subprocess
import tempfile

OVERLAYS = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
            r"\overlay-server\public\overlays")
OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\wipe")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
URL = "http://127.0.0.1:7475/overlay/player-probe"

os.makedirs(OUT, exist_ok=True)

PROBE = r"""
<script>
window.addEventListener('load', function () {
  const log = [];
  const vids = [document.getElementById('vid'), document.getElementById('vid2')];
  const wipe = document.getElementById('wipe');
  const wipeName = document.getElementById('wipeName');
  const t0 = performance.now();
  const ms = () => (performance.now() - t0) | 0;

  function live() {
    return vids.find((v) => v.classList.contains('live')) || null;
  }
  function snap(tag) {
    const a = live();
    log.push(
      (tag + '                        ').slice(0, 20) +
      ' t=' + String(ms()).padStart(5) +
      '  t=' + (a ? a.currentTime.toFixed(1).padStart(8) : '   none') +
      '  rs=' + (a ? a.readyState : '-') +
      '  play=' + (a && !a.paused ? 'Y' : 'N') +
      '  wipe=' + (wipe.style.transform || 'unset').replace('translateX(', '').replace(')', '') +
      '  name=' + (wipeName.textContent || '-')
    );
  }

  // give the pool time to load and the first clip to settle
  setTimeout(() => {
    const first = live();
    log.push('first clip live: ' + (first ? first.dataset.url : 'none'));
    log.push('  currentTime: ' + (first ? first.currentTime.toFixed(1) : '?'));
    snap('clip 1 settled');

    // force the current span to be considered finished
    if (first) { try { first.currentTime = 1e6; } catch (e) {} }

    [200, 500, 800, 1100, 1500, 2000, 2600].forEach((d) => {
      setTimeout(() => snap('after+' + d), d);
    });

    setTimeout(() => {
      const pre = document.createElement('pre');
      pre.style.cssText = 'color:#0f0;font:14px monospace;padding:20px;white-space:pre;';
      pre.textContent = 'PLAYER PROBE\n\n' + log.join('\n');
      document.body.innerHTML = '';
      document.body.appendChild(pre);
    }, 3000);
  }, 4000);
});
</script>
"""

src = open(os.path.join(OVERLAYS, "clips.html"), encoding="utf-8").read()
target = os.path.join(OVERLAYS, "player-probe.html")
open(target, "w", encoding="utf-8").write(src.replace("</body>", PROBE + "</body>"))

shot = os.path.join(OUT, "player-probe.png")
if os.path.isfile(shot):
    os.remove(shot)

profile = tempfile.mkdtemp(prefix="probe-")
subprocess.run([
    CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
    "--no-first-run", f"--user-data-dir={profile}",
    "--window-size=1280,700", "--virtual-time-budget=20000",
    f"--screenshot={shot}", URL + "?source=all&mute=0&shuffle=0",
], check=False, capture_output=True)
shutil.rmtree(profile, ignore_errors=True)
os.remove(target)

print("probe screenshot:", "ok" if os.path.isfile(shot) else "FAILED")
