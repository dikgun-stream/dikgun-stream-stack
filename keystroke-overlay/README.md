# Keystroke overlay for throw-timing tests

A borderless, always-on-top window that shows a running clock and your most
recent key / mouse-button presses, each stamped with the millisecond it
happened, and writes every event to a CSV log next to the script.

It is a separate window, not an OBS plugin — so make it a **scene source** and
it behaves exactly like your stream overlays: the replay buffer and the stream
both consume the same composed scene, so both contain it.

## Run

Double-click `start_overlay.bat`, or:

```
pythonw keystroke_overlay.py
```

Optional flags:

| flag | default | meaning |
|---|---|---|
| `--rows N` | 6 | how many recent presses to show |
| `--font-size N` | 16 | text size |
| `--width N` | 20 | overlay width in characters |
| `--pos bl\|br\|tl\|tr` | bl | which screen corner the window sits in |
| `--alpha 0.3-1.0` | 0.92 | window opacity |
| `--no-clickthrough` | (clicks pass through) | make the window clickable |
| `--verbose` | off | echo every event to stdout |

## Hotkeys

| key | action |
|---|---|
| F8 | reset the clock and write a `RESET` marker into the CSV |
| F9 | hide / show the overlay (logging continues) |
| F12 | quit |

## Getting it into the replay buffer (and stream)

The replay buffer is just a rolling recording of the composed scene — there is
no separate replay-buffer input. Anything in the scene is in both.

**Source route — recommended, works alongside Game Capture:**

1. In OBS: `+` → **Window Capture** → select **keystroke_overlay**.
2. Right-click the source → **Filters** → `+` → **Color Key** → pick **Black**.
3. Place/scale the source over your game capture in the scene (bottom-left or
   wherever suits you). The window itself can sit anywhere, even a second
   monitor — OBS positions the source, not the desktop window.

If the window list doesn't show it, set the source's **Capture Method** to
`Windows 10 (1903 and up)` / WGC.

**Desktop route:** add a **Display Capture** in the test scene instead. The
overlay lives on the desktop, so it is captured — but the game must be in
borderless/windowed (exclusive fullscreen isn't captured by Display Capture).

## Recording settings for a clean measurement

- Set **FPS** to at least 120 (Settings → Video) if your hardware allows; 60
  works for time-to-impact comparisons but 120 halves the frame-quantisation
  error.
- Replay buffer hotkeys in the current profile: start/stop `Ctrl+Alt+Backspace`,
  save clip `Alt+Backspace`.
- Keep a rough distance marker: stand at the same spot for every trial, aim at
  the same reference point, throw the same number of times per technique.

## Reading the result

- Each capture frame carries the overlay clock, so the throw's press time can
  be read straight off the footage.
- The CSV `keystroke_*.csv` has `wall_iso`, `mono_ms`, `event`, `name` columns;
  `mono_ms` is milliseconds since the overlay started, and a `RESET` marker
  (F8) re-zeroes the on-screen clock only — the CSV keeps running so events
  stay in one timeline.
- For "same conditions = faster throw": take frames from press to impact for
  technique A and for a normal throw at the same spot; compare frame counts.
  Absolute m/s needs a known distance (speed = distance / flight time).

## Precision notes

- Overlay text is rendered by the app and composited by OBS, so the visible
  event can land one capture frame after it happened (±8 ms at 120 fps). The
  CSV timestamps are the ground truth (±1 ms); the overlay is for eyeballing.
- Input latency (press → throw animation) is constant across trials, so it
  cancels out in a relative comparison.
- The tool only reads Windows input events from a separate process — the same
  mechanism streamer keyboard displays (NohBoard, Keyviz) use. It does not
  touch or inject into the game process.

## Files

- `keystroke_overlay.py` — the overlay
- `start_overlay.bat` — launcher (no console window)
- `keystroke_logs/` — created on first run
