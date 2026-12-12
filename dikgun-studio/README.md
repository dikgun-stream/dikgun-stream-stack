# DikGun Studio

The **single desktop app** for the DikGun stream: dashboard, video editing and
auto-clipping in one window, with native hooks into OBS and TikTok LIVE Studio.

- **Stack**: TypeScript frontend (compiled by the **Rust-based SWC**) in a
  **Tauri 2** shell; the backend is Rust.
- **Dashboard**: stack status (Command Center / overlay server / shim / relay /
  tunnel / OBS / TL), OBS scene & stream & virtual-cam & replay control,
  TikTok LIVE Studio control (launch, scene, pre-live panel, GO LIVE), and the
  unified GO LIVE flow (Twitch + TikTok checkboxes) - all backed by the proven
  Python services the app starts and supervises itself.
- **Video editing / autoclipping**: the landscape→portrait clip pipeline is now
  native Rust (ffmpeg): crop 420px per side → 1080×1300 game band, facecam
  lifted to 1080×623 at the bottom, `h264_nvenc` with `libx264` fallback.
  A folder watcher auto-converts new replay clips the moment they land in
  `Q:\Game Clips`.
- **Backend hooks**: `obs.rs` speaks **obs-websocket 5.x** directly
  (SHA256 challenge auth over a minimal RFC 6455 client); `tl.rs` drives
  **LIVE Studio's CDP debug port** (Runtime.evaluate on the studio page);
  `cc.rs` reuses the Command Center API for the heavy orchestration.

## Layout

```
dikgun-studio/
  src/                TypeScript frontend (React, Vite + @vitejs/plugin-react-swc)
  src-tauri/
    src/
      main.rs         entry point
      lib.rs          commands exposed to the frontend
      stack.rs        start/status of the Python service stack
      cc.rs           Command Center HTTP client
      obs.rs          native obs-websocket client
      tl.rs           native CDP client for LIVE Studio
      ws.rs           minimal RFC 6455 WebSocket (no TLS deps - localhost only)
      clips.rs        ffmpeg vertical pipeline + autoclip folder watcher
```

## Build & run

```powershell
cd dikgun-studio
pnpm install
pnpm tauri dev          # dev window (vite dev server + cargo run)
pnpm tauri build        # release bundle (NSIS/MSI on Windows)
pnpm tauri build --no-bundle   # plain release exe in src-tauri/target/release
```

The app finds the `dikgun-stream` repo by walking up from its own exe, so it
works from the dev checkout and from an installed copy that lives beside the
repo.

## Notes

- The desktop app does **not** reimplement the overlay server, relay, tunnel or
  the TL scene tooling: those stay as the proven Python services; the app owns
  starting the Command Center, whose supervisor keeps the rest alive.
- All local endpoints are plain HTTP/WS on 127.0.0.1, so the Rust side needs no
  TLS stack (this also avoids the `ring` C-compiler dependency).
