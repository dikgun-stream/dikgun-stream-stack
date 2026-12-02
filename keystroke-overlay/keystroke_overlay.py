#!/usr/bin/env python3
"""Keystroke overlay for EFT throw-timing tests.

Shows a running clock plus your most recent key / mouse-button presses, each
stamped with the millisecond it was pressed, and writes the same events to a
CSV log next to this script.

The OBS replay buffer records the composed scene exactly like the stream does,
so once this window is part of a scene it appears in both:

  Source route (recommended, works with Game Capture):
    OBS -> + -> Window Capture -> select this window
    right-click the source -> Filters -> + -> Color Key -> key Black
    position / scale it over the game in the scene.

  Desktop route:
    Use a Display Capture source instead; the overlay is on the desktop.

Hotkeys:  F8 reset clock   F9 hide/show   F12 quit
"""

import argparse
import csv
import ctypes
import ctypes.wintypes as wt
import datetime as _dt
import os
import queue
import sys
import threading
import time
import tkinter as tk

# ---------------------------------------------------------------------------
# Win32 hook plumbing
# ---------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x020B, 0x020C

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), ctypes.c_void_p, wt.UINT, wt.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetAncestor.restype = ctypes.c_void_p
user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wt.POINT),
        ("mouseData", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


VK_NAMES = {}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK_NAMES[ord(_c)] = _c
for _c in "0123456789":
    VK_NAMES[ord(_c)] = _c
for _i in range(12):
    VK_NAMES[0x70 + _i] = f"F{_i + 1}"
VK_NAMES.update({
    0x08: "BKSP", 0x09: "TAB", 0x0D: "ENTER", 0x10: "SHIFT", 0x11: "CTRL",
    0x12: "ALT", 0x13: "PAUSE", 0x14: "CAPS", 0x1B: "ESC", 0x20: "SPACE",
    0x21: "PGUP", 0x22: "PGDN", 0x23: "END", 0x24: "HOME", 0x25: "LEFT",
    0x26: "UP", 0x27: "RIGHT", 0x28: "DOWN", 0x2C: "PRTSC", 0x2D: "INS",
    0x2E: "DEL", 0x5B: "WIN", 0x5C: "WIN", 0x5D: "MENU",
    0x30: "0", 0x60: "NUM0", 0x61: "NUM1", 0x62: "NUM2", 0x63: "NUM3",
    0x64: "NUM4", 0x65: "NUM5", 0x66: "NUM6", 0x67: "NUM7", 0x68: "NUM8",
    0x69: "NUM9", 0x6A: "NUM*", 0x6B: "NUM+", 0x6D: "NUM-", 0x6E: "NUM.",
    0x6F: "NUM/", 0x90: "NUMLK", 0x91: "SCRLK",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
})
HOTKEYS = {0x77: "F8", 0x78: "F9", 0x7B: "F12"}

MOUSE_DOWN = {
    WM_LBUTTONDOWN: "LMB",
    WM_RBUTTONDOWN: "RMB",
    WM_MBUTTONDOWN: "MMB",
}


def _now():
    return time.perf_counter()


def fmt_clock(seconds):
    seconds = max(0.0, seconds)
    m, s = divmod(seconds, 60.0)
    return f"{int(m):02d}:{s:06.3f}"


class Recorder:
    """Low-level keyboard + mouse hooks feeding a thread-safe queue."""

    def __init__(self, events):
        self.events = events
        self.held = set()
        self._kb_cb = HOOKPROC(self._on_key)
        self._ms_cb = HOOKPROC(self._on_mouse)

    def _on_key(self, n_code, w_param, l_param):
        try:
            if n_code == 0:
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kb.vkCode)
                if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    if vk in HOTKEYS:
                        self.held.add(vk)
                        self.events.put((_now(), "hotkey", HOTKEYS[vk]))
                    elif vk not in self.held:
                        self.held.add(vk)
                        self.events.put((_now(), "key_down", VK_NAMES.get(vk, f"VK_{vk:02X}")))
                elif w_param in (WM_KEYUP, WM_SYSKEYUP):
                    self.held.discard(vk)
                    self.events.put((_now(), "key_up", VK_NAMES.get(vk, f"VK_{vk:02X}")))
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _on_mouse(self, n_code, w_param, l_param):
        try:
            if n_code == 0:
                ms = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if w_param == WM_XBUTTONDOWN:
                    name = "X1" if (ms.mouseData >> 16) == 1 else "X2"
                    self.events.put((_now(), "mouse_down", name))
                elif w_param == WM_XBUTTONUP:
                    name = "X1" if (ms.mouseData >> 16) == 1 else "X2"
                    self.events.put((_now(), "mouse_up", name))
                elif w_param in MOUSE_DOWN:
                    self.events.put((_now(), "mouse_down", MOUSE_DOWN[w_param]))
                elif w_param in (WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP):
                    up = {WM_LBUTTONUP: "LMB", WM_RBUTTONUP: "RMB", WM_MBUTTONUP: "MMB"}
                    self.events.put((_now(), "mouse_up", up[w_param]))
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)


def hook_loop(recorder):
    kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, recorder._kb_cb, None, 0)
    ms_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, recorder._ms_cb, None, 0)
    print(f"hooks installed: keyboard={bool(kb_hook)} mouse={bool(ms_hook)}", flush=True)
    if not kb_hook and not ms_hook:
        print("ERROR: SetWindowsHookEx failed", file=sys.stderr)
        return
    msg = wt.MSG()
    while True:
        res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if res == 0 or res == -1:
            break
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    if kb_hook:
        user32.UnhookWindowsHookEx(kb_hook)
    if ms_hook:
        user32.UnhookWindowsHookEx(ms_hook)


class Overlay:
    def __init__(self, args, events):
        self.args = args
        self.events = events
        self.t0 = _now()
        self.session_start = self.t0
        self.recent = []
        self.visible = True
        self.recorder = Recorder(events)
        self.log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keystroke_logs")
        os.makedirs(self.log_dir, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = os.path.join(self.log_dir, f"keystroke_{stamp}.csv")
        self._csv_file = open(self.log_path, "w", newline="", encoding="utf-8")
        self._csv = csv.writer(self._csv_file)
        self._csv.writerow(["wall_iso", "mono_ms", "event", "name"])
        self._csv.writerow([_dt.datetime.now().isoformat(timespec="milliseconds"), "0.000", "session_start", "overlay"])
        self._csv_file.flush()
        print(f"LOG {self.log_path}", flush=True)

        self.root = tk.Tk()
        self.root.title("keystroke_overlay")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="black")
        if args.alpha < 1.0:
            try:
                self.root.attributes("-alpha", args.alpha)
            except tk.TclError:
                pass

        clock_font = ("Consolas", max(10, int(args.font_size * 1.4)), "bold")
        ev_font = ("Consolas", args.font_size, "bold")
        self.clock = tk.Label(self.root, text="T+ 00:00.000", font=clock_font,
                              fg="#ffffff", bg="black")
        self.clock.pack(anchor="w", padx=10, pady=(8, 0))
        self.body = tk.Text(self.root, height=args.rows, width=args.width,
                            font=ev_font, bg="black", bd=0, highlightthickness=0,
                            wrap="none", cursor="arrow")
        self.body.pack(anchor="w", padx=8, pady=(2, 8))
        self.body.configure(state="disabled")
        self.body.tag_configure("mouse", foreground="#ff6b6b")
        self.body.tag_configure("key", foreground="#e8e8e8")
        self.body.tag_configure("hotkey", foreground="#8ab4ff")

        self.root.update_idletasks()
        self._place()
        self.root.after(80, self._apply_window_styles)
        self.root.after(20, self._apply_window_styles)
        self.root.after(5, self._poll)

    # -- window geometry / styles -------------------------------------------
    def _place(self):
        self.root.update_idletasks()
        w = max(self.root.winfo_reqwidth(), 180)
        h = max(self.root.winfo_reqheight(), 80)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        pos = self.args.pos
        if pos == "tl":
            x, y = 24, 24
        elif pos == "tr":
            x, y = sw - w - 24, 24
        elif pos == "br":
            x, y = sw - w - 24, sh - h - 80
        else:
            x, y = 24, sh - h - 80
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _apply_window_styles(self):
        try:
            hwnd = user32.GetAncestor(self.root.winfo_id(), 2)  # GA_ROOT
            if not hwnd:
                hwnd = self.root.winfo_id()
            ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
            ex |= 0x00000080  # WS_EX_TOOLWINDOW
            ex |= 0x08000000  # WS_EX_NOACTIVATE
            if self.args.clickthrough:
                ex |= 0x00080000  # WS_EX_LAYERED
                ex |= 0x00000020  # WS_EX_TRANSPARENT
                if self.args.alpha < 1.0:
                    try:
                        self.root.attributes("-alpha", self.args.alpha)
                    except tk.TclError:
                        pass
            user32.SetWindowLongW(hwnd, -20, ex)
        except Exception:
            pass

    # -- logging / rendering ------------------------------------------------
    def _log_row(self, mono, kind, name):
        iso = _dt.datetime.now().isoformat(timespec="milliseconds")
        ms = (mono - self.session_start) * 1000.0
        self._csv.writerow([iso, f"{ms:.3f}", kind, name])
        try:
            self._csv_file.flush()
        except Exception:
            pass
        if self.args.verbose:
            print(f"{iso}  {kind:<10} {name}", flush=True)

    def _render(self):
        self.body.configure(state="normal")
        self.body.delete("1.0", "end")
        for clock, name, kind in self.recent:
            tag = "mouse" if kind == "mouse_down" else ("hotkey" if kind == "hotkey" else "key")
            self.body.insert("end", f"{name:<9}{clock}\n", (tag,))
        self.body.configure(state="disabled")

    def _reset(self):
        self.t0 = _now()
        del self.recent[:]
        self._render()
        self._log_row(_now(), "marker", "RESET")
        print("RESET", flush=True)

    def _toggle(self):
        self.visible = not self.visible
        if self.visible:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self.root.after(60, self._apply_window_styles)
        else:
            self.root.withdraw()
        print(f"VISIBLE={self.visible}", flush=True)

    def _quit(self):
        self._log_row(_now(), "session_end", "quit")
        try:
            self._csv_file.close()
        except Exception:
            pass
        self.root.destroy()

    # -- event pump ---------------------------------------------------------
    def _poll(self):
        try:
            while True:
                mono, kind, name = self.events.get_nowait()
                self._log_row(mono, kind, name)
                if kind in ("key_down", "mouse_down"):
                    self.recent.insert(0, (fmt_clock(mono - self.t0), name, kind))
                    del self.recent[self.args.rows:]
                    self._render()
                elif kind == "hotkey":
                    if name == "F8":
                        self._reset()
                    elif name == "F9":
                        self._toggle()
                    elif name == "F12":
                        self._quit()
                        return
        except queue.Empty:
            pass
        try:
            self.clock.configure(text="T+ " + fmt_clock(_now() - self.t0))
            self.root.after(5, self._poll)
        except tk.TclError:
            pass


def parse_args():
    p = argparse.ArgumentParser(description="Keystroke overlay for throw-timing tests")
    p.add_argument("--alpha", type=float, default=0.92, help="window opacity 0.3-1.0")
    p.add_argument("--rows", type=int, default=6, help="number of recent presses shown")
    p.add_argument("--width", type=int, default=20, help="overlay width in characters")
    p.add_argument("--font-size", type=int, default=16, help="event font size")
    p.add_argument("--pos", choices=["bl", "br", "tl", "tr"], default="bl",
                   help="screen corner for the window itself")
    p.add_argument("--clickthrough", action=argparse.BooleanOptionalAction, default=True,
                   help="let clicks pass through the window (--no-clickthrough to disable)")
    p.add_argument("--verbose", action="store_true", help="echo every event to stdout")
    return p.parse_args()


def main():
    args = parse_args()
    events = queue.Queue()
    overlay = Overlay(args, events)
    threading.Thread(target=hook_loop, args=(overlay.recorder,), daemon=True).start()
    overlay.root.mainloop()


if __name__ == "__main__":
    main()
