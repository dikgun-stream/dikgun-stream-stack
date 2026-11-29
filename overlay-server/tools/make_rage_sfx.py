"""Generate the Super Saiyan sound effects.

Everything is synthesised here so the stack carries no sampled/copyrighted audio:
a charge-up rumble that loops, a transformation boom, and a power-down whoosh.

    python make_rage_sfx.py            # writes ../public/sfx/*.wav
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
OUT = Path(__file__).resolve().parent.parent / "public" / "sfx"


def write_wav(path: Path, x: np.ndarray, peak: float = 0.85) -> None:
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = np.stack([x, x], axis=1)
    m = float(np.max(np.abs(x)) or 1.0)
    x = (x / m) * peak
    pcm = np.clip(x * 32767.0, -32768, 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    """One-pole lowpass - enough to tame noise into a rumble."""
    a = np.exp(-2.0 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def charge(seconds: float = 2.6) -> np.ndarray:
    n = int(SR * seconds)
    t = np.arange(n) / SR
    # two detuned saws sweeping upward + band-limited noise, amplitude pumped 6x/s
    f = 42.0 + 55.0 * (t / seconds) ** 1.5
    saw = sum((np.sin(2 * np.pi * f * k * t) / k) for k in (1, 2, 3))
    noise = lowpass(np.random.default_rng(7).normal(0, 1, n), 900.0)
    pump = 0.65 + 0.35 * np.sin(2 * np.pi * 6.0 * t)
    env = np.minimum(1.0, t / 0.25) * (1.0 - 0.15 * (t / seconds))
    x = (0.55 * saw + 0.45 * noise * 0.6) * pump * env
    # loop-friendly: fade the last 80 ms into the first sample region
    fade = int(SR * 0.08)
    x[-fade:] *= np.linspace(1.0, 0.0, fade)
    return x


def boom(seconds: float = 2.4) -> np.ndarray:
    n = int(SR * seconds)
    t = np.arange(n) / SR
    rng = np.random.default_rng(11)
    noise = rng.normal(0, 1, n)
    # exploding noise: bright first, darkening as the sweep closes
    bright = lowpass(noise, 5200.0)
    dark = lowpass(noise, 260.0)
    sweep = np.exp(-t / 0.55)
    body = bright * (1 - sweep) * 0.5 + dark * sweep * 1.4
    thump_f = 78.0 * np.exp(-t / 0.5) + 34.0
    thump = np.sin(2 * np.pi * np.cumsum(thump_f) / SR) * np.exp(-t / 0.42)
    crackle = (rng.normal(0, 1, n) * (rng.random(n) > 0.997)) * np.exp(-t / 0.7) * 0.6
    env = np.exp(-t / 0.8)
    return (body + 0.9 * thump + crackle) * env


def revert(seconds: float = 1.7) -> np.ndarray:
    n = int(SR * seconds)
    t = np.arange(n) / SR
    f = 320.0 * np.exp(-t / 0.5) + 48.0
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR)
    noise = lowpass(np.random.default_rng(3).normal(0, 1, n), 700.0) * np.exp(-t * 1.4)
    env = np.minimum(1.0, t / 0.05) * np.exp(-t / 0.6)
    return (0.6 * tone + 0.5 * noise) * env


def main() -> int:
    write_wav(OUT / "charge.wav", charge(), peak=0.55)
    write_wav(OUT / "boom.wav", boom(), peak=0.9)
    write_wav(OUT / "revert.wav", revert(), peak=0.65)
    for f in sorted(OUT.glob("*.wav")):
        print(f"  {f.name}: {f.stat().st_size / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
