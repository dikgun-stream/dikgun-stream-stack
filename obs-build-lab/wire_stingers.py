"""Wire the Blender stingers in, and detect false drops properly.

Three changes.

1. FALSE DROPS. The planner had a single `first_drop` and then treated anything
   loud after it as drop. That cannot tell a real drop from a brief loud swell,
   which is why 0:23-0:32 in the render was a false drop. Sections are now
   detected as runs of loud, and classified:
     main      longest loud run            -> kill cuts, normal glitch
     false     loud run shorter than 4s    -> kill cuts, HEAVIER glitch
   The distortion is what marks it as an accent rather than the payoff.

2. STINGERS. The 2-frame colour flashes are replaced by the rendered Blender
   letter clips: one letter of DIKGUN per accent, in order, cycling.

3. Consecutive stingers use consecutive letters, so the sequence reads DIKGUN and
   then starts over rather than repeating a letter.
"""

import io
import os
import subprocess

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")
STING = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "stingers")

s = io.open(P, encoding="utf-8").read()

# ---------------------------------------------------------- 1. section detect
old_drop = '''    # first sustained loud run after t0 = where the drop lands
    first_drop = None
    run = 0
    for i, v in enumerate(loud):
        if hops[i] < t0:
            continue
        if v:
            run += 1
            if run >= 4:
                first_drop = float(hops[max(0, i - run + 1)])
                break
        else:
            run = 0
    if first_drop is None or first_drop <= t0 + 1.0:
        first_drop = t0 + duration * 0.55
    first_drop = min(first_drop, t_end - 1.0)'''

new_drop = '''    # ---- section detection: every loud run, not just the first one.
    # A single "first_drop" could not distinguish the real payoff from a brief
    # loud swell, so a false drop got treated as the main event.
    runs, i = [], 0
    while i < len(loud):
        if loud[i] and hops[i] >= t0:
            j = i
            while j + 1 < len(loud) and loud[j + 1]:
                j += 1
            a, b = float(hops[i]), float(hops[j])
            if b - a >= 1.0:
                runs.append((a, b))
            i = j + 1
        else:
            i += 1
    runs = [(a, min(b, t_end)) for a, b in runs if a < t_end]

    MIN_REAL_DROP = 4.0
    main_drop = None
    if runs:
        best = max(runs, key=lambda r: r[1] - r[0])
        if best[1] - best[0] >= MIN_REAL_DROP:
            main_drop = best
    if main_drop is None:
        main_drop = (min(t0 + duration * 0.55, t_end - 1.0), t_end)
    first_drop = main_drop[0]

    false_drops = [(a, b) for a, b in runs
                   if (b - a) < MIN_REAL_DROP and not (a <= main_drop[0] < b)]

    def in_false(t: float) -> bool:
        return any(a <= t < b for a, b in false_drops)'''

if old_drop not in s:
    raise SystemExit("drop-detection block not found")
s = s.replace(old_drop, new_drop, 1)

# ------------------------------------------------------- use it in the cut loop
s = s.replace('''        is_drop = (t >= first_drop) or is_loud(t)''',
              '''        # false drops still get kills, but they are flagged so the render can
        # hit them with a heavier glitch than the main drop
        is_false = in_false(t)
        is_drop = is_false or (t >= first_drop) or is_loud(t)''')

s = s.replace('''            shots.append({"clip": clip, "start": take_start,
                          "len": max(0.7, min(seg_len, span)),
                          "mode": "kill", "at": round(t, 2)})''',
              '''            shots.append({"clip": clip, "start": take_start,
                          "len": max(0.7, min(seg_len, span)),
                          "mode": "kill",
                          "heavy": is_false,
                          "at": round(t, 2)})''')

# ------------------------------------------------------------- 2. heavy glitch
s = s.replace('''def extract(src: Path, start: float, length: float, out: Path,
            glitch: bool = False) -> bool:''',
              '''def extract(src: Path, start: float, length: float, out: Path,
            glitch: bool = False, heavy: bool = False) -> bool:''')
s = s.replace('''    if glitch:
        # channels separate for the first ~70ms then snap back
        vf += ",rgbashift=rh=9:bh=-9:edge=wrap:enable='lt(t,0.07)'"''',
              '''    if glitch:
        # channels separate then snap back. False drops get a wider shift and a
        # short pixelate, so the accent is visibly different from the main drop.
        shift = 18 if heavy else 9
        vf += f",rgbashift=rh={shift}:bh=-{shift}:edge=wrap:enable='lt(t,0.07)'"
        if heavy:
            vf += ",pixelize=w=48:h=27:enable='lt(t,0.05)'"''')
s = s.replace('''        if extract(src, s["start"], s["len"], out, glitch=(s["mode"] == "kill")):''',
              '''        if extract(src, s["start"], s["len"], out,
                   glitch=(s["mode"] == "kill"),
                   heavy=bool(s.get("heavy"))):''')

# ---------------------------------------------------------------- 3. stingers
old_flash = '''    def make_flash(name: str, colour: str) -> Path:'''
new_stinger = '''    # ---- Blender stingers, used instead of colour flashes
    stinger_files: list[Path] = []

    def build_stinger(ch: str) -> Path | None:
        src_dir = os.path.join(STING, ch)
        if not os.path.isdir(src_dir):
            return None
        out = segdir / f"stinger_{ch}.mp4"
        if out.is_file():
            return out
        r = subprocess.run([
            FFMPEG, "-v", "error", "-y", "-framerate", str(OUT_FPS),
            "-i", os.path.join(src_dir, "f_%04d.png"),
            "-vf", f"scale={OUT_W}:{OUT_H},setsar=1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
            capture_output=True, timeout=600)
        return out if r.returncode == 0 and out.is_file() else None

    for ch in "DIKGUN":
        p = build_stinger(ch)
        if p:
            stinger_files.append(p)
    if stinger_files:
        print(f"  stingers available: {len(stinger_files)} "
              f"({', '.join(p.stem.replace('stinger_', '') for p in stinger_files)})")
    else:
        print("  no stingers found - falling back to colour flashes")

    def make_flash(name: str, colour: str) -> Path:'''
if old_flash not in s:
    raise SystemExit("flash helper not found")
s = s.replace(old_flash, new_stinger, 1)

old_insert = '''    listing_lines = []
    flash_every = 6
    n_flash_b = n_flash_w = 0
    for i, p in enumerate(made):
        shot = shots[i] if i < len(shots) else None
        if (shot and shot["mode"] == "kill" and i % flash_every == 0 and i > 0):
            if (i // flash_every) % 4 == 3:
                listing_lines.append(f"file '{white.name}'")
                n_flash_w += 1
            else:
                listing_lines.append(f"file '{black.name}'")
                n_flash_b += 1
        listing_lines.append(f"file '{p.name}'")
    print(f"  flash accents: {n_flash_b} black, {n_flash_w} white")'''
new_insert = '''    listing_lines = []
    flash_every = 6
    n_sting = n_flash_b = n_flash_w = 0
    for i, p in enumerate(made):
        shot = shots[i] if i < len(shots) else None
        if (shot and shot["mode"] == "kill" and i % flash_every == 0 and i > 0):
            if stinger_files:
                listing_lines.append(f"file '{stinger_files[n_sting % len(stinger_files)].name}'")
                n_sting += 1
            elif (i // flash_every) % 4 == 3:
                listing_lines.append(f"file '{white.name}'")
                n_flash_w += 1
            else:
                listing_lines.append(f"file '{black.name}'")
                n_flash_b += 1
        listing_lines.append(f"file '{p.name}'")
    if stinger_files:
        print(f"  stinger accents: {n_sting}")
    else:
        print(f"  flash accents: {n_flash_b} black, {n_flash_w} white")'''
if old_insert not in s:
    raise SystemExit("flash insertion block not found")
s = s.replace(old_insert, new_insert, 1)

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("wired: section detection, heavy glitch, Blender stingers")
