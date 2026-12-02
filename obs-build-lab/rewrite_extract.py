"""Rewrite extract() as a clean, explicit pipeline.

Why two passes for glitched cuts
--------------------------------
`-ss` is an OUTPUT option, so ffmpeg feeds the whole source through the
filtergraph and only then discards. With the graph seeing source frame 0,
`trim=end_frame=4` took the first four frames OF THE FILE, not of the segment -
and those were then thrown away by the seek. Measured result: glitched and plain
segments came out identical.

Same class of problem as retiming, which already needed two passes. So: cut the
segment plainly first (exact, output seek), then apply the effect to that clean
intermediate whose timestamps start at zero.

Pipeline by case:
  plain          one pass
  glitch         cut -> split by frame count, shift head, concat
  retime (pin)   cut -> setpts + atempo
  glitch+retime  cut -> glitch -> retime  (rare; kept simple and correct)
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

start = s.index("def extract(src: Path")
end = s.index("def _atempo_chain")

NEW = '''def _run(cmd: list, timeout: int = 1800) -> bool:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        print(f"    ffmpeg: {(r.stderr or '').strip()[:220]}")
    return r.returncode == 0


def extract(src: Path, start: float, length: float, out: Path,
            glitch: bool = False, heavy: bool = False,
            speed: float = 1.0, src_len: float | None = None) -> bool:
    """One cut, normalised to the output frame, with optional glitch and retime.

    Output seeking (-i before -ss) is exact; input seeking lands on the previous
    keyframe and holds it, which shows as a freeze at the head of every cut.

    Glitch and retime are BOTH two-pass, for the same reason: an output seek keeps
    the filtergraph seeing source timestamps, so a frame-index trim or a timeline
    guard inside the graph does not line up with the segment. Cutting plainly
    first gives a clean intermediate that starts at zero.
    """
    base_vf = (f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
               f"crop={OUT_W}:{OUT_H},fps={OUT_FPS},setsar=1")
    consume = length if src_len is None else src_len
    retime = abs(speed - 1.0) > 1e-6
    do_glitch = bool(glitch or heavy)

    enc_v = ["-c:v", "libx264", "-preset", "veryfast"]
    enc_a = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]

    if not do_glitch and not retime:
        return _run([FFMPEG, "-v", "error", "-y",
                     "-i", str(src),
                     "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, consume):.3f}",
                     "-vf", base_vf, *enc_v, "-crf", "20", *enc_a,
                     "-movflags", "+faststart", str(out)]) and out.is_file()

    # ---- pass 1: a clean cut, generous quality so pass 2 does not stack loss
    raw = out.with_name(out.stem + "_raw" + out.suffix)
    ok = _run([FFMPEG, "-v", "error", "-y",
               "-i", str(src),
               "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, consume):.3f}",
               "-vf", base_vf, *enc_v, "-crf", "14", *enc_a,
               "-movflags", "+faststart", str(raw)])
    if not ok or not raw.is_file():
        return False

    cur = raw
    try:
        # ---- pass 2a: glitch the first frames
        if do_glitch:
            shift = 18 if heavy else 10
            head_n = 6 if heavy else 4
            fx = f"rgbashift=rh={shift}:bh=-{shift}:edge=wrap"
            if heavy:
                fx += ",pixelize=w=48:h=27"
            g_out = out.with_name(out.stem + "_g" + out.suffix)
            fc = (f"[0:v]split=2[gh][gb];"
                  f"[gh]trim=end_frame={head_n},setpts=PTS-STARTPTS,{fx}[g1];"
                  f"[gb]trim=start_frame={head_n},setpts=PTS-STARTPTS[g2];"
                  f"[g1][g2]concat=n=2:v=1:a=0[v]")
            if not _run([FFMPEG, "-v", "error", "-y", "-i", str(cur),
                         "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
                         *enc_v, "-crf", "20", *enc_a,
                         "-movflags", "+faststart", str(g_out)]):
                return False
            cur = g_out

        # ---- pass 2b: retime (pins only)
        if retime:
            r_out = out if cur == raw else out
            if not _run([FFMPEG, "-v", "error", "-y", "-i", str(cur),
                         "-vf", f"setpts=PTS/{speed:.6f},fps={OUT_FPS},setsar=1",
                         "-af", _atempo_chain(speed),
                         *enc_v, "-crf", "20", *enc_a,
                         "-movflags", "+faststart", str(r_out)]):
                return False
        else:
            # move the finished file into place
            if cur != out:
                if out.exists():
                    out.unlink()
                os.replace(cur, out)

        return out.is_file() and out.stat().st_size > 2048
    finally:
        for tmp in (raw, out.with_name(out.stem + "_g" + out.suffix)):
            if tmp != out and tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


'''
s = s[:start] + NEW + s[end:]
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("extract() rewritten as an explicit pipeline")
