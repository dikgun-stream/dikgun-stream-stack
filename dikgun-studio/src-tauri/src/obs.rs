//! Native obs-websocket 5.x client (SHA256 challenge authentication).
//!
//! The desktop app speaks OBS's protocol directly - no Python in the loop for
//! scene switches, stream control, replay-buffer saves or virtual camera.

use crate::ws::Ws;
use base64::Engine;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

/// The obs-websocket password stored by OBS's plugin config (same source the
/// overlay server uses).
fn obs_password() -> Option<String> {
    let mut conf = std::env::var_os("APPDATA")?;
    conf.push(r"\obs-studio\plugin_config\obs-websocket\config.json");
    let raw = std::fs::read_to_string(conf).ok()?;
    let v: Value = serde_json::from_str(&raw).ok()?;
    v.get("server_password")
        .and_then(|x| x.as_str())
        .map(|s| s.to_string())
}

pub fn obs_request(request_type: &str, data: Value) -> Result<Value, Box<dyn std::error::Error>> {
    let mut ws = Ws::connect("127.0.0.1", 4455, "/")?;

    // 1. hello (op 0)
    let hello: Value = serde_json::from_str(&ws.recv_text()?)?;

    // 2. identify (op 1) - auth when the server asks for it
    let auth = hello.pointer("/d/authentication").and_then(|a| a.as_object());
    let identify = if let Some(auth) = auth {
        let challenge = auth.get("challenge").and_then(|x| x.as_str()).unwrap_or("");
        let salt = auth.get("salt").and_then(|x| x.as_str()).unwrap_or("");
        let password = obs_password().ok_or("obs-websocket password not found")?;
        let secret = format!("{password}{salt}");
        let mut hasher = Sha256::new();
        hasher.update(secret.as_bytes());
        let hash = base64::engine::general_purpose::STANDARD.encode(hasher.finalize());
        json!({
            "op": 1,
            "d": { "rpcVersion": 1, "authentication": format!("{hash}{challenge}") }
        })
    } else {
        json!({ "op": 1, "d": { "rpcVersion": 1 } })
    };
    ws.send_text(&identify.to_string())?;

    // 3. identified (op 2)
    let mut identified = false;
    for _ in 0..5 {
        let v: Value = serde_json::from_str(&ws.recv_text()?)?;
        if v.get("op").and_then(|x| x.as_i64()) == Some(2) {
            identified = true;
            break;
        }
    }
    if !identified {
        return Err("identify did not complete".into());
    }

    // 4. request (op 6)
    let request = json!({
        "op": 6,
        "d": { "requestType": request_type, "requestId": "dikgun-1", "requestData": data }
    });
    ws.send_text(&request.to_string())?;

    // 5. response (op 7)
    for _ in 0..10 {
        let v: Value = serde_json::from_str(&ws.recv_text()?)?;
        if v.get("op").and_then(|x| x.as_i64()) == Some(7) {
            let status = v.pointer("/d/requestStatus").cloned().unwrap_or(json!({}));
            if status.get("result").and_then(|x| x.as_bool()) != Some(true) {
                return Err(format!(
                    "{request_type} failed: {}",
                    status.get("comment").and_then(|x| x.as_str()).unwrap_or("unknown")
                )
                .into());
            }
            return Ok(v.pointer("/d/responseData").cloned().unwrap_or(json!({})));
        }
    }
    Err(format!("no response to {request_type}").into())
}
