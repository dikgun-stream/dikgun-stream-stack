"""Glitch kills by frame count, not by a timestamp guard.

Reported: no kill ever distorts. Measured cause - the glitch used
`rgbashift=...:enable='lt(t,0.07)'`. ffmpeg does NOT error when an enable
condition is never true; it just silently applies nothing. After switching
extraction to output seeking the filter sees the source timestamps (12s, 120s...)
so `lt(t,0.07)` was false for every frame. Verified directly:

  shift 40px, no enable              diff 21.29  -> shifted
  shift 40px, enable lt(t,0.07)      diff  2.54  -> NOT shifted
  no seek at all (t starts at 0)     diff 75.74  -> shifted
  setpts=PTS-STARTPTS before shift   diff  2.54  -> NOT shifted

So setpts does not rebase what `enable` sees either. The fix is to drop the
timeline guard and split the stream by FRAME COUNT with trim, which is exact and
timing-independent: the first N frames get the shift, the rest pass through, then
concat.

Also applies it to two thirds of kill cuts rather than all of them, per the note
that it does not need to be every kill.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

# ---------------------------------------------------------------- filter build
old = '''    base_vf = (f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
               f"crop={OUT_W}:{OUT_H},fps={OUT_FPS},setsar=1")
    vf = base_vf
    if glitch:
        shift = 18 if heavy else 9
        vf += f",rgbashift=rh={shift}:bh=-{shift}:edge=wrap:enable='lt(t,0.07)'"
        if heavy:
            vf += ",pixelize=w=48:h=27:enable='lt(t,0.05)'"'''

new = '''    base_vf = (f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
               f"crop={OUT_W}:{OUT_H},fps={OUT_FPS},setsar=1")

    # Glitch the first few FRAMES. A timestamp guard (enable=lt(t,...)) silently
    # does nothing here because the filter sees source timestamps, not 0-based
    # ones - and setpts does not rebase what enable evaluates.
    glitch_fc = ""
    vf = base_vf
    if glitch:
        shift = 18 if heavy else 10
        head_n = 6 if heavy else 4          # frames of effect at 60fps
        fx = f"rgbashift=rh={shift}:bh=-{shift}:edge=wrap"
        if heavy:
            fx += ",pixelize=w=48:h=27"
        glitch_fc = (
            f"[0:v]{base_vf},split=2[gh][gb];"
            f"[gh]trim=end_frame={head_n},setpts=PTS-STARTPTS,{fx}[g1];"
            f"[gb]trim=start_frame={head_n},setpts=PTS-STARTPTS[g2];"
            f"[g1][g2]concat=n=2:v=1:a=0[v]"
        )'''
if old not in s:
    raise SystemExit("filter build block not found")
s = s.replace(old, new, 1)

# ------------------------------------------------------- use filter_complex
old_cmd = '''    r = subprocess.run([
        FFMPEG, "-v", "error", "-y",
        "-i", str(src),
        "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, consume):.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(out),
    ], capture_output=True, text=True, timeout=1800)
    return r.returncode == 0 and out.is_file() and out.stat().st_size > 2048'''

new_cmd = '''    if glitch_fc:
        cmd = [FFMPEG, "-v", "error", "-y",
               "-i", str(src),
               "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, consume):.3f}",
               "-filter_complex", glitch_fc,
               "-map", "[v]", "-map", "0:a?",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
               "-movflags", "+faststart", str(out)]
    else:
        cmd = [FFMPEG, "-v", "error", "-y",
               "-i", str(src),
               "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, consume):.3f}",
               "-vf", vf,
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
               "-movflags", "+faststart", str(out)]

    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        print(f"    ffmpeg: {r.stderr.strip()[:200]}")
    return r.returncode == 0 and out.is_file() and out.stat().st_size > 2048'''
if old_cmd not in s:
    raise SystemExit("single-pass command block not found")
s = s.replace(old_cmd, new_cmd, 1)

# --------------------------------------------- only two thirds of kill cuts
s = s.replace('''        glitch = (s["mode"] == "kill")''',
'''        # two thirds of kills, so the effect stays an accent rather than a
        # every-single-cut tic
        glitch = (s["mode"] == "kill" and (i % 3) != 2)''')

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("glitch now frame-counted; applied to 2/3 of kills")
