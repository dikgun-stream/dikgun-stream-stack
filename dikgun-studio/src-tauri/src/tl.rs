//! Native CDP client for TikTok LIVE Studio's debug port (:9222).
//!
//! LIVE Studio's own service layer is only reachable from inside its page, so
//! the app evaluates JavaScript on the studio page via Runtime.evaluate - the
//! same channel the Python lsclient uses, but now first-class in Rust.

use crate::ws::Ws;
use serde_json::{json, Value};
use std::time::Duration;

const CDP: &str = "http://127.0.0.1:9222";

pub fn tl_targets() -> Result<Value, Box<dyn std::error::Error>> {
    let resp = ureq::get(&format!("{CDP}/json/list"))
        .timeout(Duration::from_secs(5))
        .call()?;
    let list: Value = resp.into_json()?;
    let pages: Vec<Value> = list
        .as_array()
        .map(|a| {
            a.iter()
                .filter(|t| t.get("type").and_then(|x| x.as_str()) == Some("page"))
                .cloned()
                .collect()
        })
        .unwrap_or_default();
    Ok(json!({ "pages": pages }))
}

fn main_page() -> Result<Value, Box<dyn std::error::Error>> {
    let list: Value = ureq::get(&format!("{CDP}/json/list"))
        .timeout(Duration::from_secs(5))
        .call()?
        .into_json()?;
    list.as_array()
        .and_then(|a| {
            a.iter().find(|t| {
                t.get("type").and_then(|x| x.as_str()) == Some("page")
                    && t.get("url")
                        .and_then(|x| x.as_str())
                        .map(|u| u.contains("/html/main/index.html"))
                        .unwrap_or(false)
            })
        })
        .cloned()
        .ok_or_else(|| "TikTok LIVE Studio page not found - is it running with the debug port?".into())
}

/// Evaluate an expression on the studio page and return the JSON value.
/// Expressions that return a Promise are awaited (awaitPromise).
pub fn tl_eval(expression: &str) -> Result<Value, Box<dyn std::error::Error>> {
    let page = main_page()?;
    let ws_url = page
        .get("webSocketDebuggerUrl")
        .and_then(|x| x.as_str())
        .ok_or("no webSocketDebuggerUrl")?;
    // ws://127.0.0.1:9222/devtools/page/<id>
    let after = ws_url
        .split("://")
        .nth(1)
        .ok_or("bad ws url")?;
    let (hostport, path) = after.split_once('/').unwrap_or((after, ""));
    let (host, port) = hostport.split_once(':').unwrap_or((hostport, "9222"));

    let mut ws = Ws::connect(host, port.parse().unwrap_or(9222), &format!("/{path}"))?;

    let cmd = json!({
        "id": 1,
        "method": "Runtime.evaluate",
        "params": {
            "expression": expression,
            "awaitPromise": true,
            "returnByValue": true
        }
    });
    ws.send_text(&cmd.to_string())?;
    for _ in 0..20 {
        let v: Value = serde_json::from_str(&ws.recv_text()?)?;
        if v.get("id").and_then(|x| x.as_i64()) == Some(1) {
            if let Some(err) = v.pointer("/error/message").and_then(|x| x.as_str()) {
                return Err(format!("CDP: {err}").into());
            }
            let value = v.pointer("/result/result").cloned().unwrap_or(json!(null));
            // CDP wraps JS objects in {"type":...,"value":...}; strings we unwrap
            if value.get("type").and_then(|x| x.as_str()) == Some("string") {
                if let Some(s) = value.get("value").and_then(|x| x.as_str()) {
                    return Ok(Value::String(s.to_string()));
                }
            }
            return Ok(value);
        }
    }
    Err("no CDP response".into())
}
