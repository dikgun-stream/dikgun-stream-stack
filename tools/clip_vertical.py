#!/usr/bin/env python3
"""Turn a landscape OBS clip into the portrait (TikTok) framing - one recording,
two clips.

The vertical stream layout is defined by OBS's V_<scene> canvas, so the same
numbers are reused here:

    vertical canvas         1080x1920
    game band               cropped 420px each side of the 1920 frame,
                            scaled into 1080x1300 at y=0
    camera                  1080x623 at y=1297, lifted from where the camera
                            sits in the LANDSCAPE recording (1416,24 480x270)

The landscape recording already contains the game and the camera, so no second
encoder session is needed at capture time - this rebuilds the portrait frame in
ffmpeg afterwards. Overlay pages are NOT in the landscape recording, so the
derived clip is clean gameplay + facecam (which is what social clips want).

    python tools\\clip_vertical.py "Q:\\Game Clips\\Replay 2026-12-01 08-27-14.mp4"
    python tools\\clip_vertical.py --dir "Q:\\Game Clips" --all
    python tools\\clip_vertical.py <clip> --no-camera        # game band only
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

# --- geometry, mirroring the OBS vertical canvas ---------------------------
VERT_W, VERT_H = 1080, 1920
BAND_Y, BAND_W, BAND_H = 0, 1080, 1300
GAME_CROP_X, GAME_CROP_Y = 420, 0          # crop 420 each side of 1920
CAM_RECT_X, CAM_RECT_Y, CAM_RECT_W, CAM_RECT_H = 0, 1297, 1080, 623
CAM_SRC_X, CAM_SRC_Y, CAM_SRC_W, CAM_SRC_H = 1416, 24, 480, 270


def ffmpeg() -> str:
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or r"C:\ffmpeg\ffmpeg.exe"
    return exe


def probe(path: Path) -> dict:
    # shutil.which can return "ffmpeg.EXE" (uppercase) - a case-sensitive
    # replace left us calling ffmpeg with ffprobe flags and reading empty JSON
    exe = str(Path(ffmpeg()).with_name("ffprobe.exe"))
    if not Path(exe).is_file():
        exe = str(Path(ffmpeg()).with_name("ffprobe.EXE"))
    # one -show_entries with both sections: ffprobe honours only the LAST one,
    # which silently returned duration 0.0 for every converted clip
    out = subprocess.run([exe, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height,r_frame_rate:format=duration",
                          "-of", "json", str(path)],
                         capture_output=True, text=True, timeout=60).stdout
    d = json.loads(out or "{}")
    st = (d.get("streams") or [{}])[0]
    return {"w": int(st.get("width") or 0), "h": int(st.get("height") or 0),
            "fps": st.get("r_frame_rate", "0/1"),
            "duration": float((d.get("format") or {}).get("duration") or 0)}


def build_graph(use_camera: bool) -> str:
    """ffmpeg filter graph: landscape frame -> portrait 1080x1920."""
    parts = [
        f"[0:v]crop={BAND_W}:{BAND_H if False else 1080}:{GAME_CROP_X}:{GAME_CROP_Y},"
        f"scale={BAND_W}:{BAND_H}:flags=lanczos[band]",
    ]
    if use_camera:
        parts.append(
            f"[0:v]crop={CAM_SRC_W}:{CAM_SRC_H}:{CAM_SRC_X}:{CAM_SRC_Y},"
            f"scale={CAM_RECT_W}:{CAM_RECT_H}:flags=lanczos[cam]")
        parts.append(f"color=c=black:s={VERT_W}x{VERT_H}:d=1[bg0]")
        parts.append(f"[bg0][band]overlay=0:{BAND_Y}[t1]")
        parts.append(f"[t1][cam]overlay={CAM_RECT_X}:{CAM_RECT_Y}[v]")
    else:
        parts.append(f"color=c=black:s={VERT_W}x{VERT_H}:d=1[bg0]")
        parts.append(f"[bg0][band]overlay=0:{BAND_Y}[v]")
    return ";".join(parts)


def convert(src: Path, dst: Path, use_camera: bool, bitrate: str, preset: str) -> dict:
    info = probe(src)
    dur = info.get("duration") or 0.0
    g = build_graph(use_camera)
    # the colour source needs the clip's real duration
    g = g.replace(":d=1[bg0]", f":d={max(dur, 1.0):.3f}[bg0]")
    cmd = [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
           "-i", str(src),
           "-filter_complex", g,
           "-map", "[v]", "-map", "0:a?",
           "-c:v", "h264_nvenc", "-preset", preset, "-rc", "vbr",
           "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", bitrate,
           "-pix_fmt", "yuv420p", "-r", "60",
           "-c:a", "copy", "-movflags", "+faststart",
           str(dst)]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        # fall back to software x264 if NVENC is unavailable
        cmd[cmd.index("h264_nvenc")] = "libx264"
        for flag in ("-preset", preset, "-rc", "vbr"):
            if flag in cmd:
                cmd.remove(flag)
        if "-preset" not in cmd:
            cmd.insert(cmd.index("libx264") + 1, "-preset")
            cmd.insert(cmd.index("-preset") + 1, "medium")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if r.returncode != 0:
            return {"ok": False, "error": (r.stderr or "")[-400:]}
    out = probe(dst)
    return {"ok": True, "dst": str(dst), "duration": out.get("duration"),
            "size_mb": round(dst.stat().st_size / (1024 * 1024), 1),
            "seconds": round(time.time() - t0, 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", nargs="?", help="one landscape clip (mp4)")
    ap.add_argument("--dir", default="", help="folder of clips")
    ap.add_argument("--all", action="store_true", help="convert every clip in --dir")
    ap.add_argument("--no-camera", action="store_true", help="game band only")
    ap.add_argument("--bitrate", default="14M")
    ap.add_argument("--preset", default="p5")
    ap.add_argument("--out-dir", default="", help="default: alongside the source, <name> [vertical].mp4")
    args = ap.parse_args(argv)

    clips: list[Path] = []
    if args.clip:
        clips = [Path(args.clip)]
    elif args.dir:
        d = Path(args.dir)
        clips = sorted(d.glob("*.mp4")) if args.all else sorted(d.glob("*.mp4"))[:1]
        if args.all:
            clips = [c for c in clips if "[vertical]" not in c.name]
    if not clips:
        print("  no clip given - pass a file or --dir <folder> --all")
        return 2

    print(f"  {len(clips)} clip(s) -> portrait {VERT_W}x{VERT_H}"
          f"  camera={'yes' if not args.no_camera else 'no'}")
    for src in clips:
        if not src.is_file():
            print(f"  missing: {src}")
            continue
        out_dir = Path(args.out_dir) if args.out_dir else src.parent
        dst = out_dir / f"{src.stem} [vertical].mp4"
        print(f"  {src.name}  …", end="", flush=True)
        res = convert(src, dst, not args.no_camera, args.bitrate, args.preset)
        if res.get("ok"):
            print(f"  ok  {res['size_mb']}MB  {res['duration']:.1f}s  in {res['seconds']}s wall  -> {dst.name}")
        else:
            print(f"  FAILED: {res.get('error', '')[-200:]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
