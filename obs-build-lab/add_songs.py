"""--songs: build one audio timeline from slices of several tracks.

The single-track path analyses one file and plans against it. For "two songs in
one video, different parts cut from each", the cleanest approach is to assemble
the soundtrack FIRST and then analyse that:

    "songA|0|40; songB|78|120"

is decoded, trimmed, cross-faded at the joins and concatenated into one file of
the requested duration. Everything downstream - onset detection, section
splitting, kills on beats, stingers, outro, EDL - then works unchanged, because
it only ever sees one continuous track.

Why fades
---------
A hard butt-join between two different masters is an audible click. Each internal
boundary gets a 15ms fade out and fade in, which is short enough to be inaudible
as a fade and long enough to kill the discontinuity.

Entries repeat if the list is shorter than the duration, so a 90s cut from two
30s slices loops them alternately rather than failing.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

# ------------------------------------------------------------------ assembler
helper = '''FADE = 0.015      # seconds; kills the click at a join without being audible


def parse_songs(spec: str) -> list[tuple[str, float, float]]:
    """Parse 'path|start|end; path|start|end' into validated tuples."""
    out = []
    for raw in (spec or "").split(";"):
        raw = raw.strip()
        if not raw:
            continue
        parts = [v.strip() for v in raw.split("|")]
        if len(parts) < 3:
            raise SystemExit(f"--songs entry needs PATH|start|end : {raw}")
        path = parts[0].strip('"')
        if not os.path.isfile(path):
            alt = os.path.join(HERE, path)
            if os.path.isfile(alt):
                path = alt
            else:
                raise SystemExit(f"--songs: file not found: {path}")
        a, b = float(parts[1]), float(parts[2])
        if b <= a:
            raise SystemExit(f"--songs: end must be after start : {raw}")
        out.append((path, a, b))
    if not out:
        raise SystemExit("--songs was empty")
    return out


def assemble_songs(spec: str, duration: float, out_path: Path) -> Path:
    """Decode, trim, fade and concat the slices into one track of `duration`."""
    entries = parse_songs(spec)

    parts: list[tuple[str, float, float]] = []
    total = 0.0
    i = 0
    while total < duration - 1e-6:
        path, a, b = entries[i % len(entries)]
        seg = min(b - a, duration - total)
        if seg <= 1e-6:
            break
        parts.append((path, a, seg))
        total += seg
        i += 1
        if i > 400:            # guard against a runaway loop
            break

    inputs, chains, labels = [], [], []
    for idx, (path, start, seg) in enumerate(parts):
        inputs += ["-ss", f"{start:.3f}", "-t", f"{seg:.3f}", "-i", path]
        ch = [f"[{idx}:a]"]
        # trim to the exact length, then fade both ends of every internal join
        ch.append(f"atrim=0:{seg:.3f}")
        ch.append("asetpts=PTS-STARTPTS")
        if idx > 0:
            ch.append(f"afade=t=in:st=0:d={FADE}")
        if idx < len(parts) - 1:
            ch.append(f"afade=t=out:st={max(0.0, seg - FADE):.3f}:d={FADE}")
        ch.append(f"aresample=48000[a{idx}]")
        chains.append(",".join(ch))
        labels.append(f"[a{idx}]")

    fc = ";".join(chains) + ";" + "".join(labels) + f"concat=n={len(parts)}:v=0:a=1[out]"

    cmd = [FFMPEG, "-v", "error", "-y", *inputs,
           "-filter_complex", fc, "-map", "[out]",
           "-t", f"{duration:.3f}",
           "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", str(out_path)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise SystemExit(f"song assembly failed: {(r.stderr or '').strip()[:300]}")

    print(f"  soundtrack assembled: {len(parts)} slice(s) -> {duration:.2f}s")
    for path, start, seg in parts:
        print(f"    {os.path.basename(path):28} {start:6.2f}s +{seg:.2f}s")
    return out_path


'''
anchor = "def build(args) -> int:"
if "def assemble_songs(" not in s:
    s = s.replace(anchor, helper + anchor, 1)

# ------------------------------------------------------- wire into build()
old = '''    music_path = Path(args.music)
    if not music_path.is_file():
        raise SystemExit(f"music not found: {music_path}")'''
new = '''    songs = getattr(args, "songs", "") or ""
    if songs:
        # --start is meaningless against a timeline that already begins at zero
        if float(getattr(args, "start", 0.0)) > 0.01:
            print("  note: --start is ignored with --songs; the timeline starts at 0")
        args.start = 0.0
        music_path = HERE / "_soundtrack.mp4"
        assemble_songs(songs, float(args.duration), music_path)
    else:
        music_path = Path(args.music)
        if not music_path.is_file():
            raise SystemExit(f"music not found: {music_path}")'''
if old not in s:
    raise SystemExit("music resolution block not found")
s = s.replace(old, new, 1)

# music becomes optional when songs is given
s = s.replace('    ap.add_argument("--music", required=True, help="audio file (wav/mp3/m4a)")',
'''    ap.add_argument("--music", default="",
                    help="single audio file (wav/mp3/m4a/opus)")
    ap.add_argument("--songs", default="",
                    help="assemble the soundtrack from several tracks: "
                         "\\"path|start|end; path|start|end\\" - entries repeat to "
                         "fill --duration")''')

s = s.replace('''    args = ap.parse_args()
    if not args.music and not args.songs:''', '''    args = ap.parse_args()
    if not args.music and not args.songs:''')
s = s.replace('    return build(ap.parse_args())',
'''    parsed = ap.parse_args()
    if not parsed.music and not parsed.songs:
        ap.error("one of --music or --songs is required")
    return build(parsed)''')

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("added --songs soundtrack assembly")
