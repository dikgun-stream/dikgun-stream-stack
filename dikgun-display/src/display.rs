//! Monitors, EDID names and gamma-ramp access.
//!
//! Windows calls every monitor "Generic PnP Monitor" in the display list, so we
//! read the EDID block that the monitor itself reports (stored by Windows under
//! Enum\DISPLAY\<id>\<instance>\Device Parameters\EDID) and pull out the real
//! model name ("ZOWIE XL LCD", "Hisense", "HP P204") and vendor ("BNQ" -> BenQ).

use std::mem::zeroed;
use windows_sys::Win32::Graphics::Gdi::{
    CreateDCW, DeleteDC, EnumDisplayDevicesW, DISPLAY_DEVICEW,
};
use windows_sys::Win32::UI::ColorSystem::{GetDeviceGammaRamp, SetDeviceGammaRamp};

#[repr(C)]
#[derive(Clone, Copy)]
struct DevMode {
    dm_device_name: [u16; 32],
    dm_spec_version: u16,
    dm_driver_version: u16,
    dm_size: u16,
    dm_driver_extra: u16,
    dm_fields: u32,
    dm_position_x: i32,
    dm_position_y: i32,
    dm_display_orientation: u32,
    dm_display_fixed_output: u32,
    dm_color: i16,
    dm_duplex: i16,
    dm_y_resolution: i16,
    dm_tto_option: i16,
    dm_collate: i16,
    dm_form_name: [u16; 32],
    dm_log_pixels: u16,
    dm_bits_per_pel: u32,
    dm_pels_width: u32,
    dm_pels_height: u32,
    dm_display_flags: u32,
    dm_display_frequency: u32,
    dm_icm_method: u32,
    dm_icm_intent: u32,
    dm_media_type: u32,
    dm_dither_type: u32,
    dm_reserved1: u32,
    dm_reserved2: u32,
    dm_panning_width: u32,
    dm_panning_height: u32,
}

extern "system" {
    fn EnumDisplaySettingsW(device_name: *const u16, mode_num: u32, dev_mode: *mut DevMode) -> i32;
}
const ENUM_CURRENT_SETTINGS: u32 = u32::MAX;

#[derive(Clone)]
pub struct Monitor {
    pub index: usize,
    pub device: String,      // \\.\DISPLAY7
    pub adapter: String,     // NVIDIA GeForce RTX 3080
    pub code: String,        // BNQ7F52
    pub vendor_code: String, // BNQ
    pub vendor: String,      // BenQ
    pub name: String,        // ZOWIE XL LCD
    pub width: u32,
    pub height: u32,
    pub hz: u32,
    pub x: i32,
    pub y: i32,
    pub primary: bool,
}

impl Monitor {
    pub fn display_name(&self) -> String {
        if self.name.is_empty() {
            "Generic PnP Monitor".to_string()
        } else {
            self.name.clone()
        }
    }
    pub fn spec(&self) -> String {
        format!(
            "{} · {} · {}×{} @ {} Hz",
            self.vendor, self.code, self.width, self.height, self.hz
        )
    }
}

fn wstr(buf: &[u16]) -> String {
    let end = buf.iter().position(|c| *c == 0).unwrap_or(buf.len());
    String::from_utf16_lossy(&buf[..end])
}

pub fn enumerate() -> Vec<Monitor> {
    let mut monitors = Vec::new();
    let mut i: u32 = 0;
    unsafe {
        loop {
            let mut dd: DISPLAY_DEVICEW = zeroed();
            dd.cb = std::mem::size_of::<DISPLAY_DEVICEW>() as u32;
            if EnumDisplayDevicesW(std::ptr::null(), i, &mut dd, 0) == 0 {
                break;
            }
            i += 1;
            if dd.StateFlags & 1 == 0 {
                continue; // not attached to the desktop
            }
            let device = wstr(&dd.DeviceName);
            let adapter = wstr(&dd.DeviceString);
            let primary = dd.StateFlags & 4 != 0;

            // second level: the monitor attached to this adapter output
            let mut md: DISPLAY_DEVICEW = zeroed();
            md.cb = std::mem::size_of::<DISPLAY_DEVICEW>() as u32;
            let mut monitor_id = String::new();
            if EnumDisplayDevicesW(dd.DeviceName.as_ptr(), 0, &mut md, 0) != 0 {
                monitor_id = wstr(&md.DeviceID);
            }
            let code = monitor_id
                .split('\\')
                .nth(1)
                .unwrap_or("")
                .to_string();
            let (vendor_code, e_name, e_vendor) = edid_info(&code);

            // current display mode
            let mut dm: DevMode = zeroed();
            dm.dm_size = std::mem::size_of::<DevMode>() as u16;
            let mut width = 0;
            let mut height = 0;
            let mut hz = 0;
            let mut x = 0;
            let mut y = 0;
            if EnumDisplaySettingsW(dd.DeviceName.as_ptr(), ENUM_CURRENT_SETTINGS, &mut dm) != 0 {
                width = dm.dm_pels_width;
                height = dm.dm_pels_height;
                hz = dm.dm_display_frequency;
                x = dm.dm_position_x;
                y = dm.dm_position_y;
            }
            monitors.push(Monitor {
                index: monitors.len(),
                device,
                adapter,
                code,
                vendor_code,
                vendor: e_vendor,
                name: e_name,
                width,
                height,
                hz,
                x,
                y,
                primary,
            });
        }
    }
    // primary first, then by position
    monitors.sort_by_key(|m| (!m.primary, m.x, m.y));
    for (n, m) in monitors.iter_mut().enumerate() {
        m.index = n;
    }
    monitors
}

fn vendor_name(letters: &str) -> String {
    match letters {
        "BNQ" => "BenQ".into(),
        "HEC" => "Hisense".into(),
        "HPN" => "HP".into(),
        "DEL" => "Dell".into(),
        "SAM" => "Samsung".into(),
        "GSM" => "LG".into(),
        "AOC" => "AOC".into(),
        "ACR" => "Acer".into(),
        "ASU" => "ASUS".into(),
        "MSI" => "MSI".into(),
        "VSC" => "ViewSonic".into(),
        "LEN" => "Lenovo".into(),
        "PHL" => "Philips".into(),
        "EIZ" => "EIZO".into(),
        "AUO" => "AU Optronics".into(),
        "CMN" => "Chimei".into(),
        "LGD" => "LG Display".into(),
        _ => letters.to_string(),
    }
}

/// Read the monitor's EDID block and decode vendor + model name.
fn edid_info(code: &str) -> (String, String, String) {
    if code.is_empty() {
        return (String::new(), String::new(), String::new());
    }
    let hklm = winreg::RegKey::predef(winreg::enums::HKEY_LOCAL_MACHINE);
    let base = format!("SYSTEM\\CurrentControlSet\\Enum\\DISPLAY\\{code}");
    let Ok(vk) = hklm.open_subkey(&base) else {
        return (String::new(), String::new(), String::new());
    };
    for inst in vk.enum_keys().filter_map(|k| k.ok()) {
        if let Ok(dp) = vk.open_subkey(format!("{inst}\\Device Parameters")) {
            if let Ok(edid) = dp.get_raw_value("EDID") {
                let bytes = edid.bytes;
                if bytes.len() >= 128 {
                    return parse_edid(&bytes);
                }
            }
        }
    }
    (String::new(), String::new(), String::new())
}

fn parse_edid(b: &[u8]) -> (String, String, String) {
    // manufacturer ID: 3 compressed 5-bit letters, big endian at bytes 8..10
    let m: u16 = ((b[8] as u16) << 8) | b[9] as u16;
    let a = (((m >> 10) & 0x1f) as u8 + 64) as char;
    let c = (((m >> 5) & 0x1f) as u8 + 64) as char;
    let d = ((m & 0x1f) as u8 + 64) as char;
    let vendor_code = format!("{a}{c}{d}");
    let vendor = vendor_name(&vendor_code);

    let mut name = String::new();
    for off in [54usize, 72, 90, 108] {
        if off + 18 <= b.len() && b[off] == 0 && b[off + 1] == 0 && b[off + 2] == 0 && b[off + 3] == 0xFC {
            let raw = &b[off + 5..off + 18];
            let end = raw
                .iter()
                .position(|c| *c == 0x0A || *c == 0)
                .unwrap_or(raw.len());
            name = String::from_utf8_lossy(&raw[..end]).trim().to_string();
            break;
        }
    }
    if name.is_empty() {
        name = vendor.clone();
    }
    (vendor_code, name, vendor)
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn with_dc<T>(device: &str, f: impl FnOnce(*mut std::ffi::c_void) -> T) -> Option<T> {
    let driver = wide("DISPLAY");
    let dev = wide(device);
    unsafe {
        let hdc = CreateDCW(driver.as_ptr(), dev.as_ptr(), std::ptr::null(), std::ptr::null());
        if hdc.is_null() {
            return None;
        }
        let r = f(hdc);
        DeleteDC(hdc);
        Some(r)
    }
}

/// Read the current 256-entry per-channel gamma ramp (768 u16).
pub fn get_ramp(device: &str) -> Option<[u16; 768]> {
    with_dc(device, |hdc| {
        let mut ramp = [0u16; 768];
        let ok = unsafe {
            GetDeviceGammaRamp(hdc, ramp.as_mut_ptr() as *mut std::ffi::c_void)
        };
        if ok == 0 {
            None
        } else {
            Some(ramp)
        }
    })?
}

/// Apply a 768-entry ramp to one display output.
pub fn set_ramp(device: &str, ramp: &[u16; 768]) -> Result<(), String> {
    match with_dc(device, |hdc| unsafe {
        SetDeviceGammaRamp(hdc, ramp.as_ptr() as *const std::ffi::c_void)
    }) {
        Some(0) => Err("SetDeviceGammaRamp was rejected by the display driver".into()),
        Some(_) => Ok(()),
        None => Err(format!("cannot open a device context for {device}")),
    }
}

pub fn identity_ramp() -> [u16; 768] {
    let mut r = [0u16; 768];
    for i in 0..256usize {
        let v = (i as u32 * 257) as u16; // 0..65535 across 256 entries
        r[i] = v;
        r[256 + i] = v;
        r[512 + i] = v;
    }
    r
}
