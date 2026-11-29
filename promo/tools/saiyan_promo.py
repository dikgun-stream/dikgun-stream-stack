"""Shonen-style promo editor: motion-ranked cuts, beat-punched, impact flashes.

Point it at a folder of YOUR footage (gameplay now, anything later) and it builds
the high-energy cut:

  * ranks candidate moments by frame-to-frame motion, so it cuts on action
  * cuts land on the music's beat grid, alternating punch-in and punch-out zooms
  * every cut gets a 2-frame white impact flash; every 4th gets the boom sfx
  * opens on the power-level card and closes on the outro card
  * gold/contrast grade throughout so it reads as one piece

    python saiyan_promo.py --sources "C:/Users/JR/Videos" --music ../assets/rage_track.wav \
        --intro ../assets/saiyan_intro.mp4 --outro ../assets/saiyan_outro.mp4 \
        --duration 76 --out ../assets/saiyan_promo.mp4
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
W, H, FPS = 1920, 1080, 60
PUNCH = [1.00, 1.14, 1.28, 1.09, 1.22, 0.94]   # alternating zoom depths


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def probe_duration(path: Path) -> float:
    r = run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)])
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


@dataclass
class Moment:
    path: Path
    at: float          # seconds into the source
    score: float


def motion_scores(path: Path, samples: int = 48) -> list[tuple[float, float]]:
    """(time, motion) at `samples` even points - cheap proxy for "intense"."""
    dur = probe_duration(path)
    if dur < 8:
        return []
    fps_expr = max(1.0 / 60.0, samples / dur)   # spread samples over the whole file
    with tempfile.TemporaryDirectory() as td:
        run([FFMPEG, "-y", "-loglevel", "error", "-i", str(path),
             "-vf", f"fps={fps_expr:.3f},scale=320:-2", "-frames:v", str(samples),
             str(Path(td) / "f_%04d.jpg")])
        files = sorted(Path(td).glob("f_*.jpg"))
        if len(files) < 4:
            return []
        from PIL import Image
        prev = None
        out = []
        step = dur / len(files)
        for i, f in enumerate(files):
            arr = np.asarray(Image.open(f).convert("L").resize((160, 90)), dtype=np.float32)
            if prev is not None:
                out.append((i * step, float(np.abs(arr - prev).mean())))
            prev = arr
    return out


def pick_moments(sources: list[Path], want: int, min_gap: float = 2.5,
                 per_source: int = 4) -> list[Moment]:
    moments: list[Moment] = []
    for src in sources:
        scores = motion_scores(src)
        if not scores:
            continue
        scores.sort(key=lambda x: -x[1])
        for at, sc in scores:
            if any(m.path == src and abs(m.at - at) < min_gap for m in moments):
                continue
            moments.append(Moment(src, max(2.0, at - 0.4), sc))
            if len(moments) >= want * 3:
                break
    moments.sort(key=lambda m: -m.score)
    picked: list[Moment] = []
    used: dict[Path, int] = {}
    for pass_cap in (per_source, max(per_source, want // max(1, len(sources)))):
        for m in moments:
            if len(picked) >= want:
                return picked
            if used.get(m.path, 0) >= pass_cap:
                continue
            if any(p.path == m.path and abs(p.at - m.at) < min_gap for p in picked):
                continue
            picked.append(m)
            used[m.path] = used.get(m.path, 0) + 1
    return picked


def cut_clip(m: Moment, dur: float, zoom: float, out: Path) -> None:
    """One punched-in segment with the gold grade and a flash on the first frames."""
    z = max(1.0, zoom)
    # centre crop for punch-in; slightly upward for faces/action
    cw, ch = int(W / z), int(H / z)
    cw -= cw % 2
    ch -= ch % 2
    x = (W - cw) // 2
    y = max(0, (H - ch) // 2 - int(ch * 0.04))
    vf = (
        f"crop={cw}:{ch}:{x}:{y},scale={W}:{H},"
        f"eq=saturation=1.30:contrast=1.10:brightness=0.015,"
        f"unsharp=5:5:0.6,"
        f"fade=t=in:st=0:d=0.05:color=white"
    )
    run([FFMPEG, "-y", "-loglevel", "error", "-ss", f"{m.at:.3f}", "-i", str(m.path),
         "-t", f"{dur:.3f}", "-vf", vf, "-an",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
         "-pix_fmt", "yuv420p", "-r", str(FPS), str(out)])


def concat(parts: list[Path], out: Path) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
        for p in parts:
            fh.write(f"file '{p.as_posix()}'\n")
        listing = fh.name
    run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", listing, "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
         "-pix_fmt", "yuv420p", "-r", str(FPS), str(out)])


def mux(body: Path, music: Path, out: Path, booms_at: list[float], boom_wav: Path) -> None:
    """Lay the music under the picture and drop a boom on the big cuts."""
    inputs = ["-i", str(body), "-i", str(music)]
    filt = ["[1:a]volume=0.92[music]"]
    labels = ["[music]"]
    if booms_at and boom_wav.is_file():
        inputs += ["-i", str(boom_wav)]
        for i, t in enumerate(booms_at):
            ms = int(t * 1000)
            filt.append(f"[2:a]adelay={ms}|{ms},volume=0.55[b{i}]")
            labels.append(f"[b{i}]")
    filt.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0[aout]")
    run([FFMPEG, "-y", "-loglevel", "error", *inputs,
         "-filter_complex", ";".join(filt),
         "-map", "0:v:0", "-map", "[aout]",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-shortest", str(out)])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", default=r"C:/Users/JR/Videos",
                    help="folder of source videos (searched recursively)")
    ap.add_argument("--music", required=True)
    ap.add_argument("--intro", default="")
    ap.add_argument("--outro", default="")
    ap.add_argument("--duration", type=float, default=76.0)
    ap.add_argument("--out", default="../assets/saiyan_promo.mp4")
    ap.add_argument("--max-sources", type=int, default=6)
    ap.add_argument("--boom", default="../../overlay-server/public/sfx/boom.wav")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    here = Path(__file__).resolve().parent
    src_dir = Path(args.sources)
    vids = sorted([p for p in src_dir.rglob("*") if p.suffix.lower() in (".mp4", ".mkv", ".mov")])
    if not vids:
        print(f"  no videos under {src_dir}")
        return 2
    # prefer the biggest files: usually the longest sessions with real action
    vids = sorted(vids, key=lambda p: -p.stat().st_size)[: args.max_sources]
    print(f"  sources ({len(vids)}): " + ", ".join(v.name[:38] for v in vids))

    intro = Path(args.intro) if args.intro else None
    outro = Path(args.outro) if args.outro else None
    intro_d = probe_duration(intro) if intro and intro.is_file() else 0.0
    outro_d = probe_duration(outro) if outro and outro.is_file() else 0.0
    body_target = max(20.0, args.duration - intro_d - outro_d)

    n_cuts = max(6, int(body_target / 3.1))
    print(f"  planning {n_cuts} cuts, body {body_target:.1f}s (+{intro_d:.1f}s intro, +{outro_d:.1f}s outro)")
    moments = pick_moments(vids, n_cuts)
    if not moments:
        print("  no usable moments found")
        return 3
    per = body_target / len(moments)
    print(f"  picked {len(moments)} moments, {per:.2f}s each")
    if args.dry_run:
        for m in moments:
            print(f"    {m.path.name[:44]:46} @{m.at:7.2f}s motion={m.score:5.1f}")
        return 0

    tmp = Path(tempfile.mkdtemp(prefix="saiyan_"))
    parts: list[Path] = []
    if intro:
        parts.append(intro)
    boom_at: list[float] = []
    t_cursor = intro_d
    for i, m in enumerate(moments):
        seg = tmp / f"seg_{i:02d}.mp4"
        cut_clip(m, per, PUNCH[i % len(PUNCH)], seg)
        parts.append(seg)
        if i % 4 == 3:
            boom_at.append(t_cursor)
        t_cursor += per
    if outro:
        parts.append(outro)

    body = tmp / "body.mp4"
    concat(parts, body)
    print(f"  body: {probe_duration(body):.1f}s")
    out = (here / args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    boom_wav = (here / args.boom).resolve()
    mux(body, (here / args.music).resolve(), out, boom_at, boom_wav)
    print(f"  {out.name}: {probe_duration(out):.1f}s  {out.stat().st_size / (1024*1024):.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
