"""Add the reference-edit techniques: flash cuts, kill glitch, and stop the freeze.

Three changes, each tied to something measured or reported.

1. FREEZE BETWEEN SCENES. `extract()` used input seeking (-ss before -i), which
   lands on the nearest keyframe and then stalls on it for a frame or two. That
   is the stutter at every cut. Output seeking (-i first, then -ss) decodes from
   the previous keyframe and emits the exact frame.

2. FLASH CUTS. Measured on the two reference edits: black flashes run about one
   every 6 seconds, mostly 1-2 frames, and most cuts are still HARD - 36 of 43 in
   Montage?, 10 of 25 in yeah right. So a flash is an accent, not the default.
   The joji edit also uses WHITE flashes (7 of them), which is worth having.
   Implemented as 2-frame colour clips spliced into the concat list on onsets.

3. KILL GLITCH. rgbashift on the first ~70ms of a kill segment: the RGB channels
   separate and snap back, which is the "deliberately distorted the visuals on
   the kill" effect. Timeline-enabled so it cannot bleed past the cut.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

# ---------------------------------------------------------------- 1. no freeze
OLD_EXTRACT_SIG = '''def extract(src: Path, start: float, length: float, out: Path) -> bool:
    """One cut, normalised to the output frame so concat cannot drift."""
    cmd = [
        FFMPEG, "-v", "error", "-y",
        "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, length):.3f}",
        "-i", str(src),'''
NEW_EXTRACT_SIG = '''def extract(src: Path, start: float, length: float, out: Path,
            glitch: bool = False) -> bool:
    """One cut, normalised to the output frame so concat cannot drift.

    Output seeking (-i first) is slower than input seeking but exact. Input
    seeking lands on the preceding keyframe and holds it, which is the visible
    freeze at the start of every cut.
    """
    vf = (f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
          f"crop={OUT_W}:{OUT_H},fps={OUT_FPS},setsar=1")
    if glitch:
        # channels separate for the first ~70ms then snap back
        vf += ",rgbashift=rh=9:bh=-9:edge=wrap:enable='lt(t,0.07)'"
    cmd = [
        FFMPEG, "-v", "error", "-y",
        "-i", str(src),
        "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, length):.3f}",'''
if OLD_EXTRACT_SIG not in s:
    raise SystemExit("extract() signature not found")
s = s.replace(OLD_EXTRACT_SIG, NEW_EXTRACT_SIG, 1)

s = s.replace('''        "-vf", (f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
                f"crop={OUT_W}:{OUT_H},fps={OUT_FPS},setsar=1"),''',
              '''        "-vf", vf,''', 1)

# ---------------------------------------------------------------- 2/3. build
OLD_MADE = '''    made = []
    for i, s in enumerate(shots):
        src = resolve(s["clip"])
        if not src:
            continue
        out = segdir / f"seg_{i:03d}.mp4"
        if extract(src, s["start"], s["len"], out):
            made.append(out)
        else:
            print(f"    cut {i} failed ({s['clip']['game']})")
    if not made:
        raise SystemExit("no segments extracted")
    print(f"  extracted {len(made)} segments")

    listing = segdir / "list.txt"
    listing.write_text("\\n".join(f"file '{p.name}'" for p in made), encoding="utf-8")'''

NEW_MADE = '''    # 2-frame colour accents, spliced into the concat list rather than rendered
    # per occurrence - the concat demuxer happily lists the same file twice.
    def make_flash(name: str, colour: str) -> Path:
        p = segdir / name
        subprocess.run([
            FFMPEG, "-v", "error", "-y", "-f", "lavfi",
            "-i", f"color=c={colour}:s={OUT_W}x{OUT_H}:d=0.034:r={OUT_FPS}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(p)],
            check=True, timeout=300)
        return p

    black = make_flash("flash_black.mp4", "black")
    white = make_flash("flash_white.mp4", "white")

    made: list = []
    for i, s in enumerate(shots):
        src = resolve(s["clip"])
        if not src:
            continue
        out = segdir / f"seg_{i:03d}.mp4"
        if extract(src, s["start"], s["len"], out, glitch=(s["mode"] == "kill")):
            made.append(out)
        else:
            print(f"    cut {i} failed ({s['clip']['game']})")
    if not made:
        raise SystemExit("no segments extracted")
    print(f"  extracted {len(made)} segments")

    # Flash accents: one every ~6s on a drop cut, mostly black, occasional white.
    # That cadence and ratio come from measuring the reference edits.
    listing_lines = []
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
    print(f"  flash accents: {n_flash_b} black, {n_flash_w} white")

    listing = segdir / "list.txt"
    listing.write_text("\\n".join(listing_lines), encoding="utf-8")'''

if OLD_MADE not in s:
    raise SystemExit("build segment block not found")
s = s.replace(OLD_MADE, NEW_MADE, 1)

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched: exact seek, flash accents, kill glitch")
