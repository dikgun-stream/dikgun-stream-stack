"""Prove the RivaTuner profile actually applied.

Colour schemes are gamma-ramp level, not a registry value, so the only honest
check is the ramp itself: GetDeviceGammaRamp returns the table the GPU currently
applies to the display. Apply the profile, read again, compare.

A changed ramp means the profile landed. An unchanged ramp means the hotkey was
sent but RivaTuner ignored it - which is exactly the broken-after-driver-update
state, and points at -Restart.
"""

import ctypes
import ctypes.wintypes as wt
import hashlib
import subprocess
import sys
import time

gdi32 = ctypes.windll.gdi32
user32 = ctypes.windll.user32

DECK = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
        r"\dikgun-stream\streamer-mode\deck\rivatuner-profile.ps1")


class RAMP(ctypes.Structure):
    _fields_ = [("red", wt.WORD * 256), ("green", wt.WORD * 256), ("blue", wt.WORD * 256)]


def get_ramp():
    hdc = user32.GetDC(None)
    try:
        ramp = RAMP()
        ok = gdi32.GetDeviceGammaRamp(hdc, ctypes.byref(ramp))
        if not ok:
            return None
        return ramp
    finally:
        user32.ReleaseDC(None, hdc)


def digest(ramp):
    buf = bytes(ramp)
    return hashlib.sha256(buf).hexdigest()[:16]


def summary(ramp):
    # mid-point of each channel says most about the curve
    return (ramp.red[128], ramp.green[128], ramp.blue[128])


def apply(name, restart=False):
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", DECK, "-Name", name]
    if restart:
        args.append("-Restart")
    r = subprocess.run(args, capture_output=True, text=True, timeout=90)
    return r.returncode, (r.stdout or "").strip()


def main():
    before = get_ramp()
    if before is None:
        print("cannot read the gamma ramp")
        return 1
    print("  before : digest", digest(before), " midpoint", summary(before))

    for name in ("Night", "Gamma 1"):
        code, out = apply(name)
        time.sleep(1.2)
        after = get_ramp()
        changed = digest(after) != digest(before)
        print(f"  applied '{name}': exit={code}  digest {digest(after)}  "
              f"midpoint {summary(after)}  CHANGED={changed}")
        if not changed:
            print("      ramp identical - hotkey reached RivaTuner but did nothing")
            print("      (that is the after-driver-update broken state; needs -Restart)")
        before = after

    return 0


if __name__ == "__main__":
    sys.exit(main())
