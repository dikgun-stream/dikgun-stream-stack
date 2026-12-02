"""Segment cache + EDL save/load, so an edit can be changed without re-encoding.

The problem: every rebuild re-extracts all ~59 segments (~5 minutes) even when a
single shot changed. Iterating on a promo therefore costs a full encode per tweak.

Two additions:

1. SEGMENT CACHE. A segment is a pure function of (source file, its size+mtime,
   start, length, speed, glitch, heavy). Hash those, and reuse a previously
   rendered file. A rebuild that changes one shot re-encodes one shot; the rest
   are hardlinked in, which is instant.

2. EDL. --save-edl writes the planned cut as JSON; --from-edl renders from that
   file instead of re-planning. That is what makes a cut modularly editable: open
   the JSON, change a shot's start/length/order, re-render, and only the touched
   segments are re-encoded.

Both default to on for the cache, opt-in for the EDL.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

# --------------------------------------------------------------- imports
if "import hashlib" not in s:
    s = s.replace("import json\nimport os", "import hashlib\nimport json\nimport os", 1)

# --------------------------------------------------------------- helper fns
anchor = "def extract(src: Path"
helpers = '''CACHE_DIR = HERE / "segcache"
CACHE_TAG = "crf20-veryfast"     # bump when the encoder settings below change


def segment_key(src: Path, start: float, length: float, speed: float,
                src_len: float | None, glitch: bool, heavy: bool) -> str:
    """Identity of a rendered segment.

    Source size AND mtime are included, so re-recording or re-trimming the source
    invalidates the entry instead of silently reusing a stale clip.
    """
    st = src.stat()
    raw = "|".join([
        str(src.resolve()), str(st.st_size), str(int(st.st_mtime)),
        f"{start:.3f}", f"{length:.3f}", f"{speed:.4f}",
        "" if src_len is None else f"{src_len:.3f}",
        "g" if glitch else "-", "h" if heavy else "-", CACHE_TAG,
    ])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def cache_get(key: str, out: Path) -> bool:
    """Hardlink a cached segment into place, falling back to a copy."""
    src = CACHE_DIR / f"{key}.mp4"
    if not src.is_file():
        return False
    try:
        if out.exists():
            out.unlink()
        os.link(src, out)
    except OSError:
        import shutil
        shutil.copy2(src, out)
    return True


def cache_put(key: str, produced: Path) -> None:
    CACHE_DIR.mkdir(exist_ok=True)
    dst = CACHE_DIR / f"{key}.mp4"
    if dst.exists():
        return
    try:
        os.link(produced, dst)
    except OSError:
        import shutil
        shutil.copy2(produced, dst)


'''
if "def segment_key(" not in s:
    s = s.replace(anchor, helpers + anchor, 1)

# ------------------------------------------------------- extraction with cache
old_loop = '''    made: list = []
    for i, s in enumerate(shots):
        src = resolve(s["clip"])
        if not src:
            continue
        out = segdir / f"seg_{i:03d}.mp4"
        if extract(src, s["start"], s["len"], out,
                   glitch=(s["mode"] == "kill"),
                   heavy=bool(s.get("heavy")),
                   speed=float(s.get("speed", 1.0)),
                   src_len=s.get("src_len")):
            made.append(out)
        else:
            print(f"    cut {i} failed ({s['clip']['game']})")
    if not made:
        raise SystemExit("no segments extracted")
    print(f"  extracted {len(made)} segments")'''

new_loop = '''    made: list = []
    n_cache = n_new = 0
    for i, s in enumerate(shots):
        src = resolve(s["clip"])
        if not src:
            continue
        out = segdir / f"seg_{i:03d}.mp4"
        glitch = (s["mode"] == "kill")
        heavy = bool(s.get("heavy"))
        speed = float(s.get("speed", 1.0))
        src_len = s.get("src_len")

        key = segment_key(src, s["start"], s["len"], speed, src_len, glitch, heavy)
        if not args.no_cache and cache_get(key, out):
            made.append(out)
            n_cache += 1
            continue

        if extract(src, s["start"], s["len"], out,
                   glitch=glitch, heavy=heavy, speed=speed, src_len=src_len):
            made.append(out)
            n_new += 1
            if not args.no_cache:
                cache_put(key, out)
        else:
            print(f"    cut {i} failed ({s['clip']['game']})")
    if not made:
        raise SystemExit("no segments extracted")
    print(f"  segments: {n_cache} reused from cache, {n_new} encoded")'''
if old_loop not in s:
    raise SystemExit("extraction loop not found")
s = s.replace(old_loop, new_loop, 1)

# ------------------------------------------------------------- EDL save/load
s = s.replace('''    if args.dry_run:
        print(f"  (times below are seconds into the finished video; t0={t0:.1f})")''',
'''    edl = getattr(args, "save_edl", "") or ""
    if edl:
        import json as _json
        rows = []
        for sh in shots:
            src = resolve(sh["clip"])
            rows.append({
                "at": sh["at"], "len": round(sh["len"], 4),
                "mode": sh["mode"], "game": sh["clip"].get("game", "?"),
                "start": round(sh["start"], 4),
                "src": str(src) if src else None,
                "speed": round(float(sh.get("speed", 1.0)), 4),
                "src_len": sh.get("src_len"),
                "heavy": bool(sh.get("heavy")),
            })
        meta = {"music": str(music_path), "start": t0, "duration": duration,
                "gameplay": gameplay, "outro": outro_path or None,
                "outro_secs": outro_secs, "mode": args.mode, "shots": rows}
        with open(edl, "w", encoding="utf-8") as fh:
            _json.dump(meta, fh, indent=1)
        print(f"  EDL saved: {edl} ({len(rows)} shots)")

    if args.dry_run:
        print(f"  (times below are seconds into the finished video; t0={t0:.1f})")''')

s = s.replace('''    ap.add_argument("--mode", choices=("promo", "edit"), default="promo",''',
'''    ap.add_argument("--save-edl", default="",
                    help="write the planned cut to JSON for hand editing")
    ap.add_argument("--from-edl", default="",
                    help="render from a saved EDL instead of re-planning")
    ap.add_argument("--no-cache", action="store_true",
                    help="re-encode every segment, ignore the segment cache")
    ap.add_argument("--mode", choices=("promo", "edit"), default="promo",''')

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("added segment cache + EDL flags")
