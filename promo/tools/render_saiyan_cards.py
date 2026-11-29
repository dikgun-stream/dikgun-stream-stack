"""Render the Super Saiyan cards: cold open + outro.

Style is deliberately graphic rather than sampled: a black sky with lightning,
a rising gold aura, and a power-level counter that climbs 4,000 -> 9,001.

Every frame is generated here (numpy glow + PIL text), so the promo owns all of
its imagery.

    python render_saiyan_cards.py --out ../assets
"""

from __future__ import annotations

import argparse
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
FPS = 60
GOLD = (255, 212, 71)
GOLD_HOT = (255, 245, 190)
ORANGE = (255, 140, 0)
INK = (8, 10, 16)

FONT_DIR = Path("C:/Windows/Fonts")


def font(names: list[str], size: int) -> ImageFont.FreeTypeFont:
    for nm in names:
        p = FONT_DIR / nm
        if p.is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)


def sky() -> np.ndarray:
    """Black sky: vertical gradient, cold haze at the horizon, stars."""
    y = np.linspace(0, 1, H)[:, None]
    x = np.linspace(0, 1, W)[None, :]
    base = np.zeros((H, W, 3), dtype=np.float32)
    # deep blue-black at the top cooling to near-black at the bottom
    base[..., 2] = (1 - y) * 26 + 6
    base[..., 1] = (1 - y) * 16 + 4
    base[..., 0] = (1 - y) * 12 + 3
    # horizon haze
    haze = np.exp(-((y - 0.72) ** 2) / 0.02) * 22
    base[..., 2] += haze
    base[..., 0] += haze * 0.5
    rng = np.random.default_rng(4)
    stars = rng.random((H // 3, W // 3)) ** 12
    stars = np.repeat(np.repeat(stars, 3, axis=0), 3, axis=1)[:H, :W]
    base += (stars * 120)[..., None]
    del x
    return base


SKY = sky()


def glow_radial(cx: float, cy: float, radius: float, colour: tuple[int, int, int],
                strength: float) -> np.ndarray:
    """Cheap radial glow: build it small, then let PIL smooth it up."""
    sw, sh = 240, 135
    yy, xx = np.mgrid[0:sh, 0:sw]
    gx, gy = cx / W * sw, cy / H * sh
    gr = radius / W * sw
    d = np.sqrt((xx - gx) ** 2 + (yy - gy) ** 2) / max(gr, 1e-3)
    falloff = np.clip(1 - d, 0, 1) ** 2.2
    layer = np.zeros((sh, sw, 3), dtype=np.float32)
    for i in range(3):
        layer[..., i] = falloff * colour[i] * strength
    img = Image.fromarray(np.clip(layer, 0, 255).astype(np.uint8)).resize((W, H), Image.BILINEAR)
    img = img.filter(ImageFilter.GaussianBlur(40))
    return np.asarray(img, dtype=np.float32)


def lightning(draw: ImageDraw.ImageDraw, rng: np.random.Generator, n: int,
              colour: tuple[int, int, int], width: int) -> None:
    for _ in range(n):
        x = int(rng.integers(0, W))
        y = int(rng.integers(-40, int(H * 0.35)))
        pts = [(x, y)]
        for _ in range(rng.integers(4, 8)):
            x += int(rng.integers(-70, 70))
            y += int(rng.integers(30, 90))
            pts.append((x, y))
        draw.line(pts, fill=colour, width=width, joint="curve")


def centre_text(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont,
                y: float, fill, stroke=6, stroke_fill=(0, 0, 0),
                spacing_hint: float = 0.0) -> None:
    box = draw.textbbox((0, 0), text, font=f, stroke_width=stroke)
    tw = box[2] - box[0]
    draw.text(((W - tw) / 2 - box[0], y - box[1]), text, font=f, fill=fill,
              stroke_width=stroke, stroke_fill=stroke_fill)


def frame_intro(i: int, total: int) -> Image.Image:
    p = i / max(1, total - 1)
    rng = np.random.default_rng(1000 + i)
    img = SKY.copy()

    # aura rises with the counter; it also rotates heat between orange and gold
    heat = 0.35 + p * 0.9
    aura_r = 260 + p * 520
    img += glow_radial(W / 2, H * 0.74, aura_r, ORANGE, heat * 0.55)
    img += glow_radial(W / 2, H * 0.70, aura_r * 0.62, GOLD, heat * 0.75)

    # ambient pulse
    pulse = 0.5 + 0.5 * math.sin(i * 0.55)
    img += glow_radial(W / 2, H * 0.5, W * 0.7, (255, 236, 170), 0.05 + 0.05 * pulse)

    pic = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(pic)

    lightning(d, rng, int(1 + p * 5), (210, 232, 255), 3)
    pic = pic.filter(ImageFilter.GaussianBlur(0.6))
    d = ImageDraw.Draw(pic)

    f_lbl = font(["ariblk.ttf", "arialbd.ttf"], 58)
    f_num = font(["ariblk.ttf", "arialbd.ttf"], 210)
    f_shout = font(["ariblk.ttf", "arialbd.ttf"], 150)

    centre_text(d, "POWER LEVEL", f_lbl, H * 0.18, (232, 228, 210), stroke=5)

    # counter: 4,000 -> 9,001, with the last stretch overshooting for the joke
    value = 4000 + (9001 - 4000) * (p ** 1.7)
    if p > 0.93:
        shouts = ["IT'S OVER 9000!", "IT'S OVER 9000!!"]
        f = f_shout if i % 6 < 3 else f_num
        txt = shouts[0] if i % 12 < 6 else shouts[1]
        centre_text(d, txt, f, H * 0.40, GOLD_HOT, stroke=9, stroke_fill=(84, 26, 0))
    else:
        centre_text(d, f"{int(value):,}", f_num, H * 0.34, GOLD, stroke=8,
                    stroke_fill=(60, 24, 0))

    # bottom eyebrow builds in the last third
    if p > 0.55:
        f_small = font(["ariblk.ttf", "arialbd.ttf"], 46)
        centre_text(d, "RAGE  METER  ·  LIVE", f_small, H * 0.86,
                    (240, 214, 150), stroke=4)

    # final white impact
    if p > 0.965:
        k = (p - 0.965) / 0.035
        arr = np.asarray(pic, dtype=np.float32)
        arr = arr * (1 - k) + 255 * k
        pic = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    return pic


def frame_outro(i: int, total: int) -> Image.Image:
    p = i / max(1, total - 1)
    rng = np.random.default_rng(5000 + i)
    img = SKY.copy()
    pulse = 0.5 + 0.5 * math.sin(i * 0.22)
    img += glow_radial(W / 2, H * 0.52, 780, ORANGE, 0.30 + 0.12 * pulse)
    img += glow_radial(W / 2, H * 0.52, 460, GOLD, 0.42 + 0.18 * pulse)
    pic = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(pic)
    lightning(d, rng, 2 if i % 5 else 5, (205, 230, 255), 2)
    pic = pic.filter(ImageFilter.GaussianBlur(0.5))
    d = ImageDraw.Draw(pic)

    f_big = font(["ariblk.ttf", "arialbd.ttf"], 168)
    f_mid = font(["ariblk.ttf", "arialbd.ttf"], 68)
    f_small = font(["ariblk.ttf", "arialbd.ttf"], 50)

    centre_text(d, "GO SUPER SAIYAN", f_big, H * 0.26, GOLD_HOT, stroke=10,
                stroke_fill=(72, 30, 0))
    centre_text(d, "YELL AT THE GAME. THE METER DOES THE REST.", f_mid, H * 0.50,
                (238, 228, 205), stroke=6)
    if p > 0.25:
        centre_text(d, "twitch.tv/dikgun", f_mid, H * 0.64, (255, 255, 255), stroke=6)
    if p > 0.45:
        centre_text(d, "TIKTOK  ·  YOUTUBE  ·  EVERYWHERE", f_small, H * 0.76,
                    GOLD, stroke=5)

    if p < 0.06:  # open on a flash
        k = 1 - p / 0.06
        arr = np.asarray(pic, dtype=np.float32)
        arr = arr * (1 - k * 0.85) + 255 * (k * 0.85)
        pic = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    return pic


def encode(frames_dir: Path, pattern: str, out: Path, seconds: float) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-framerate", str(FPS), "-i", str(frames_dir / pattern),
           "-c:v", "libx264", "-preset", "medium", "-crf", "18",
           "-pix_fmt", "yuv420p", "-r", str(FPS), str(out)]
    subprocess.run(cmd, check=True)
    print(f"  {out.name}: {seconds:.1f}s")


def render(kind: str, frames: int, out_dir: Path) -> Path:
    fdir = out_dir / f"_{kind}_frames"
    fdir.mkdir(parents=True, exist_ok=True)
    for old in fdir.glob("f_*.png"):
        old.unlink()
    fn = frame_intro if kind == "intro" else frame_outro
    for i in range(frames):
        fn(i, frames).save(fdir / f"f_{i:04d}.png")
    out = out_dir / f"saiyan_{kind}.mp4"
    encode(fdir, "f_%04d.png", out, frames / FPS)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../assets")
    args = ap.parse_args()
    out_dir = (Path(__file__).resolve().parent / args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"  rendering cards to {out_dir}")
    render("intro", 180, out_dir)   # 3.0s
    render("outro", 300, out_dir)   # 5.0s
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
