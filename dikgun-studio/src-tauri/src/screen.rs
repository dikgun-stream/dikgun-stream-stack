//! "Display" panel: monitor colour presets (via the dikgun-display crate) and
//! the stream-side screen match.
//!
//! The monitor gamma ramp is applied by the display driver and never reaches a
//! capture - so when the screen preset changes, the stream has to be lifted to
//! match. That is the same idea as obs-build/tarkov_brightness.py's "RT Gamma"
//! filter: Gamma 1's known-good values are the anchor, the others are scaled
//! in spirit from the measured monitor ramps (Night is the strongest lift).
//!
//! The filter is applied to the OBS game capture sources (color_filter_v2,
//! filter name "RT Gamma") and optionally to TikTok LIVE Studio through the
//! Command Center's existing /api/tl/gamma route.

use dikgun_display::{catalog, display};
use serde_json::{json, Value};

/// (gamma, brightness, contrast, saturation) - OBS color_filter_v2 scale.
fn obs_filter(preset: &str) -> (f64, f64, f64, f64) {
    match preset {
        "night" => (0.55, 0.0, 0.04, 0.08),
        "gamma1" => (0.35, 0.0, 0.06, 0.10),
        "gamma2" => (0.42, 0.0, 0.05, 0.09),
        _ => (0.0, 0.0, 0.0, 0.0),
    }
}

/// (gamma, brightness, contrast, saturation) in TikTok LIVE Studio's scale
/// (gamma -100..100, saturation multiplier-style value).
fn tl_filter(preset: &str) -> (f64, f64, f64, f64) {
    match preset {
        "night" => (63.0, 0.0, 0.0, 10.0),
        "gamma1" => (40.0, 0.0, 0.0, 10.0),
        "gamma2" => (48.0, 0.0, 0.0, 10.0),
        _ => (0.0, 0.0, 0.0, 0.0),
    }
}

pub fn list() -> Value {
    let monitors = display::enumerate();
    let ps = catalog::presets();
    let rows: Vec<Value> = monitors
        .iter()
        .map(|m| {
            let active = display::get_ramp(&m.device)
                .and_then(|r| catalog::detect(&r))
                .map(|i| ps[i].id.to_string());
            json!({
                "index": m.index,
                "name": m.display_name(),
                "vendor": m.vendor,
                "code": m.code,
                "device": m.device,
                "width": m.width,
                "height": m.height,
                "hz": m.hz,
                "primary": m.primary,
                "active": active,
            })
        })
        .collect();
    let presets: Vec<Value> = ps
        .iter()
        .map(|p| json!({ "id": p.id, "name": p.name, "hint": p.hint }))
        .collect();
    json!({ "monitors": rows, "presets": presets })
}

pub fn apply(preset: &str, monitor: Option<usize>) -> Result<Value, String> {
    let ps = catalog::presets();
    let pi = catalog::find(preset).ok_or_else(|| format!("unknown preset '{preset}'"))?;
    let monitors = display::enumerate();
    if monitors.is_empty() {
        return Err("no displays found".into());
    }
    let mon = match monitor {
        Some(i) => monitors
            .get(i)
            .cloned()
            .ok_or_else(|| format!("no monitor index {i}"))?,
        None => monitors[0].clone(),
    };
    display::set_ramp(&mon.device, &ps[pi].ramp)?;
    Ok(json!({
        "ok": true,
        "preset": ps[pi].id,
        "name": ps[pi].name,
        "monitor": mon.display_name(),
        "device": mon.device,
    }))
}

/// Replicate the screen preset on the stream: OBS RT Gamma on every game
/// capture source, optionally TikTok LIVE Studio's colour adjust too.
pub fn stream_match(preset: &str, tiktok: bool) -> Result<Value, String> {
    if catalog::find(preset).is_none() {
        return Err(format!("unknown preset '{preset}'"));
    }
    let mut steps: Vec<Value> = Vec::new();
    let (g, b, c, s) = obs_filter(preset);

    // OBS: every game capture input
    match crate::cc::cc_get("/api/obs/game-sources") {
        Ok(v) => {
            let sources: Vec<String> = v
                .get("sources")
                .and_then(|x| x.as_array())
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            if sources.is_empty() {
                steps.push(json!({"target": "obs", "ok": false, "error": "no game capture sources reported"}));
            }
            for src in sources {
                let r = crate::cc::cc_post(
                    "/api/obs/filters/set",
                    json!({ "source": src, "gamma": g, "brightness": b, "contrast": c, "saturation": s }),
                );
                match r {
                    Ok(_) => steps.push(json!({"target": "obs", "source": src, "ok": true})),
                    Err(e) => steps.push(json!({"target": "obs", "source": src, "ok": false, "error": e.to_string()})),
                }
            }
        }
        Err(e) => steps.push(json!({"target": "obs", "ok": false, "error": e.to_string()})),
    }

    // TikTok LIVE Studio: existing CC route (it walks the cloned scenes)
    if tiktok {
        let (tg, tb, tc, ts) = tl_filter(preset);
        let r = crate::cc::cc_post(
            "/api/tl/gamma",
            json!({ "gamma": tg, "brightness": tb, "contrast": tc, "saturation": ts }),
        );
        match r {
            Ok(v) => steps.push(json!({"target": "tiktok", "ok": v.get("ok").and_then(|x| x.as_bool()).unwrap_or(false), "result": v})),
            Err(e) => steps.push(json!({"target": "tiktok", "ok": false, "error": e.to_string()})),
        }
    }

    Ok(json!({
        "ok": true,
        "preset": preset,
        "obs": { "gamma": g, "brightness": b, "contrast": c, "saturation": s },
        "steps": steps,
    }))
}
