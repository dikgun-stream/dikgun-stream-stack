//! The window: a custom-drawn dark UI (no external UI toolkit) with global
//! hotkeys registered on the same message loop.

use crate::catalog;
use crate::display::{self, Monitor};
use std::mem::zeroed;
use std::sync::atomic::{AtomicIsize, Ordering};
use std::sync::{Mutex, OnceLock};
use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    BeginPaint, BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, CreateFontW, CreatePen,
    CreateSolidBrush, DeleteDC, DeleteObject, DrawTextW, Ellipse, EndPaint, FillRect, InvalidateRect,
    PAINTSTRUCT, RoundRect, SelectObject, SetBkMode, SetTextColor, SRCCOPY, TRANSPARENT, UpdateWindow,
};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::RegisterHotKey;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DispatchMessageW, GetClientRect, GetMessageW, LoadCursorW,
    PostQuitMessage, RegisterClassExW, ShowWindow, TranslateMessage,
    MSG, WNDCLASSEXW, WS_CAPTION, WS_MINIMIZEBOX, WS_OVERLAPPED, WS_SYSMENU, WS_VISIBLE,
    CS_HREDRAW, CS_VREDRAW, IDC_ARROW, SW_SHOW, WM_DESTROY, WM_ERASEBKGND, WM_HOTKEY,
    WM_LBUTTONDOWN, WM_PAINT,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;

const fn rgb(r: u8, g: u8, b: u8) -> u32 {
    (r as u32) | ((g as u32) << 8) | ((b as u32) << 16)
}
const C_BG: u32 = rgb(13, 17, 23);
const C_PANEL: u32 = rgb(21, 27, 35);
const C_PANEL2: u32 = rgb(30, 38, 48);
const C_BORDER: u32 = rgb(35, 44, 56);
const C_TEXT: u32 = rgb(201, 213, 227);
const C_MUTED: u32 = rgb(124, 138, 156);
const C_ACCENT: u32 = rgb(74, 222, 128);
const C_ACCENT_BG: u32 = rgb(20, 48, 31);
const C_WARN: u32 = rgb(251, 191, 36);

const DT_LEFT: u32 = 0;
const DT_RIGHT: u32 = 2;
const DT_CENTER: u32 = 1;
const DT_VCENTER: u32 = 4;
const DT_SINGLELINE: u32 = 0x20;
const DT_NOCLIP: u32 = 0x100;

const MOD_CONTROL: u32 = 0x2;
const VK_PRIOR: u32 = 0x21; // PageUp  -> Night
const VK_NEXT: u32 = 0x22; // PageDown -> Gamma 2
const VK_END: u32 = 0x23; // End      -> Gamma 1

struct AppState {
    monitors: Vec<Monitor>,
    selected: usize,
    active: Option<usize>,
    status: String,
    hotkey_ok: bool,
}

#[derive(Clone, Copy)]
enum Act {
    Monitor(usize),
    Preset(usize),
}

#[derive(Clone, Copy)]
struct Hit {
    x1: i32,
    y1: i32,
    x2: i32,
    y2: i32,
    act: Act,
}

static APP: OnceLock<Mutex<AppState>> = OnceLock::new();
static HWND_GLOBAL: AtomicIsize = AtomicIsize::new(0);
static HITS: Mutex<Vec<Hit>> = Mutex::new(Vec::new());

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn redraw() {
    let h = HWND_GLOBAL.load(Ordering::SeqCst);
    if h != 0 {
        unsafe { InvalidateRect(h as HWND, std::ptr::null(), 1) };
    }
}

// ---------------------------------------------------------------- GDI helpers

unsafe fn text(
    hdc: *mut std::ffi::c_void,
    s: &str,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    px: i32,
    weight: i32,
    color: u32,
    align: u32,
) {
    let mut r = RECT { left: x, top: y, right: x + w, bottom: y + h };
    let face = wide("Segoe UI");
    let f = CreateFontW(
        -px, 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0, face.as_ptr(),
    );
    let old = SelectObject(hdc, f);
    SetBkMode(hdc, TRANSPARENT as i32);
    SetTextColor(hdc, color);
    let mut u: Vec<u16> = s.encode_utf16().collect();
    DrawTextW(
        hdc,
        u.as_mut_ptr(),
        u.len() as i32,
        &mut r,
        align | DT_SINGLELINE | DT_VCENTER | DT_NOCLIP,
    );
    SelectObject(hdc, old);
    DeleteObject(f);
}

unsafe fn card(hdc: *mut std::ffi::c_void, r: RECT, radius: i32, fill: u32, border: u32) {
    let br = CreateSolidBrush(fill);
    let pen = CreatePen(0, 1, border);
    let oldb = SelectObject(hdc, br);
    let oldp = SelectObject(hdc, pen);
    RoundRect(hdc, r.left, r.top, r.right, r.bottom, radius * 2, radius * 2);
    SelectObject(hdc, oldb);
    SelectObject(hdc, oldp);
    DeleteObject(br);
    DeleteObject(pen);
}

unsafe fn dot(hdc: *mut std::ffi::c_void, cx: i32, cy: i32, r: i32, color: u32) {
    let br = CreateSolidBrush(color);
    let pen = CreatePen(0, 1, color);
    let oldb = SelectObject(hdc, br);
    let oldp = SelectObject(hdc, pen);
    Ellipse(hdc, cx - r, cy - r, cx + r, cy + r);
    SelectObject(hdc, oldb);
    SelectObject(hdc, oldp);
    DeleteObject(br);
    DeleteObject(pen);
}

unsafe fn hline(hdc: *mut std::ffi::c_void, x1: i32, y: i32, x2: i32, color: u32) {
    let r = RECT { left: x1, top: y, right: x2, bottom: y + 1 };
    let br = CreateSolidBrush(color);
    FillRect(hdc, &r, br);
    DeleteObject(br);
}

// ------------------------------------------------------------------- actions

fn apply_preset(pi: usize) {
    let ps = catalog::presets();
    let mut st = APP.get().unwrap().lock().unwrap();
    let mi = st.selected;
    let device = st.monitors[mi].device.clone();
    let name = st.monitors[mi].display_name();
    match display::set_ramp(&device, &ps[pi].ramp) {
        Ok(()) => {
            st.active = Some(pi);
            st.status = format!("{} → {}", ps[pi].name, name);
        }
        Err(e) => {
            st.status = format!("Could not apply {}: {e}", ps[pi].name);
        }
    }
    drop(st);
    redraw();
}

fn select_monitor(i: usize) {
    let mut st = APP.get().unwrap().lock().unwrap();
    st.selected = i;
    let device = st.monitors[i].device.clone();
    let name = st.monitors[i].display_name();
    st.active = display::get_ramp(&device).and_then(|r| catalog::detect(&r));
    let ps = catalog::presets();
    st.status = match st.active {
        Some(a) => format!("{} is active on {}", ps[a].name, name),
        None => format!("No DikGun preset on {} (default / custom ramp)", name),
    };
    drop(st);
    redraw();
}

fn click(x: i32, y: i32) {
    let hit = HITS
        .lock()
        .unwrap()
        .iter()
        .copied()
        .find(|h| x >= h.x1 && x <= h.x2 && y >= h.y1 && y <= h.y2);
    if let Some(h) = hit {
        match h.act {
            Act::Monitor(i) => select_monitor(i),
            Act::Preset(j) => apply_preset(j),
        }
    }
}

// --------------------------------------------------------------------- paint

unsafe fn paint(hwnd: HWND) {
    let mut ps: PAINTSTRUCT = zeroed();
    let hdc = BeginPaint(hwnd, &mut ps);
    let mut rc: RECT = zeroed();
    GetClientRect(hwnd, &mut rc);
    let w = rc.right.max(1);
    let h = rc.bottom.max(1);

    let mem = CreateCompatibleDC(hdc);
    let bmp = CreateCompatibleBitmap(hdc, w, h);
    let oldbmp = SelectObject(mem, bmp);
    let bg = CreateSolidBrush(C_BG);
    FillRect(mem, &rc, bg);
    DeleteObject(bg);

    let mut hits: Vec<Hit> = Vec::new();
    let st = APP.get().unwrap().lock().unwrap();
    let m: i32 = 24;

    text(mem, "DikGun Display", m, 14, w - 2 * m, 36, 26, 700, C_TEXT, DT_LEFT);
    text(
        mem,
        "Monitor colour presets  ·  a Rust replacement for RivaTuner's hotkeys",
        m,
        50,
        w - 2 * m,
        20,
        13,
        400,
        C_MUTED,
        DT_LEFT,
    );
    hline(mem, m, 80, w - m, C_BORDER);

    text(mem, "MONITORS  ·  click one to make it the target", m, 90, w - 2 * m, 18, 11, 700, C_MUTED, DT_LEFT);

    let mut y = 112i32;
    for (i, mon) in st.monitors.iter().enumerate() {
        let r = RECT { left: m, top: y, right: w - m, bottom: y + 54 };
        let on = i == st.selected;
        card(mem, r, 10, if on { C_PANEL2 } else { C_PANEL }, if on { C_ACCENT } else { C_BORDER });
        hits.push(Hit { x1: m, y1: y, x2: w - m, y2: y + 54, act: Act::Monitor(i) });
        dot(mem, m + 22, y + 27, 5, if on { C_ACCENT } else { C_BORDER });
        text(mem, &mon.display_name(), m + 40, y + 4, w - 2 * m - 150, 24, 17, 700, C_TEXT, DT_LEFT);
        text(mem, &mon.spec(), m + 40, y + 27, w - 2 * m - 150, 20, 12, 400, C_MUTED, DT_LEFT);
        if mon.primary {
            text(mem, "PRIMARY", w - m - 105, y + 6, 88, 18, 10, 700, C_MUTED, DT_RIGHT);
        }
        if on {
            text(mem, "TARGET", w - m - 105, y + 27, 88, 18, 10, 700, C_ACCENT, DT_RIGHT);
        }
        y += 62;
    }

    y += 10;
    text(mem, "PRESETS", m, y, w - 2 * m, 18, 11, 700, C_MUTED, DT_LEFT);
    y += 22;
    let presets = catalog::presets();
    let n = presets.len() as i32;
    let gap = 10i32;
    let bw = (w - 2 * m - gap * (n - 1)) / n;
    let bh = 72i32;
    for (j, p) in presets.iter().enumerate() {
        let x = m + j as i32 * (bw + gap);
        let on = st.active == Some(j);
        let r = RECT { left: x, top: y, right: x + bw, bottom: y + bh };
        card(mem, r, 10, if on { C_ACCENT_BG } else { C_PANEL }, if on { C_ACCENT } else { C_BORDER });
        hits.push(Hit { x1: x, y1: y, x2: x + bw, y2: y + bh, act: Act::Preset(j) });
        text(mem, p.name, x, y + 8, bw, 26, 18, 700, if on { C_ACCENT } else { C_TEXT }, DT_CENTER);
        text(mem, p.hint, x, y + 38, bw, 20, 11, 400, C_MUTED, DT_CENTER);
    }
    y += bh + 14;

    if st.hotkey_ok {
        text(
            mem,
            "Global hotkeys: Ctrl+PageUp Night · Ctrl+PageDown Gamma 2 · Ctrl+End Gamma 1",
            m,
            y,
            w - 2 * m,
            18,
            12,
            400,
            C_MUTED,
            DT_LEFT,
        );
    } else {
        text(
            mem,
            "Hotkeys busy — RivaTuner is holding Ctrl+PageUp/PageDown/End. Close RivaTuner to hand them over.",
            m,
            y,
            w - 2 * m,
            18,
            12,
            400,
            C_WARN,
            DT_LEFT,
        );
    }

    let sy = h - 40;
    hline(mem, m, sy - 8, w - m, C_BORDER);
    text(mem, &st.status, m, sy, w - 2 * m, 22, 13, 400, C_ACCENT, DT_LEFT);
    drop(st);

    *HITS.lock().unwrap() = hits;

    BitBlt(hdc, 0, 0, w, h, mem, 0, 0, SRCCOPY);
    SelectObject(mem, oldbmp);
    DeleteObject(bmp);
    DeleteDC(mem);
    EndPaint(hwnd, &ps);
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    match msg {
        WM_PAINT => {
            paint(hwnd);
            0
        }
        WM_ERASEBKGND => 1,
        WM_LBUTTONDOWN => {
            let x = (lparam & 0xffff) as i16 as i32;
            let y = ((lparam >> 16) & 0xffff) as i16 as i32;
            click(x, y);
            0
        }
        WM_HOTKEY => {
            let id = wparam as usize;
            if (1..=3).contains(&id) {
                apply_preset(id - 1);
            }
            0
        }
        WM_DESTROY => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

pub fn run() {
    let monitors = display::enumerate();
    if monitors.is_empty() {
        eprintln!("no displays found");
        return;
    }
    let ps = catalog::presets();
    let active = display::get_ramp(&monitors[0].device).and_then(|r| catalog::detect(&r));
    let status = match active {
        Some(a) => format!("{} is active on {}", ps[a].name, monitors[0].display_name()),
        None => format!("No DikGun preset on {} (default / custom ramp)", monitors[0].display_name()),
    };
    let _ = APP.set(Mutex::new(AppState {
        monitors,
        selected: 0,
        active,
        status,
        hotkey_ok: false,
    }));

    unsafe {
        let hinst = GetModuleHandleW(std::ptr::null());
        let cls = wide("DikGunDisplayWindow");
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(wndproc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: hinst,
            hIcon: std::ptr::null_mut(),
            hCursor: LoadCursorW(std::ptr::null_mut(), IDC_ARROW),
            hbrBackground: std::ptr::null_mut(),
            lpszMenuName: std::ptr::null(),
            lpszClassName: cls.as_ptr(),
            hIconSm: std::ptr::null_mut(),
        };
        RegisterClassExW(&wc);
        let title = wide("DikGun Display");
        let hwnd = CreateWindowExW(
            0,
            cls.as_ptr(),
            title.as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE,
            0x8000_0000u32 as i32, // CW_USEDEFAULT
            0x8000_0000u32 as i32,
            720,
            640,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            hinst,
            std::ptr::null(),
        );
        if hwnd.is_null() {
            eprintln!("could not create the window");
            return;
        }
        HWND_GLOBAL.store(hwnd as isize, Ordering::SeqCst);
        ShowWindow(hwnd, SW_SHOW);
        UpdateWindow(hwnd);

        // The same hotkeys RivaTuner's launcher uses. If RivaTuner is running it
        // already owns them - then we say so in the footer.
        let mut ok = true;
        ok &= RegisterHotKey(hwnd, 1, MOD_CONTROL, VK_PRIOR) != 0; // Night
        ok &= RegisterHotKey(hwnd, 2, MOD_CONTROL, VK_END) != 0; // Gamma 1
        ok &= RegisterHotKey(hwnd, 3, MOD_CONTROL, VK_NEXT) != 0; // Gamma 2
        APP.get().unwrap().lock().unwrap().hotkey_ok = ok;
        redraw();

        let mut msg: MSG = zeroed();
        while GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0) > 0 {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
}
