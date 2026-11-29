"""Shared driver for the offline clip scanners (kill / laughter / marker).

Every scanner needs the same plumbing: the CLI (`--root/--one/--all/--list/
--rescan` plus scanner-specific flags), the incremental JSON index written
atomically behind the scan lock, ffprobe durations, and the group -> pad ->
merge window builder. Only the per-frame scoring differs, and that stays in
each scanner.

The three scanners used to each carry a copy of all of this (with the merge
loop drifting apart field by field); they now call into here, so a fix to the
window logic lands once.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

import scan_lock

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".webm"}

DEFAULT_CLIP_ROOT = os.environ.get("DIKGUN_CLIPS", r"C:\Users\JR\Videos")


# ------------------------------------------------------------------ ffprobe

def duration(video: Path) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return float(out.stdout.strip())
    except Exception:  # noqa: BLE001
        return 0.0


# ------------------------------------------------------------------ library

def clip_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.suffix.lower() in VIDEO_EXTS)


def filter_by_game(files: list[Path], game: str | None) -> list[Path]:
    """Folder-name match on collapsed whitespace.

    Library folder names carry doubled spaces ("Rainbow Six  Siege"), so a plain
    substring match silently finds nothing.
    """
    if not game:
        return files

    def norm(x: str) -> str:
        return " ".join(x.lower().split())

    want = norm(game)
    return [p for p in files if want in norm(p.parent.name)]


# ------------------------------------------------------------------ windows

def segments_from_hits(times: list[float], pad: float, min_gap: float,
                       total: float | None = None,
                       window: Callable[[float, float, float, float], dict] | None = None,
                       merge_keys: tuple[str, ...] = ("last_at",)) -> list[dict]:
    """Turn hit timestamps into playable windows, merging overlaps.

    `window(start, end, first, last)` builds one window dict; the default is the
    kill index's shape. `merge_keys` are the extra per-window fields that must
    be max-merged when two windows overlap (last_at / laugh_until).
    """
    if window is None:
        def window(start, end, first, last):  # noqa: ANN001, ANN202
            return {"start": round(start, 2), "end": round(end, 2), "kills": None,
                    "first_at": round(first, 2), "last_at": round(last, 2)}

    if not times:
        return []
    groups = [[times[0], times[0]]]
    for t in times[1:]:
        if t - groups[-1][1] <= min_gap:
            groups[-1][1] = t
        else:
            groups.append([t, t])

    windows = []
    for first, last in groups:
        start = max(0.0, first - pad)
        end = last + pad
        if total:
            end = min(end, total)
        if end - start < 5.0:
            continue
        windows.append(window(start, end, first, last))

    windows.sort(key=lambda w: w["start"])
    merged: list[dict] = []
    for w in windows:
        if merged and w["start"] <= merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], w["end"])
            for k in merge_keys:
                if k in w and k in merged[-1]:
                    merged[-1][k] = max(merged[-1][k], w[k])
        else:
            merged.append(dict(w))
    return merged


# ------------------------------------------------------------------ index

def load_index(path: Path) -> dict:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    return {"files": {}}


def save_index(path: Path, idx: dict) -> None:
    scan_lock.atomic_write_json(path, idx)


# ------------------------------------------------------------------ driver

def scan_main(kind: str, index_path: Path, scan_one: Callable[[Path, argparse.Namespace], dict],
              extra_args: list[tuple[str, dict]] | None = None,
              game_required: bool = False,
              game_is_template: bool = False,
              summarize: Callable[[dict], str] | None = None,
              argv: list[str] | None = None) -> int:
    """The scanner CLI every scanner shares; `scan_one(path, args)` scores a file."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_CLIP_ROOT)
    ap.add_argument("--game", required=game_required,
                    help="game folder filter (kill) or template name (marker)")
    ap.add_argument("--one", help="scan a single file")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--rescan", action="store_true")
    for flags, kw in (extra_args or []):
        ap.add_argument(*flags, **kw)
    args = ap.parse_args(argv)

    if args.one:
        target = Path(args.one)
        print(f"scanning {target.name}")
        res = scan_one(target, args)
        print(json.dumps(res, indent=1))
        return 0 if res.get("ok") else 1

    root = Path(args.root)
    if not root.is_dir():
        print(f"clip root not found: {root}")
        return 2

    file_filter = getattr(args, "folder", None) if game_is_template else getattr(args, "game", None)
    files = filter_by_game(clip_files(root), file_filter)

    if args.list:
        for p in files:
            print(f"{duration(p):8.1f}s  {p.relative_to(root)}")
        print(f"{len(files)} files")
        return 0

    if not args.all:
        ap.print_help()
        return 1

    lock_dir = index_path.parent
    if not scan_lock.acquire(lock_dir, kind):
        return 1
    idx = load_index(index_path)
    todo = [p for p in files
            if args.rescan or str(p.relative_to(root)) not in idx["files"]]
    print(f"{len(files)} files, {len(todo)} to scan")

    for i, p in enumerate(todo, 1):
        rel = str(p.relative_to(root)).replace("\\", "/")
        print(f"[{i}/{len(todo)}] {rel}", flush=True)
        res = scan_one(p, args)
        idx["files"][rel] = res
        if res.get("ok") and res.get("segments"):
            print(f"    {len(res['segments'])} window(s)", flush=True)
        save_index(index_path, idx)

    scan_lock.release(lock_dir, kind)
    if summarize:
        print(summarize(idx))
    else:
        wins = sum(len(v.get("segments") or []) for v in idx["files"].values())
        print(f"done. {wins} windows across {len(idx['files'])} files")
    return 0
