//! DikGun Studio - backend hooks + orchestration for the single desktop app.
//!
//! Responsibilities:
//!   * stack.rs - start/supervise the proven Python services (Command Center
//!     owns the overlay server, shim, relay and tunnel) and report port status.
//!   * cc.rs     - HTTP client for the Command Center API (the dashboard logic
//!     of OBS scenes, streams, filters, replay, TikTok control and GO LIVE).
//!   * obs.rs    - native obs-websocket 5.x client (SHA256 challenge auth),
//!     used for direct OBS calls the app makes itself.
//!   * tl.rs     - native CDP client for TikTok LIVE Studio's debug port
//!     (Runtime.evaluate against the studio page).
//!   * clips.rs  - the clip-to-vertical ffmpeg pipeline and the folder watcher
//!     that auto-converts new replay clips.

mod cc;
mod clips;
mod obs;
mod screen;
mod stack;
mod tl;
mod ws;

use serde_json::Value;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use tauri::{AppHandle, State};

pub struct ClipWatch {
    pub running: AtomicBool,
    pub thread: Mutex<Option<std::thread::JoinHandle<()>>>,
}

#[tauri::command]
fn stack_status() -> Result<Value, String> {
    stack::stack_status().map_err(|e| e.to_string())
}

#[tauri::command]
fn start_stack() -> Result<Value, String> {
    stack::start_stack().map_err(|e| e.to_string())
}

#[tauri::command]
fn cc_get(path: String) -> Result<Value, String> {
    cc::cc_get(&path).map_err(|e| e.to_string())
}

#[tauri::command]
fn cc_post(path: String, body: Value) -> Result<Value, String> {
    cc::cc_post(&path, body).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------- OBS native

#[tauri::command]
fn obs_request(request_type: String, data: Value) -> Result<Value, String> {
    obs::obs_request(&request_type, data).map_err(|e| e.to_string())
}

#[tauri::command]
fn obs_scenes() -> Result<Value, String> {
    obs::obs_request("GetSceneList", serde_json::json!({})).map_err(|e| e.to_string())
}

#[tauri::command]
fn obs_set_scene(name: String) -> Result<Value, String> {
    obs::obs_request(
        "SetCurrentProgramScene",
        serde_json::json!({ "sceneName": name }),
    )
    .map_err(|e| e.to_string())
}

#[tauri::command]
fn obs_save_clip() -> Result<Value, String> {
    obs::obs_request("SaveReplayBuffer", serde_json::json!({})).map_err(|e| e.to_string())
}

// -------------------------------------------------------------- TL (CDP) hook

#[tauri::command]
fn tl_eval(expression: String) -> Result<Value, String> {
    tl::tl_eval(&expression).map_err(|e| e.to_string())
}

#[tauri::command]
fn tl_targets() -> Result<Value, String> {
    tl::tl_targets().map_err(|e| e.to_string())
}

// -------------------------------------------------------------------- Clips

#[tauri::command]
fn scan_clips(dir: String) -> Result<Value, String> {
    clips::scan_clips(&dir).map_err(|e| e.to_string())
}

#[tauri::command]
fn clip_to_vertical(
    input: String,
    out_dir: String,
    camera: bool,
    bitrate: String,
    preset: String,
) -> Result<Value, String> {
    clips::clip_to_vertical(&input, &out_dir, camera, &bitrate, &preset).map_err(|e| e.to_string())
}

#[tauri::command]
fn convert_all_clips(dir: String, camera: bool) -> Result<Value, String> {
    clips::convert_all(&dir, camera).map_err(|e| e.to_string())
}

#[tauri::command]
fn set_clip_watch(app: AppHandle, state: State<'_, ClipWatch>, dir: String, on: bool) -> Result<Value, String> {
    clips::set_clip_watch(&app, &state, &dir, on).map_err(|e| e.to_string())
}

#[tauri::command]
fn clip_watch_state(state: State<'_, ClipWatch>) -> Result<Value, String> {
    Ok(serde_json::json!({
        "running": state.running.load(Ordering::SeqCst),
    }))
}

// ------------------------------------------------------- Display (screen) hook

#[tauri::command]
fn screen_list() -> Result<Value, String> {
    Ok(screen::list())
}

#[tauri::command]
fn screen_apply(preset: String, monitor: Option<usize>) -> Result<Value, String> {
    screen::apply(&preset, monitor)
}

#[tauri::command]
fn screen_match(preset: String, tiktok: Option<bool>) -> Result<Value, String> {
    screen::stream_match(&preset, tiktok.unwrap_or(false))
}

pub fn run() {
    tauri::Builder::default()
        .manage(ClipWatch {
            running: AtomicBool::new(false),
            thread: Mutex::new(None),
        })
        .invoke_handler(tauri::generate_handler![
            stack_status,
            start_stack,
            cc_get,
            cc_post,
            obs_request,
            obs_scenes,
            obs_set_scene,
            obs_save_clip,
            tl_eval,
            tl_targets,
            scan_clips,
            clip_to_vertical,
            convert_all_clips,
            set_clip_watch,
            clip_watch_state,
            screen_list,
            screen_apply,
            screen_match,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
