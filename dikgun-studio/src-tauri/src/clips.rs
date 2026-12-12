//! Video editing + autoclipping: the landscape->portrait clip pipeline.
//!
//! Same pipeline proven in tools/clip_vertical.py, now native:
//!   * crop 420px per side -> 1080x1300 band at the top
//!   * facecam (1416,24) 480x270 lifted and scaled to 1080x623 at y=1297
//!   * h264_nvenc with libx264 fallback
//! A folder watcher auto-converts new replay clips the moment they land.

use notify::{RecommendedWatcher, RecursiveMode, Watcher};
use serde_json::{json, Value};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter, State};

use crate::ClipWatch;

fn ffmpeg() -> PathBuf {
    let cand = r"C:\ffmpeg\ffmpeg.exe";
    if Path::new(cand).is_file() {
        return PathBuf::from(cand);
    }
    PathBuf::from("ffmpeg")
}

pub fn vertical_name(input: &Path) -> PathBuf {
    let stem = input
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("clip");
    input
        .with_file_name(format!("{stem} [vertical].mp4"))
        .to_path_buf()
}

/// Run the ffmpeg conversion. Returns the output path on success.
pub fn convert(input: &Path, out_dir: &Path, camera: bool, bitrate: &str, preset: &str) -> Result<PathBuf, Box<dyn std::error::Error>> {
    if !input.is_file() {
        return Err(format!("input missing: {}", input.display()).into());
    }
    let out = out_dir.join(vertical_name(input));
    if out.is_file() {
        // already converted - replace on explicit requests is fine, the caller
        // decides; here we report it as done
        return Ok(out);
    }

    let mut filter = String::from(
        "color=c=black:s=1080x1920:r=60[bg];\
         [0:v]crop=1080:1300:420:0[game];\
         [bg][game]overlay=0:0[base]",
    );
    if camera {
        filter.push_str(
            ";[0:v]crop=480:270:1416:24,scale=1080:623[cam];\
             [base][cam]overlay=0:1297",
        );
    }
    filter.push_str(",[base]format=nv12[v]");

    let mut args: Vec<String> = vec![
        "-y".into(),
        "-hide_banner".into(),
        "-i".into(),
        input.display().to_string(),
        "-filter_complex".into(),
        filter,
        "-map".into(),
        "[v]".into(),
        "-map".into(),
        "0:a?".into(),
        "-c:v".into(),
        "h264_nvenc".into(),
        "-preset".into(),
        preset.to_string(),
        "-b:v".into(),
        bitrate.to_string(),
        "-r".into(),
        "60".into(),
        "-c:a".into(),
        "copy".into(),
        out.display().to_string(),
    ];

    let started = Instant::now();
    fn run(args: &[String]) -> Result<(), String> {
        let status = Command::new(ffmpeg())
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(0x0800_0000)
            .status()
            .map_err(|e| e.to_string())?;
        if status.success() {
            Ok(())
        } else {
            Err(format!("ffmpeg exit {}", status.code().unwrap_or(-1)))
        }
    }

    if run(&args).is_err() {
        // NVENC unavailable: fall back to software x264
        let nvenc = args.iter().position(|a| a == "h264_nvenc").unwrap();
        args[nvenc] = "libx264".into();
        run(&args).map_err(|e| Box::<dyn std::error::Error>::from(e))?;
    }
    if !out.is_file() {
        return Err("conversion produced no file".into());
    }
    let _ = started;
    Ok(out)
}

pub fn scan_clips(dir: &str) -> Result<Value, Box<dyn std::error::Error>> {
    let dir = PathBuf::from(dir);
    let mut rows = Vec::new();
    if dir.is_dir() {
        let mut entries: Vec<_> = std::fs::read_dir(&dir)?
            .filter_map(|e| e.ok())
            .filter(|e| {
                e.path().extension().and_then(|x| x.to_str()) == Some("mp4")
            })
            .collect();
        entries.sort_by_key(|e| {
            std::cmp::Reverse(
                e.metadata()
                    .and_then(|m| m.modified())
                    .unwrap_or(std::time::SystemTime::UNIX_EPOCH),
            )
        });
        for e in entries {
            let p = e.path();
            let name = p.file_name().and_then(|s| s.to_str()).unwrap_or("").to_string();
            let vertical = vertical_name(&p).is_file();
            let meta = e.metadata().ok();
            rows.push(json!({
                "name": name,
                "path": p.display().to_string(),
                "size_mb": meta.as_ref().map(|m| (m.len() as f64) / 1_048_576.0).unwrap_or(0.0),
                "vertical": vertical,
                "modified": meta.and_then(|m| m.modified().ok())
                    .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                    .map(|d| d.as_secs()).unwrap_or(0),
            }));
        }
    }
    Ok(json!({ "clips": rows }))
}

pub fn convert_all(dir: &str, camera: bool) -> Result<Value, Box<dyn std::error::Error>> {
    let dir = PathBuf::from(dir);
    let mut converted = Vec::new();
    let mut failed = Vec::new();
    if dir.is_dir() {
        for e in std::fs::read_dir(&dir)?.filter_map(|e| e.ok()) {
            let p = e.path();
            if p.extension().and_then(|x| x.to_str()) != Some("mp4") {
                continue;
            }
            if p.file_name().and_then(|s| s.to_str()).map(|n| n.contains("[vertical]")).unwrap_or(false) {
                continue;
            }
            if vertical_name(&p).is_file() {
                continue;
            }
            match convert(&p, &dir, camera, "12M", "p4") {
                Ok(o) => converted.push(o.display().to_string()),
                Err(err) => failed.push(json!({ "file": p.display().to_string(), "error": err.to_string() })),
            }
        }
    }
    Ok(json!({ "converted": converted, "failed": failed }))
}

pub fn clip_to_vertical(input: &str, out_dir: &str, camera: bool, bitrate: &str, preset: &str) -> Result<Value, Box<dyn std::error::Error>> {
    let started = Instant::now();
    let input = PathBuf::from(input);
    let out_dir = PathBuf::from(out_dir);
    let b = if bitrate.trim().is_empty() { "12M" } else { bitrate };
    let p = if preset.trim().is_empty() { "p4" } else { preset };
    let out = convert(&input, &out_dir, camera, b, p)?;
    Ok(json!({
        "ok": true,
        "output": out.display().to_string(),
        "elapsed_s": started.elapsed().as_secs_f32(),
    }))
}

pub fn set_clip_watch(
    app: &AppHandle,
    state: &State<'_, ClipWatch>,
    dir: &str,
    on: bool,
) -> Result<Value, Box<dyn std::error::Error>> {
    if on {
        if state.running.load(Ordering::SeqCst) {
            return Ok(json!({ "ok": true, "already": true }));
        }
        let dir = PathBuf::from(dir);
        if !dir.is_dir() {
            return Err(format!("watch dir missing: {}", dir.display()).into());
        }
        let app = app.clone();
        let handle = std::thread::spawn(move || {
            let (tx, rx) = mpsc::channel::<notify::Result<notify::Event>>();
            let mut watcher = match RecommendedWatcher::new(tx, notify::Config::default()) {
                Ok(w) => w,
                Err(e) => {
                    let _ = app.emit("clip-watch-error", json!({ "error": e.to_string() }));
                    return;
                }
            };
            if watcher.watch(&dir, RecursiveMode::NonRecursive).is_err() {
                let _ = app.emit("clip-watch-error", json!({ "error": "watch failed" }));
                return;
            }
            let _ = app.emit("clip-watch-state", json!({ "running": true }));
            loop {
                let Ok(ev) = rx.recv() else { break };
                let Ok(ev) = ev else { continue };
                let Some(path) = ev.paths.first() else { continue };
                if path.extension().and_then(|x| x.to_str()) != Some("mp4") {
                    continue;
                }
                if path.file_name().and_then(|s| s.to_str()).map(|n| n.contains("[vertical]")).unwrap_or(false) {
                    continue;
                }
                let is_new = matches!(
                    ev.kind,
                    notify::EventKind::Create(_) | notify::EventKind::Modify(notify::event::ModifyKind::Name(_))
                );
                if !is_new {
                    continue;
                }
                // let the recorder finish writing, then convert (retry once)
                std::thread::sleep(Duration::from_secs(3));
                let mut result = convert(&path, &dir, true, "12M", "p4");
                if result.is_err() {
                    std::thread::sleep(Duration::from_secs(5));
                    result = convert(&path, &dir, true, "12M", "p4");
                }
                match result {
                    Ok(out) => {
                        let _ = app.emit("clip-converted", json!({
                            "input": path.display().to_string(),
                            "output": out.display().to_string(),
                        }));
                    }
                    Err(err) => {
                        let _ = app.emit("clip-converted", json!({
                            "input": path.display().to_string(),
                            "error": err.to_string(),
                        }));
                    }
                }
            }
        });
        state.running.store(true, Ordering::SeqCst);
        *state.thread.lock().unwrap() = Some(handle);
        Ok(json!({ "ok": true, "running": true }))
    } else {
        state.running.store(false, Ordering::SeqCst);
        if let Some(h) = state.thread.lock().unwrap().take() {
            // the watcher thread ends when its channel closes - drop via join timeout
            let _ = h;
        }
        Ok(json!({ "ok": true, "running": false }))
    }
}
