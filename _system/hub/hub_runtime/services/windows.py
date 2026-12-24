# -*- coding: utf-8 -*-
"""Windows helpers: enumerate top-level windows and capture a single window (even when covered by other windows).

Capture strategy (best first):
  1. PrintWindow(hwnd, PW_RENDERFULLCONTENT) — asks the window (incl. DWM-composed / Chrome / Qt / Electron) to render into our bitmap;
     works while the window is covered. Fails for some exclusive-fullscreen games.
  2. PrintWindow(hwnd, 0) — classic GDI render.
  3. Screen crop of the window rectangle (only correct when nothing covers the window).
Minimized windows cannot be rendered; with restore=True the window is restored without activation, captured and minimized again.
"""
import ctypes
import io
import os
import sys
import time
from ctypes import wintypes

IS_WIN = sys.platform.startswith("win")

if IS_WIN:
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    dwmapi = ctypes.windll.dwmapi
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.GetWindowDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    try:
        dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    except Exception:
        pass

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

GA_ROOT = 2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
PW_RENDERFULLCONTENT = 0x00000002
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
SW_SHOWNOACTIVATE = 4
SW_MINIMIZE = 6


def _text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _cls(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _pid(hwnd):
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _proc_name(pid, cache={}):
    if pid in cache:
        return cache[pid]
    name = ""
    try:
        h = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                name = os.path.basename(buf.value)
            kernel32.CloseHandle(h)
    except Exception:
        pass
    cache[pid] = name
    return name


def _cloaked(hwnd):
    try:
        v = wintypes.DWORD(0)
        dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
        return bool(v.value)
    except Exception:
        return False


def _bounds(hwnd):
    """Visible frame bounds (without the invisible resize borders) in physical pixels."""
    r = wintypes.RECT()
    try:
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) == 0 and r.right > r.left:
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def list_windows(include_hidden=False):
    """Top-level windows with a title, front-to-back (z-order)."""
    if not IS_WIN:
        return []
    out = []
    fg = user32.GetForegroundWindow()

    def cb(hwnd, _):
        try:
            if user32.GetAncestor(hwnd, GA_ROOT) != hwnd:
                return True
            visible = bool(user32.IsWindowVisible(hwnd))
            if not visible and not include_hidden:
                return True
            title = _text(hwnd)
            if not title:
                return True
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if ex & WS_EX_TOOLWINDOW and not include_hidden:
                return True
            if _cloaked(hwnd) and not include_hidden:
                return True
            l, t, r, b = _bounds(hwnd)
            pid = _pid(hwnd)
            out.append({"hwnd": int(hwnd), "title": title, "class": _cls(hwnd), "pid": pid, "process": _proc_name(pid), "rect": [l, t, r - l, b - t],
                        "minimized": bool(user32.IsIconic(hwnd)), "foreground": int(hwnd) == int(fg or 0), "visible": visible})
        except Exception:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def find_window(query):
    """query: hwnd (int / 'hwnd:123'), 'pid:123', process name ('chrome.exe'), or a case-insensitive title substring."""
    if not IS_WIN:
        return None, "Тільки для Windows"
    wins = list_windows()
    q = str(query or "").strip()
    if not q:
        return None, "Вкажи window=<частина заголовка | hwnd | pid:N | ім'я.exe>"
    if q.lower().startswith("hwnd:"):
        q = q[5:]
    if q.isdigit():
        h = int(q)
        w = next((w for w in wins if w["hwnd"] == h), None)
        if w:
            return w, None
        hidden = next((w for w in list_windows(True) if w["hwnd"] == h), None)
        return (hidden, None) if hidden else (None, f"Вікно hwnd={h} не знайдено")
    if q.lower().startswith("pid:") and q[4:].isdigit():
        pid = int(q[4:])
        cands = [w for w in wins if w["pid"] == pid]
    elif q.lower().endswith(".exe"):
        cands = [w for w in wins if w["process"].lower() == q.lower()]
    else:
        ql = q.lower()
        cands = [w for w in wins if ql in w["title"].lower()]
        exact = [w for w in cands if w["title"].lower() == ql]
        if exact:
            cands = exact
    if not cands:
        return None, f"Вікно «{query}» не знайдено. Список: GET /api/windows"
    # prefer the largest non-minimized window (top-most in z-order first)
    cands.sort(key=lambda w: (w["minimized"], -(w["rect"][2] * w["rect"][3])))
    return cands[0], None


def capture_window(query, method="auto", client=False, restore=False):
    """Return (PIL.Image, info dict). Raises RuntimeError with a Ukrainian message on failure."""
    w, e = find_window(query)
    if e:
        raise RuntimeError(e)
    hwnd = wintypes.HWND(w["hwnd"])
    restored = False
    try:
        if w["minimized"]:
            if not restore:
                raise RuntimeError(f"Вікно «{w['title']}» згорнуте — Windows не рендерить згорнуті вікна. Додай restore=1 (вікно буде розгорнуто без активації і згорнуто назад).")
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            restored = True
            time.sleep(0.35)
        l, t, r, b = _bounds(hwnd)
        wr = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(wr))          # full rect incl. invisible borders = PrintWindow canvas
        full_w, full_h = max(1, wr.right - wr.left), max(1, wr.bottom - wr.top)
        crop = (l - wr.left, t - wr.top, r - wr.left, b - wr.top)   # visible frame inside the canvas
        if client:
            cr = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(cr))
            pt = wintypes.POINT(0, 0)
            user32.ClientToScreen(hwnd, ctypes.byref(pt))
            crop = (pt.x - wr.left, pt.y - wr.top, pt.x - wr.left + cr.right, pt.y - wr.top + cr.bottom)
        img, used = None, ""
        if method in ("auto", "print", "print_full"):
            for flag, name in (((PW_RENDERFULLCONTENT, "printwindow_full"),) if method != "print" else ()) + ((0, "printwindow"),):
                img = _print_window(hwnd, full_w, full_h, flag)
                if img is not None and not _blank(img):
                    used = name
                    break
                img = None
        if img is None and method in ("auto", "screen"):
            from PIL import ImageGrab
            scr = ImageGrab.grab(all_screens=True)
            # all_screens origin = virtual screen top-left
            vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
            img = scr.crop((wr.left - vx, wr.top - vy, wr.right - vx, wr.bottom - vy))
            used = "screen_crop (вікно може бути перекрите іншими)"
        if img is None:
            raise RuntimeError("Не вдалося відрендерити вікно (PrintWindow повернув порожнє зображення)")
        x0, y0, x1, y1 = [max(0, v) for v in crop]
        if x1 - x0 > 8 and y1 - y0 > 8 and (x1 <= img.width and y1 <= img.height):
            img = img.crop((x0, y0, x1, y1))
        info = {**w, "method": used, "restored": restored, "client": bool(client), "size": [img.width, img.height]}
        return img, info
    finally:
        if restored:
            try:
                user32.ShowWindow(hwnd, SW_MINIMIZE)
            except Exception:
                pass


def _print_window(hwnd, w, h, flags):
    from PIL import Image
    hdc_win = user32.GetWindowDC(hwnd)
    if not hdc_win:
        return None
    hdc = gdi32.CreateCompatibleDC(hdc_win)
    bmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
    old = gdi32.SelectObject(hdc, bmp)
    try:
        ok = user32.PrintWindow(hwnd, hdc, flags)
        if not ok:
            return None
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h          # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        buf = ctypes.create_string_buffer(w * h * 4)
        got = gdi32.GetDIBits(hdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
        if not got:
            return None
        img = Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1).convert("RGB")
        return img
    finally:
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(hdc)
        user32.ReleaseDC(hwnd, hdc_win)


def _blank(img):
    """True when the render is (almost) uniformly black/white → treat as failure."""
    try:
        small = img.resize((32, 32))
        px = list(small.getdata())
        dark = sum(1 for p in px if max(p) < 8)
        light = sum(1 for p in px if min(p) > 247)
        return dark > len(px) * 0.985 or light > len(px) * 0.995
    except Exception:
        return False


def encode(img, scale=1.0, fmt="PNG", quality=85):
    if scale and 0 < scale < 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
    buf = io.BytesIO()
    if fmt.upper() in ("JPG", "JPEG"):
        img.convert("RGB").save(buf, "JPEG", quality=int(quality))
    else:
        img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), img.size
