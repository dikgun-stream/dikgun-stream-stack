"""Compose the promo's music bed.

Nothing sampled, nothing licensed: kick/snare/hats are synthesised, the bass and
chords are detuned saw stacks, and the risers are filtered noise. 120 BPM in D
minor, which is the tempo the stinger cards were already authored at (they are
0.70s, one beat at 120).

    python make_rage_track.py --seconds 100 --out ../assets/rage_track.wav
"""

from __future__ import annotations

import argparse
import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 120.0
BEAT = 60.0 / BPM


def env(n: int, attack: float, decay: float, power: float = 2.0) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    d = np.exp(-t / max(decay, 1e-4)) ** power
    return a * d


def kick(dur: float = 0.35) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 150.0 * np.exp(-t / 0.035) + 46.0
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.16)
    click = np.random.default_rng(1).normal(0, 1, n) * np.exp(-t / 0.004) * 0.35
    return body + click


def snare(dur: float = 0.28) -> np.ndarray:
    n = int(SR * dur)
    noise = np.random.default_rng(2).normal(0, 1, n) * env(n, 0.001, 0.075)
    tone = np.sin(2 * np.pi * 185.0 * np.arange(n) / SR) * env(n, 0.001, 0.05) * 0.5
    return noise * 0.8 + tone


def hat(dur: float = 0.06, open_: bool = False) -> np.ndarray:
    n = int(SR * (dur * (3 if open_ else 1)))
    x = np.random.default_rng(3).normal(0, 1, n)
    # crude high-pass: difference of adjacent samples, twice
    x = np.diff(np.diff(x, prepend=0), prepend=0)
    return x * env(len(x), 0.001, 0.02 if not open_ else 0.09)


def saw(freq: float, n: int, detune: int = 3, spread: float = 0.006) -> np.ndarray:
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k in range(detune):
        f = freq * (1.0 + spread * (k - (detune - 1) / 2))
        for h in range(1, 9):
            out += np.sin(2 * np.pi * f * h * t) / (h * 1.4)
    return out / (detune * 3.0)


def note(name: str) -> float:
    """Equal-temperament frequency for e.g. 'D2', 'Bb2', 'F#3'."""
    names = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7,
             "G#": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
    pitch, octave = name[:-1], int(name[-1])
    semis = names[pitch] + 12 * (octave + 1)
    return 440.0 * 2 ** ((semis - 69) / 12)


# D minor: i - VI - III - VII  (Dm - Bb - F - C), the classic epic progression
PROG = [("D2", ["D4", "F4", "A4"]),
        ("Bb1", ["Bb3", "D4", "F4"]),
        ("F2", ["F4", "A4", "C5"]),
        ("C2", ["C4", "E4", "G4"])]


def section_gain(bar: int) -> dict[str, float]:
    """Arrangement: intro -> build -> drop -> breakdown -> drop -> final push."""
    b = bar % 48
    if b < 4:    # intro: hats and bass only
        return {"kick": 0.0, "snare": 0.0, "hat": 0.55, "bass": 0.55, "stab": 0.0}
    if b < 8:    # build: kick enters
        return {"kick": 0.75, "snare": 0.0, "hat": 0.7, "bass": 0.75, "stab": 0.0}
    if b < 24:   # drop
        return {"kick": 1.0, "snare": 1.0, "hat": 1.0, "bass": 1.0, "stab": 1.0}
    if b < 28:   # breakdown: no kick, stabs and bass carry it
        return {"kick": 0.0, "snare": 0.35, "hat": 0.75, "bass": 0.6, "stab": 0.95}
    if b < 44:   # second drop
        return {"kick": 1.0, "snare": 1.0, "hat": 1.0, "bass": 1.0, "stab": 1.0}
    return {"kick": 1.0, "snare": 1.0, "hat": 1.0, "bass": 1.0, "stab": 1.25}


def build(seconds: float) -> np.ndarray:
    n = int(SR * seconds)
    L = np.zeros(n)
    R = np.zeros(n)
    rng = np.random.default_rng(7)

    bars = int(np.ceil(seconds / (BEAT * 4)))
    for bar in range(bars):
        t0 = bar * BEAT * 4
        if t0 >= seconds:
            break
        i0 = int(t0 * SR)
        gs = section_gain(bar)
        chord_bass, chord = PROG[bar % len(PROG)]

        # --- drums: four-on-the-floor kick, snare on 2 and 4, offbeat hats
        for beat in range(4):
            k = kick()
            off = i0 + int(beat * BEAT * SR)
            if off + len(k) < n:
                L[off:off + len(k)] += k * 0.9 * gs["kick"]
                R[off:off + len(k)] += k * 0.9 * gs["kick"]
            if beat in (1, 3):
                s = snare()
                off = i0 + int(beat * BEAT * SR)
                if off + len(s) < n:
                    L[off:off + len(s)] += s * 0.42 * gs["snare"]
                    R[off:off + len(s)] += s * 0.38 * gs["snare"]
            h = hat(open_=(beat == 3))
            off = i0 + int((beat + 0.5) * BEAT * SR)
            if off + len(h) < n:
                L[off:off + len(h)] += h * 0.16 * gs["hat"]
                R[off:off + len(h)] += h * 0.20 * gs["hat"]

        # --- bass: eighth notes on the root, alternating octave
        for eighth in range(8):
            step = eighth // 2
            octave_up = 1.0 if eighth % 2 else 0.5
            f = note(chord_bass) * (2.0 if octave_up > 0.6 else 1.0)
            nb = int(BEAT / 2 * SR)
            b = saw(f, nb, detune=2, spread=0.004) * env(nb, 0.004, 0.10, power=3)
            off = i0 + int(eighth * BEAT / 2 * SR)
            if off + nb < n:
                L[off:off + nb] += b * 0.30 * gs["bass"]
                R[off:off + nb] += b * 0.30 * gs["bass"]

        # --- chord stab on beat 1 and the "and" of 3 (the shonen hit)
        for at in (0.0, 2.5):
            nb = int(BEAT * 0.9 * SR)
            stab = np.zeros(nb)
            for nm in chord:
                stab += saw(note(nm), nb, detune=4, spread=0.008)
            stab = stab * env(nb, 0.006, 0.16, power=2) * 0.20
            off = i0 + int(at * BEAT * SR)
            if off + nb < n:
                L[off:off + nb] += stab * 1.05 * gs["stab"]
                R[off:off + nb] += stab * 0.85 * gs["stab"]

        # --- riser into every 8th bar
        if bar % 8 == 7:
            nb = int(BEAT * 4 * SR)
            nz = rng.normal(0, 1, nb)
            nz = np.diff(nz, prepend=0)
            rise = nz * np.linspace(0.02, 0.30, nb) ** 1.6
            off = i0
            if off + nb < n:
                L[off:off + nb] += rise
                R[off:off + nb] += rise[::-1] * 0.7

    # gentle master: high-pass rumble, soft clip, tail fade
    for ch in (L, R):
        ch[:] = np.diff(ch, prepend=0) * 0.15 + ch * 0.9
        np.tanh(ch * 1.25, out=ch)
        m = float(np.max(np.abs(ch)) or 1.0)
        ch *= 0.92 / m
    fade = int(SR * 1.2)
    L[-fade:] *= np.linspace(1, 0, fade)
    R[-fade:] *= np.linspace(1, 0, fade)
    return np.stack([L, R], axis=1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=100.0)
    ap.add_argument("--out", default="../assets/rage_track.wav")
    args = ap.parse_args()
    out = Path(__file__).resolve().parent / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    x = build(args.seconds)
    pcm = np.clip(x * 32767, -32768, 32767).astype("<i2")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"  {out}  {args.seconds:.0f}s  {out.stat().st_size / (1024*1024):.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
