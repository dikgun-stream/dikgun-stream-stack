# DikGun Display

A small Rust desktop app that replaces RivaTuner's colour-scheme hotkeys:
monitor gamma presets (Night / Gamma 1 / Gamma 2 / Reset) with global hotkeys
and a clean dark UI — plus a CLI for the Stream Deck.

```
 dikgun-display                 open the window (UI + global hotkeys)
 dikgun-display list            monitors with real EDID names (not "Generic PnP Monitor")
 dikgun-display apply night     apply a preset: night | gamma1 | gamma2 | reset
 dikgun-display apply night --monitor BNQ     pick a monitor by name / vendor / device
 dikgun-display status          which preset each monitor is showing
```

## Monitor names

Windows only reports "Generic PnP Monitor" for every display. The app reads the
EDID block Windows stores under
`HKLM\SYSTEM\CurrentControlSet\Enum\DISPLAY\<id>\<instance>\Device Parameters\EDID`
and decodes the manufacturer code (`BNQ` → BenQ) and the model descriptor:

```
 1. ZOWIE XL LCD  [primary]     BenQ · BNQ7F52 · \\.\DISPLAY7 · 1920×1080 @ 240 Hz
 2. HP P204                      HP · HPN3631 · \\.\DISPLAY8 · 1600×900 @ 60 Hz
 3. Hisense                      Hisense · HEC0000 · \\.\DISPLAY6 · 1920×1080 @ 60 Hz
```

## Presets

The ramps were captured from RivaTuner's own schemes (`captured_ramps.json`) so
the look is identical to what the monitor showed before:

| preset | hotkey | ramp midpoint |
|---|---|---|
| Night | Ctrl + PageUp | 47872 |
| Gamma 1 | Ctrl + End | 41216 |
| Gamma 2 | Ctrl + PageDown | 42752 |
| Reset | — | 32896 (linear) |

Presets are applied per display output with `SetDeviceGammaRamp` on the
`\\.\DISPLAYn` DC — no driver, no service.

**Hotkeys are global while the window is open.** Ctrl+PageUp/PageDown/End are
the same keys RivaTuner registers; if RivaTuner is still running it holds
them, and the app says so in its footer. Close RivaTuner to hand them over.

## Build

```
cargo build --release        # target/release/dikgun-display.exe  (~156 KB)
```

Dependencies: `windows-sys` (Win32 bindings) and `winreg` (EDID registry read).
No C compiler needed.

## Integration

`dikgun-display` is also a library (`src/lib.rs`) — DikGun Studio depends on it
for its **Display** tab (monitor list + presets + "match stream to screen").
