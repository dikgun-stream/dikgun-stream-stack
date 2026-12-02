#!/usr/bin/env python3
"""Find cached Discord JS chunks by interesting labels, and extract context.

Discord's renderer is a lazy-loaded webpack bundle; the stream viewer / voice
channel chunks are only fetched when used. They are usually still in the
Chromium HTTP cache from normal use, so the code can be read offline.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

CACHE = Path(os.environ["APPDATA"]) / "discord" / "Cache" / "Cache_Data"
OUT = Path(__file__).resolve().parent / "scratch" / "cache_hits"
OUT.mkdir(parents=True, exist_ok=True)

PATTERNS = [
    b"Start watching multiple streams",
    b"View all streams",
    b"Pop Out Stream",
    b"Pop Out Video",
    b"Grid View",
    b"Stream Volume",
    b"Only show watched streams",
    b"Watch Stream",
    b"Join Stream",
    b"/popout/",
    b"popoutWindowIcon",
    b"streamVolume",
    b"setStreamVolume",
    b"STREAM_VOLUME",
]


def main() -> int:
    if not CACHE.exists():
        print(f"no cache dir: {CACHE}")
        return 1
    files = [p for p in CACHE.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    print(f"cache: {len(files)} files, {total/1e6:.1f} MB")

    hits: dict[bytes, list[tuple[Path, int]]] = {p: [] for p in PATTERNS}
    for i, p in enumerate(files):
        try:
            data = p.read_bytes()
        except Exception:
            continue
        for pat in PATTERNS:
            if not hits[pat] and pat in data:
                hits[pat].append((p, data.find(pat)))

    for pat, found in hits.items():
        label = pat.decode("utf-8", "replace")
        print(f"\n=== {label!r}: {len(found)} file(s)")
        for p, off in found[:3]:
            print(f"   {p.relative_to(CACHE)}  offset {off}  size {p.stat().st_size}")

    # save chunk-sized context around each distinct cache file hit
    seen_files = set()
    for pat, found in hits.items():
        for p, off in found:
            if p in seen_files:
                continue
            seen_files.add(p)
            try:
                data = p.read_bytes()
            except Exception:
                continue
            # a chunk is a whole JS file inside the simple-cache entry; keep it
            # all when it looks like JS text, else 200 KB around the hit
            text = data.decode("utf-8", "replace")
            target = OUT / re.sub(r"[^A-Za-z0-9_.-]", "_", p.name)[:80]
            target = target + ".js.txt"
            if len(data) > 8_000_000:
                start = max(0, off - 2_000_000)
                text = data[start:start + 4_000_000].decode("utf-8", "replace")
            target.write_text(text, encoding="utf-8")
            print(f"   wrote {target.name} ({len(text)} chars)")
    print(f"\nfiles written: {len(seen_files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
