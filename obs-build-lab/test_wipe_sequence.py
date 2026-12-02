"""Prove the transition sequence actually runs.

Static screenshots only show the slab can be positioned. This drives a real clip
change in the live page and samples the wipe transform over time, then replaces
the page with the log so a screenshot captures the result.

Expected shape: parked left (-100) -> covering (0) -> off right (100) -> parked
left (-100) again. A sequence that never reaches 100 means it is cutting while
covered; never returning to -100 means the next transition starts from the wrong
side.
"""

import os
import shutil
import subprocess
import tempfile

OVERLAYS = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
            r"\overlay-server\public\overlays")
OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\wipe")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
URL = "http://127.0.0.1:7475/overlay/wipe-seq"

os.makedirs(OUT, exist_ok=True)

PROBE = """
<script>
window.addEventListener('load', function () {
  var w = document.getElementById('wipe');
  var vid = document.getElementById('vid');
  var log = [];
  function now() { return performance.now() | 0; }
  function snap(tag) {
    var m = w.style.transform || '(unset)';
    log.push((tag + '                 ').slice(0, 18) + ' t=' + now() + 'ms  ' + m);
  }

  // let the first clip settle, then force a clip change
  setTimeout(function () {
    snap('before');
    vid.dispatchEvent(new Event('ended'));

    [40, 120, 200, 280, 340, 400, 480, 560, 640, 760, 900, 1200, 1600, 2000].forEach(function (d) {
      setTimeout(function () { snap('after ' + d); }, d);
    });

    setTimeout(function () {
      var pre = document.createElement('pre');
      pre.style.cssText = 'color:#0f0;font:16px monospace;padding:24px;white-space:pre;';
      pre.textContent = 'WIPE SEQUENCE\\n\\n' + log.join('\\n');
      document.body.innerHTML = '';
      document.body.appendChild(pre);
    }, 2200);
  }, 2600);
});
</script>
"""

src = open(os.path.join(OVERLAYS, "clips.html"), encoding="utf-8").read()
target = os.path.join(OVERLAYS, "wipe-seq.html")
open(target, "w", encoding="utf-8").write(src.replace("</body>", PROBE + "</body>"))

shot = os.path.join(OUT, "wipe-sequence.png")
if os.path.isfile(shot):
    os.remove(shot)

profile = tempfile.mkdtemp(prefix="wipeseq-")
subprocess.run([
    CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
    "--no-first-run", f"--user-data-dir={profile}",
    "--window-size=1280,900", "--virtual-time-budget=12000",
    f"--screenshot={shot}", URL + "?source=all&mute=0&shuffle=0",
], check=False, capture_output=True)
shutil.rmtree(profile, ignore_errors=True)
os.remove(target)

print("screenshot:", "ok" if os.path.isfile(shot) else "FAILED", shot)
