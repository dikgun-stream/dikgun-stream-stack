"""Add --pin to promo_build: force a specific source range into a time window.

A pin replaces the planned shots starting at or after a given video time, taking
exactly the duration they occupied. That keeps total timing identical, so every
later cut stays on its beat and the existing stinger/outro compensation is
untouched. The source range is then speed-fitted into the slot.

Also adds speed support to extract(), which needs a video retime (setpts) and a
chained atempo for the audio, because atempo only accepts 0.5-2.0 per instance.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

# ------------------------------------------------------------------ 1. resolve
s = s.replace('''def resolve(clip: dict) -> Path | None:
    root = ROOTS.get(clip.get("mount") or "videos")''',
'''def resolve(clip: dict) -> Path | None:
    if clip.get("path"):
        p = Path(clip["path"])
        return p if p.is_file() else None
    root = ROOTS.get(clip.get("mount") or "videos")''')

# -------------------------------------------------------------- 2. atempo chain
s = s.replace('''def extract(src: Path, start: float, length: float, out: Path,
            glitch: bool = False, heavy: bool = False) -> bool:''',
'''def _atempo_chain(speed: float) -> str:
    """atempo accepts 0.5-2.0 per instance, so extreme ratios are chained."""
    parts = []
    v = float(speed)
    while v > 2.0:
        parts.append(2.0)
        v /= 2.0
    while v < 0.5:
        parts.append(0.5)
        v /= 0.5
    parts.append(v)
    return ",".join(f"atempo={p:.4f}" for p in parts)


def extract(src: Path, start: float, length: float, out: Path,
            glitch: bool = False, heavy: bool = False,
            speed: float = 1.0, src_len: float | None = None) -> bool:''')

s = s.replace('''        if heavy:
            vf += ",pixelize=w=48:h=27:enable='lt(t,0.05)'"''',
'''        if heavy:
            vf += ",pixelize=w=48:h=27:enable='lt(t,0.05)'"

    consume = length if src_len is None else src_len
    af_args = []
    if abs(speed - 1.0) > 1e-6:
        # retime video after the fps filter so cadence stays constant
        vf += f",setpts=PTS/{speed:.6f},fps={OUT_FPS}"
        af_args = ["-af", _atempo_chain(speed)]''')

s = s.replace('''        "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, length):.3f}",''',
              '''        "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, consume):.3f}",''')

s = s.replace('''        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(out),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)''',
'''        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(out),
    ]
    if af_args:
        cmd[-7:-7] = af_args
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)''')

# -------------------------------------------------------------------- 3. pins
s = s.replace('''def build(args) -> int:''',
'''def apply_pin(shots: list[dict], path: str, src_start: float, src_end: float,
              at: float, min_len: float = 3.0) -> tuple[list[dict], dict | None]:
    """Replace the planned shots at/after `at` with one forced source range.

    The slot keeps the exact duration of the shots it replaces, so nothing after
    it shifts and the beat grid is preserved. The source is speed-fitted to it.
    """
    idx = next((i for i, sh in enumerate(shots) if sh["at"] >= at - 1e-6), None)
    if idx is None:
        print(f"  pin: nothing at or after {at:.2f}s - ignored")
        return shots, None

    slot, j = 0.0, idx
    while j < len(shots) and slot < min_len - 1e-6:
        slot += shots[j]["len"]
        j += 1

    src_span = max(0.1, src_end - src_start)
    pin = {
        "clip": {"path": path, "game": "Battlefield 6"},
        "start": src_start, "src_len": src_span, "len": slot,
        "mode": "pin", "speed": src_span / slot, "at": at,
        "label": os.path.basename(path),
    }
    out = shots[:idx] + [pin] + shots[j:]

    t = out[0]["at"]
    for sh in out:
        sh["at"] = round(t, 2)
        t += sh["len"]

    print(f"  pin '{os.path.basename(path)}' {src_start:.1f}-{src_end:.1f}s "
          f"-> {slot:.2f}s slot ({pin['speed']:.2f}x), replacing {j - idx} shot(s)")
    return out, pin


def build(args) -> int:''')

# wire pins in after planning
s = s.replace('''    if args.dry_run:
        for s in shots[:25]:''',
'''    for spec in (getattr(args, "pin", "") or "").split(";"):
        spec = spec.strip()
        if not spec:
            continue
        try:
            path, s0, s1, at = [v.strip() for v in spec.split("|")]
            shots, _ = apply_pin(shots, path, float(s0), float(s1), float(at))
        except (ValueError, IndexError):
            print(f"  pin ignored, need PATH|src_start|src_end|at : {spec}")

    if args.dry_run:
        for s in shots[:25]:''')

# extraction call with speed
s = s.replace('''        if extract(src, s["start"], s["len"], out,
                   glitch=(s["mode"] == "kill"),
                   heavy=bool(s.get("heavy"))):''',
'''        if extract(src, s["start"], s["len"], out,
                   glitch=(s["mode"] == "kill"),
                   heavy=bool(s.get("heavy")),
                   speed=float(s.get("speed", 1.0)),
                   src_len=s.get("src_len")):''')

# cli
s = s.replace('''    ap.add_argument("--outro", default="", help="mp4 to append as the outro; "
                    "gameplay is shortened to make room for it")''',
'''    ap.add_argument("--outro", default="", help="mp4 to append as the outro; "
                    "gameplay is shortened to make room for it")
    ap.add_argument("--pin", default="", help="force a source range into a window: "
                    "PATH|src_start|src_end|at, semicolon-separated for several")''')

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("promo_build: --pin and speed-aware extract added")
