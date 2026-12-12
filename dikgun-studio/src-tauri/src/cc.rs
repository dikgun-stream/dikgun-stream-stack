//! HTTP client for the Command Center (:7477), which is the brain of the
//! stack: it owns OBS/TL orchestration, the overlay server, relay and tunnel.

use serde_json::Value;
use std::time::Duration;

const CC: &str = "http://127.0.0.1:7477";

pub fn cc_get(path: &str) -> Result<Value, Box<dyn std::error::Error>> {
    let url = if path.starts_with("http") {
        path.to_string()
    } else if path.starts_with('/') {
        format!("{CC}{path}")
    } else {
        format!("{CC}/{path}")
    };
    let resp = ureq::get(&url).timeout(Duration::from_secs(8)).call()?;
    Ok(resp.into_json::<Value>()?)
}

pub fn cc_post(path: &str, body: Value) -> Result<Value, Box<dyn std::error::Error>> {
    let url = if path.starts_with("http") {
        path.to_string()
    } else if path.starts_with('/') {
        format!("{CC}{path}")
    } else {
        format!("{CC}/{path}")
    };
    let resp = ureq::post(&url)
        .timeout(Duration::from_secs(600))
        .send_json(body)?;
    Ok(resp.into_json::<Value>()?)
}
