#!/usr/bin/env python3
"""Win32 window helpers: find Discord's stream popout windows and tile them.

CDP's Browser.getWindowForTarget is not implemented by Electron, so the popout
windows are placed the same way streamer-mode does it: enumerate top-level
windows, then SetWindowPos with the DWM visible-frame compensation.
"""

from __future__ import annotations

import ctypes
import html
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_NOCOPYBITS = 0x0100
SWP_ASYNCWINDOWPOS = 0x4000
SW_RESTORE = 9
DWMWA_EXTENDED_FRAME_BOUNDS = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _process_name(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
        return ""
    finally:
        kernel32.CloseHandle(h)


def _visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS,
                                    ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def windows() -> list[dict]:
    """Visible top-level windows that belong to Discord."""
    out: list[dict] = []

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 2)
        user32.GetWindowTextW(hwnd, buf, length + 2)
        title = buf.value.strip()
        if not title:
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = _process_name(pid.value)
        if name.lower() not in ("discord.exe",):
            return True
        out.append({"hwnd": hwnd, "title": title, "pid": pid.value,
                    "rect": _window_rect(hwnd), "visible_rect": _visible_rect(hwnd)})
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return out


def stream_popouts() -> list[dict]:
    """Discord stream popout windows, keyed by the streamer name in the title."""
    found = []
    for w in windows():
        title = html.unescape(w["title"])
        if title.endswith("'s Stream") or title.endswith("\u2019s Stream"):
            w["title"] = title
            w["streamer"] = title.rsplit("'", 1)[0].rsplit("\u2019", 1)[0]
            found.append(w)
    return found


def place_window(hwnd: int, x: int, y: int, w: int, h: int, label: str = "",
                 attempts: int = 3) -> tuple[bool, tuple[int, int, int, int]]:
    """Place a window so its VISIBLE frame lands exactly on (x, y, w, h)."""
    user32.ShowWindow(hwnd, SW_RESTORE)
    time.sleep(0.12)
    rx, ry, rw, rh = _window_rect(hwnd)
    vx, vy, vw, vh = _visible_rect(hwnd)
    # Per-side invisible frame that Windows/DWM keeps around the visible content.
    left, top = vx - rx, vy - ry
    right = (rx + rw) - (vx + vw)
    bottom = (ry + rh) - (vy + vh)
    tx, ty = x - left, y - top
    tw, th = w + left + right, h + top + bottom
    flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOCOPYBITS | SWP_ASYNCWINDOWPOS
    last = (vx, vy, vw, vh)
    for _ in range(attempts):
        user32.SetWindowPos(hwnd, 0, tx, ty, tw, th, flags)
        time.sleep(0.25)
        last = _visible_rect(hwnd)
        if (abs(last[0] - x) <= 2 and abs(last[1] - y) <= 2 and
                abs(last[2] - w) <= 2 and abs(last[3] - h) <= 2):
            return True, last
    return False, last
