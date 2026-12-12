//! The Python service stack (Command Center, overlay server, shim, relay,
//! tunnel). The desktop app owns starting the Command Center; the CC's own
//! supervisor keeps the other services alive, so this module stays small.

use serde_json::{json, Value};
use std::net::TcpStream;
use std::os::windows::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;

const CC: &str = "http://127.0.0.1:7477";

fn port_open(port: u16) -> bool {
    TcpStream::connect_timeout(
        &format!("127.0.0.1:{port}").parse().expect("static addr"),
        Duration::from_millis(350),
    )
    .is_ok()
}

/// The dikgun-stream repo root (this app lives in dikgun-stream/dikgun-studio).
fn repo_root() -> Option<&'static Path> {
    let exe = std::env::current_exe().ok()?;
    // dev: target/debug/dikgun-studio.exe -> src-tauri/../../..; release: install dir.
    let mut p = exe.as_path();
    for _ in 0..6 {
        p = p.parent()?;
        if p.join("command-center").join("cc.py").is_file() {
            return Some(Box::leak(Box::new(p.to_path_buf())));
        }
    }
    // fallback: the known development checkout
    let known = Path::new(r"C:\Users\JR\Documents\deepseek-harness\default-workspace\dikgun-stream");
    if known.join("command-center").join("cc.py").is_file() {
        return Some(known);
    }
    None
}

pub fn start_stack() -> Result<Value, Box<dyn std::error::Error>> {
    if port_open(7477) {
        return Ok(json!({ "ok": true, "already": true }));
    }
    let root = repo_root().ok_or("dikgun-stream repo not found")?;
    let cc_py = root.join("command-center").join("cc.py");
    let python = [
        r"C:\Users\JR\AppData\Local\Programs\Python\Python312\python.exe",
        "python",
    ]
    .iter()
    .find(|p| Path::new(p).exists() || which(p))
    .ok_or("python not found")?
    .to_string();

    let child = Command::new(&python)
        .arg(&cc_py)
        .current_dir(cc_py.parent().unwrap())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
        .spawn()?;
    // let it live on its own
    let _ = child;

    // wait for the CC to answer
    let mut up = false;
    for _ in 0..20 {
        std::thread::sleep(Duration::from_millis(500));
        if port_open(7477) {
            up = true;
            break;
        }
    }
    Ok(json!({ "ok": up, "started": true, "url": CC }))
}

pub fn stack_status() -> Result<Value, Box<dyn std::error::Error>> {
    let ports = json!({
        "command_center": port_open(7477),
        "overlay_server": port_open(7475),
        "shim": port_open(7480),
        "relay_rtmp": port_open(1935),
        "relay_api": port_open(9997),
        "obs_websocket": port_open(4455),
        "tl_debug": port_open(9222),
    });
    let mut out = json!({ "ports": ports });
    if let Ok(resp) = ureq::get(&format!("{CC}/api/status")).timeout(Duration::from_secs(4)).call() {
        if let Ok(v) = resp.into_json::<Value>() {
            out["cc"] = v;
        }
    }
    Ok(out)
}

fn which(cmd: &str) -> bool {
    if let Some(paths) = std::env::var_os("PATH") {
        for dir in std::env::split_paths(&paths) {
            if dir.join(cmd).is_file() {
                return true;
            }
        }
    }
    false
}
