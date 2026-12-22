//! The preset catalogue: the ramps captured from RivaTuner's own
//! Night / Gamma 1 / Gamma 2 schemes plus a neutral reset.

use crate::presets::{GAMMA1, GAMMA2, NIGHT};

pub struct PresetDef {
    pub id: &'static str,
    pub name: &'static str,
    pub hint: &'static str,
    pub ramp: [u16; 768],
}

pub fn presets() -> Vec<PresetDef> {
    vec![
        PresetDef { id: "night", name: "Night", hint: "Ctrl + PageUp", ramp: NIGHT },
        PresetDef { id: "gamma1", name: "Gamma 1", hint: "Ctrl + End", ramp: GAMMA1 },
        PresetDef { id: "gamma2", name: "Gamma 2", hint: "Ctrl + PageDown", ramp: GAMMA2 },
        PresetDef { id: "reset", name: "Reset", hint: "default ramp", ramp: crate::display::identity_ramp() },
    ]
}

pub fn find(id: &str) -> Option<usize> {
    let id = id.to_ascii_lowercase();
    presets().iter().position(|p| {
        p.id == id || p.name.to_ascii_lowercase() == id || p.name.to_ascii_lowercase().replace(' ', "") == id
    })
}

/// Which preset (if any) is currently active on this ramp?
pub fn detect(ramp: &[u16; 768]) -> Option<usize> {
    presets().iter().position(|p| &p.ramp == ramp)
}
