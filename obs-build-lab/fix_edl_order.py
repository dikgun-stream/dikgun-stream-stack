"""Make the EDL post-compensation, so an EDL round-trip is faithful.

The EDL was written before the stinger time compensation ran, so it stored
pre-trim shot lengths. Rendering from it re-trimmed every kill shot, moving ~40
cache keys and turning a one-shot edit into a 39-shot re-encode.

Fix: measure the stinger duration from the rendered PNG frame count (exact, and
available before any encoding), then apply accents + compensation BEFORE the EDL
is saved and before --dry-run. --from-edl then skips compensation entirely,
because the EDL already encodes the final design.
"""

import io
import os

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\obs-build\promo",
    "promo_build.py")

s = io.open(P, encoding="utf-8").read()

# ---------------------------------------------------------------- helper
if "def stinger_seconds(" not in s:
    helper = '''def stinger_seconds() -> float:
    """Duration of one stinger, from the rendered frame count.

    Exact, and known before anything is encoded - which lets the timing
    compensation run during planning rather than after the encode starts.
    """
    d = Path(STING) / "DIKGUN"
    if not d.is_dir():
        return 0.0
    n = len(list(d.glob("f_*.png")))
    return n / float(OUT_FPS) if n else 0.0


'''
    s = s.replace("def segment_key(", helper + "def segment_key(", 1)

# --------------------------- apply accents + compensation during planning
old_save_anchor = '''    # ---- render from a hand-edited EDL instead of re-planning.'''
new_block = '''    # ---- accents and the timing compensation, applied BEFORE the EDL is
    # written. A stinger occupies video time the music does not wait for, so each
    # one's duration is taken out of the shots that follow. Doing this during
    # planning is what makes a saved EDL final rather than a pre-trim snapshot.
    flash_every = 6
    accent_before: set[int] = set()
    stinger_count = 0 if args.mode == "edit" else len(
        [d for d in ("D", "DI", "DIK", "DIKG", "DIKGU", "DIKGUN")
         if (Path(STING) / d).is_dir()])
    if stinger_count:
        _n = 0
        for _i, _sh in enumerate(shots):
            if (_sh["mode"] == "kill" and _i % flash_every == 0 and _i > 0
                    and _n < stinger_count):
                accent_before.add(_i)
                _n += 1

    stinger_secs = stinger_seconds() if accent_before else 0.0
    if getattr(args, "from_edl", "") or "":
        # the EDL is the finished design; do not re-trim it
        accent_before = {i for i in accent_before}
        stinger_secs_used = 0.0
    else:
        stinger_secs_used = stinger_secs

    if stinger_secs_used and accent_before:
        print(f"  stinger duration {stinger_secs_used:.2f}s - compensated out of "
              f"the following shots")
        carry = 0.0
        for _i, _sh in enumerate(shots):
            if _i in accent_before:
                carry += stinger_secs_used
            if carry > 0.0 and _sh.get("mode") != "pin":
                take = min(carry, max(0.0, _sh["len"] - 0.40))
                _sh["len"] -= take
                carry -= take
        if carry > 0.05:
            print(f"  warning: {carry:.2f}s of stinger time could not be absorbed")

    # ---- render from a hand-edited EDL instead of re-planning.'''
if old_save_anchor not in s:
    raise SystemExit("EDL save anchor not found")
s = s.replace(old_save_anchor, new_block, 1)

# --------------------------- remove the old late compensation block
start = s.index("    # A stinger occupies video time that the music does not wait for. Inserting")
end = s.index("    made: list = []")
s = s[:start] + s[end:]

# the old block also owned stinger_secs; re-point it at the planning value
s = s.replace('''    stinger_secs = 0.0
    if stinger_files:
        try:
            d = subprocess.run(
                [FFPROBE, "-v", "error", "-show_entries", "format=duration",
                 "-of", "csv=p=0", str(stinger_files[0])],
                capture_output=True, text=True, timeout=120).stdout.strip()
            stinger_secs = float(d or 0)
        except (ValueError, subprocess.SubprocessError):
            stinger_secs = 0.0
    if stinger_secs:
        print(f"  stinger duration {stinger_secs:.2f}s - compensated out of the "
              f"following shots")
''', "")

# the old block also recomputed accent_before; drop that duplicate
s = s.replace('''    flash_every = 6
    accent_before: set[int] = set()
    _n = 0
    for _i, _s in enumerate(shots):
        if (_s["mode"] == "kill" and _i % flash_every == 0 and _i > 0
                and stinger_files and _n < len(stinger_files)):
            accent_before.add(_i)
            _n += 1

''', "")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("compensation moved into planning; EDL is now final")
