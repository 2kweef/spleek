"""Windows only: host a window inside the taskbar (unofficial, via SetParent)."""
import ctypes
import platform
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
LONG_PTR = ctypes.c_ssize_t


def _fn(name, restype, *argtypes):
    f = getattr(user32, name)
    f.restype, f.argtypes = restype, list(argtypes)
    return f


H, I, U, B = wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.BOOL
FindWindow = _fn("FindWindowW", H, wintypes.LPCWSTR, wintypes.LPCWSTR)
FindWindowEx = _fn("FindWindowExW", H, H, H, wintypes.LPCWSTR, wintypes.LPCWSTR)
SetParent = _fn("SetParent", H, H, H)
GetParent = _fn("GetAncestor", H, H, U)
IsWindow = _fn("IsWindow", B, H)
IsWindowVisible = _fn("IsWindowVisible", B, H)
GetClassName = _fn("GetClassNameW", I, H, wintypes.LPWSTR, I)
GetWindowRect = _fn("GetWindowRect", B, H, ctypes.POINTER(wintypes.RECT))
WindowFromPoint = _fn("WindowFromPoint", H, wintypes.POINT)
GetCursorPos = _fn("GetCursorPos", B, ctypes.POINTER(wintypes.POINT))
GetDpi = _fn("GetDpiForWindow", U, H)
GetLong = _fn("GetWindowLongPtrW", LONG_PTR, H, I)
SetLong = _fn("SetWindowLongPtrW", LONG_PTR, H, I, LONG_PTR)
SetAlpha = _fn("SetLayeredWindowAttributes", B, H, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD)
SetWindowPos = _fn("SetWindowPos", B, H, H, I, I, I, I, U)

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP, WS_CLIPSIBLINGS = 0x40000000, 0x80000000, 0x04000000
WS_EX_LAYERED, WS_EX_TOPMOST = 0x00080000, 0x00000008


def find():
    return FindWindow("Shell_TrayWnd", None)


def rect(hwnd):
    r = wintypes.RECT()
    GetWindowRect(hwnd, ctypes.byref(r))
    return r


def cursor_x():
    p = wintypes.POINT()
    GetCursorPos(ctypes.byref(p))
    return p.x


def embed(hwnd, host):
    """Turn our window into a child of the taskbar. Returns True on success."""
    style = GetLong(hwnd, GWL_STYLE)
    SetLong(hwnd, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD | WS_CLIPSIBLINGS)
    SetParent(hwnd, host)
    # Windows 11 draws the taskbar with XAML, which paints over plain child windows.
    # A layered child gets its own surface and can sit on top of it.
    ex = GetLong(hwnd, GWL_EXSTYLE)
    SetLong(hwnd, GWL_EXSTYLE, (ex & ~WS_EX_TOPMOST) | WS_EX_LAYERED)
    return GetParent(hwnd, 1) == host  # GA_PARENT


def place(hwnd, host, offset, width, height):
    """Put us `offset` pixels from the taskbar's left edge, above its other children."""
    r = rect(host)
    full_w, full_h = r.right - r.left, r.bottom - r.top
    scale = (GetDpi(host) or 96) / 96
    w, h = round(width * scale), min(full_h, round(height * scale))
    offset = max(0, min(int(8 * scale if offset is None else offset), full_w - w))
    # HWND_TOP, no activate, show, frame changed
    SetWindowPos(hwnd, None, offset, (full_h - h) // 2, w, h, 0x0010 | 0x0040 | 0x0020)
    return offset


def _name(hwnd):
    if not hwnd:
        return "none"
    buf = ctypes.create_unicode_buffer(256)
    GetClassName(hwnd, buf, 256)
    return buf.value


def report(hwnd, host, embedded):
    """Plain facts about the docking, for troubleshooting."""
    r, t = rect(hwnd), rect(host)
    centre = wintypes.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    top = WindowFromPoint(centre)
    children, child = [], None
    while len(children) < 20:
        child = FindWindowEx(host, child, None, None)
        if not child:
            break
        children.append(_name(child))
    return "\n".join([
        f"windows: {platform.version()}", f"embedded: {embedded}", f"dpi: {GetDpi(host)}",
        f"taskbar: {t.left},{t.top},{t.right},{t.bottom}", f"player: {r.left},{r.top},{r.right},{r.bottom}",
        f"visible: {bool(IsWindowVisible(hwnd))}", f"window at player centre: {_name(top)} (ours: {top == hwnd})",
        f"taskbar children, front first: {children}"])


# ---------- per-pixel transparency ----------
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


def _gdi(name, restype, *argtypes):
    f = getattr(gdi32, name)
    f.restype, f.argtypes = restype, list(argtypes)
    return f


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
                ("bmiColors", wintypes.DWORD * 3)]


class _Blend(ctypes.Structure):
    _fields_ = [("BlendOp", wintypes.BYTE), ("BlendFlags", wintypes.BYTE),
                ("SourceConstantAlpha", wintypes.BYTE), ("AlphaFormat", wintypes.BYTE)]


GetDC = _fn("GetDC", wintypes.HDC, H)
ReleaseDC = _fn("ReleaseDC", I, H, wintypes.HDC)
UpdateLayeredWindow = _fn("UpdateLayeredWindow", B, H, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p,
                          wintypes.HDC, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
CreateDC = _gdi("CreateCompatibleDC", wintypes.HDC, wintypes.HDC)
CreateDIB = _gdi("CreateDIBSection", wintypes.HBITMAP, wintypes.HDC, ctypes.c_void_p, U,
                 ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD)
Select = _gdi("SelectObject", wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
DeleteObject = _gdi("DeleteObject", B, wintypes.HGDIOBJ)
DeleteDC = _gdi("DeleteDC", B, wintypes.HDC)


def paint(hwnd, pixels, width, height):
    """Show premultiplied BGRA `pixels` as the window's contents. Returns True on success."""
    screen = GetDC(None)
    memory = CreateDC(screen)
    info = _BitmapInfo(biSize=40, biWidth=width, biHeight=-height, biPlanes=1, biBitCount=32)
    bits = ctypes.c_void_p()
    bitmap = CreateDIB(memory, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
    ok = False
    if bitmap:
        ctypes.memmove(bits, pixels, width * height * 4)
        old = Select(memory, bitmap)
        size, origin = wintypes.SIZE(width, height), wintypes.POINT(0, 0)
        blend = _Blend(0, 0, 255, 1)  # source-over, using each pixel's alpha
        ok = bool(UpdateLayeredWindow(hwnd, None, None, ctypes.byref(size), memory,
                                      ctypes.byref(origin), 0, ctypes.byref(blend), 2))
        Select(memory, old)
        DeleteObject(bitmap)
    DeleteDC(memory)
    ReleaseDC(None, screen)
    return ok


def make_opaque(hwnd):
    """Fallback to the plain solid window if per-pixel painting is refused."""
    ex = GetLong(hwnd, GWL_EXSTYLE)
    SetLong(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
    SetLong(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
    SetAlpha(hwnd, 0, 255, 2)
