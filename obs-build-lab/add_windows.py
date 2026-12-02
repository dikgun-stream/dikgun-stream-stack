"""Expose play windows with context instead of one padded blob.

The player was seeking to `dur * startFrac + random(30)` - a random point in the
file, completely ignoring the highlight. That is why R6 clips opened on drone
shooting in the prep phase: the kill was at 104s and playback started at ~12s.

This adds `windows` to each highlight: the segments actually worth watching,
with lead-in and tail, and segments closer together than `merge_gap` joined so
the result does not stutter through the good bit.
"""

import io
import os
import re

P = os.path.join(
    r"C:\Users\JR\Documents\deepseek-harness\default-workspace\overlay-server",
    "server.py")

s = io.open(P, encoding="utf-8").read()
before = s

HELPER = '''

# How much context a moment gets. Five seconds of lead-in is roughly one
# engagement's warning; three seconds of tail is enough to see the result without
# sitting through the reload.
PLAY_PAD_BEFORE = 5.0
PLAY_PAD_AFTER = 3.0
# Moments closer together than this play straight through rather than cutting
# away and back, which would feel choppier than leaving the gap in.
PLAY_MERGE_GAP = 30.0


def _play_windows(spans, duration=None, pad_before=PLAY_PAD_BEFORE,
                  pad_after=PLAY_PAD_AFTER, merge_gap=PLAY_MERGE_GAP):
    """Padded, merged play spans from raw [start, end] moment spans.

    Overlapping or near-adjacent spans are joined so the player never cuts out
    of something interesting only to cut back in a second later.
    """
    if not spans:
        return []
    padded = []
    for a, b in spans:
        try:
            a, b = float(a), float(b)
        except (TypeError, ValueError):
            continue
        if b < a:
            a, b = b, a
        x = max(0.0, a - pad_before)
        y = b + pad_after
        if duration:
            y = min(y, float(duration))
        if y - x >= 1.0:
            padded.append([x, y])
    if not padded:
        return []
    padded.sort(key=lambda r: r[0])
    merged = [padded[0]]
    for a, b in padded[1:]:
        if a - merged[-1][1] <= merge_gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [[round(a, 2), round(b, 2)] for a, b in merged]

'''

anchor = '\n\n# --------------------------------------------------------------------- checklists'
if "_play_windows" not in s:
    if anchor in s:
        s = s.replace(anchor, HELPER + anchor, 1)
    else:
        raise SystemExit("could not find an insertion point for the helper")

# ---- curated branch: keep the hand-picked window, no padding
s = s.replace(
'''                      "peak": None,
                      "source": "curated",
                      "label": it.get("label"),
                  })''',
'''                      "peak": None,
                      "source": "curated",
                      "label": it.get("label"),
                      # curated windows are already exactly what was labelled
                      "windows": [[round(start, 2), round(end, 2)]],
                  })''')

# ---- scanned branch: derive a moment span per segment
s = s.replace(
'''                  out.append({
                      "rel": rel,
                      "mount": meta.get("mount", "videos"),
                      "game": meta["game"],
                      "title": meta["title"],
                      "start": round(start, 2),
                      "len": round(end - start, 2),
                      "kills": seg.get("kills") if label != "marker" else seg.get("hits"),
                      "laugh_at": seg.get("laugh_at"),
                      "peak": res.get("peak") or res.get("peak_score"),
                      "source": label,
                  })''',
'''                  # the moment itself, not the padded segment
                  if label == "laughter":
                      moment_a = seg.get("laugh_at")
                      moment_b = max(float(seg.get("laugh_at") or 0),
                                     float(seg.get("laugh_until") or 0)) or None
                  else:
                      moment_a = seg.get("first_at")
                      moment_b = seg.get("last_at")

                  spans = []
                  if moment_a is not None:
                      spans.append((moment_a,
                                    moment_b if moment_b is not None else moment_a))
                  windows = _play_windows(spans, res.get("duration"))

                  out.append({
                      "rel": rel,
                      "mount": meta.get("mount", "videos"),
                      "game": meta["game"],
                      "title": meta["title"],
                      "start": round(start, 2),
                      "len": round(end - start, 2),
                      "kills": seg.get("kills") if label != "marker" else seg.get("hits"),
                      "laugh_at": seg.get("laugh_at"),
                      "peak": res.get("peak") or res.get("peak_score"),
                      "source": label,
                      "windows": windows,
                  })''')

if s == before:
    raise SystemExit("nothing changed")

io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("server patched")
print("  helper added   :", "_play_windows" in s)
print("  curated windows:", s.count('"windows": [[round(start, 2)'))
print("  scanned windows:", s.count('"windows": windows'))
