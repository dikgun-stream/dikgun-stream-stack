"""Capture the OBS window so the Vertical Canvas dock can be inspected.

obs-websocket only describes the main canvas, so there is no query that answers
"what does the vertical dock show". A picture of the actual window does.

Uses PrintWindow with PW_RENDERFULLCONTENT, which works for windows that render
through DirectComposition - plain BitBlt comes back black for those.
"""

import ctypes
import ctypes.wintypes as wt
import os
import sys

OUT = (r"C:\Users\JR\Documents\deepseek-harness\default-workspace"
       r"\obs-build\obs-window.png")

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

PW_RENDERFULLCONTENT = 0x00000002


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def find_obs_window():
    handles = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, lparam):
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0 and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if "obs" in title.lower():
                handles.append((hwnd, title, pid.value))
        return True

    user32.EnumWindows(cb, 0)
    return handles


def capture(hwnd, path):
    rect = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w <= 0 or h <= 0:
        return False, "window has no size"

    hdc = user32.GetWindowDC(hwnd)
    memdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(memdc, bmp)
    ok = user32.PrintWindow(hwnd, memdc, PW_RENDERFULLCONTENT)
    if not ok:
        ok = user32.PrintWindow(hwnd, memdc, 0)

    # pull the bitmap out via BMP file format
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wt.WORD),
                    ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD),
                    ("biClrImportant", wt.DWORD)]

    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.biWidth = w
    bi.biHeight = -h          # top-down
    bi.biPlanes = 1
    bi.biBitCount = 24
    bi.biCompression = 0

    stride = ((w * 3 + 3) // 4) * 4
    buf = ctypes.create_string_buffer(stride * h)
    gdi32.GetDIBits(memdc, bmp, 0, h, buf, ctypes.byref(bi), 0)

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(memdc)
    user32.ReleaseDC(hwnd, hdc)

    import struct
    header = struct.pack("<2sIHHI", b"BM", 14 + 40 + len(buf), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 24, 0, len(buf), 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(header + info + buf.raw)
    return True, f"{w}x{h}"


def main():
    found = find_obs_window()
    if not found:
        print("no visible OBS window found")
        return 1
    print("windows:")
    for h, t, p in found:
        print("   hwnd={} pid={} title={!r}".format(h, p, t[:70]))

    # the main window is the largest one
    best = None
    for h, t, p in found:
        r = RECT()
        user32.GetWindowRect(h, ctypes.byref(r))
        area = (r.right - r.left) * (r.bottom - r.top)
        if best is None or area > best[0]:
            best = (area, h, t)

    area, hwnd, title = best
    ok, info = capture(hwnd, OUT)
    print("capture:", "ok" if ok else "FAILED", info, "->", OUT)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
