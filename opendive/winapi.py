"""Thin ctypes wrappers around the Win32 calls OpenDive needs.

Every mouse/keyboard event goes through SendInput, so Windows marks it as
"injected". The input guard relies on that flag to tell the agent's input
apart from the user's physical mouse and keyboard.
"""
from __future__ import annotations

import ctypes
import os
import re
import time
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t

# --------------------------------------------------------------------------
# SendInput structures
# --------------------------------------------------------------------------
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.VkKeyScanW.argtypes = (wintypes.WCHAR,)
user32.VkKeyScanW.restype = ctypes.c_short
user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)

# Window functions: declare HWND types so 64-bit handles are not truncated.
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsWindow.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.BringWindowToTop.argtypes = (wintypes.HWND,)
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongPtrW.restype = LONG_PTR
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, LONG_PTR)
user32.SetWindowLongPtrW.restype = LONG_PTR
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
dwmapi.DwmGetWindowAttribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)


class InputBlocked(RuntimeError):
    """SendInput was rejected, usually because the target runs elevated (UIPI)."""


def _send(inputs: list[INPUT]) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise InputBlocked(
            "Windows girdiyi reddetti (hedef pencere yönetici yetkisiyle çalışıyor olabilir). "
            f"SendInput error {ctypes.get_last_error()}")


# --------------------------------------------------------------------------
# Screen geometry
# --------------------------------------------------------------------------
def virtual_screen() -> tuple[int, int, int, int]:
    """(left, top, width, height) of the whole multi-monitor desktop."""
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


def primary_screen() -> tuple[int, int]:
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# --------------------------------------------------------------------------
# Mouse
# --------------------------------------------------------------------------
def cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _mouse(flags: int, x: float | None = None, y: float | None = None, data: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    if x is not None and y is not None:
        vx, vy, vw, vh = virtual_screen()
        inp.mi.dx = int(round((x - vx) * 65535 / max(vw - 1, 1)))
        inp.mi.dy = int(round((y - vy) * 65535 / max(vh - 1, 1)))
        inp.mi.dwFlags |= MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    return inp


def move_mouse(x: int, y: int, duration: float = 0.15) -> None:
    """Glide the cursor to (x, y) so the user can follow what the agent does."""
    sx, sy = cursor_pos()
    steps = max(1, int(duration / 0.012))
    for i in range(1, steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)  # smoothstep easing
        _send([_mouse(0, sx + (x - sx) * t, sy + (y - sy) * t)])
        if steps > 1:
            time.sleep(duration / steps)


_BUTTONS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def click(x: int, y: int, button: str = "left", double: bool = False, duration: float = 0.15) -> None:
    move_mouse(x, y, duration)
    down, up = _BUTTONS[button]
    for i in range(2 if double else 1):
        _send([_mouse(down), _mouse(up)])
        if double and i == 0:
            time.sleep(0.05)


def scroll(clicks: int, horizontal: bool = False) -> None:
    """Positive clicks scroll up (or right when horizontal)."""
    flag = MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL
    _send([_mouse(flag, data=clicks * 120)])


# --------------------------------------------------------------------------
# Keyboard
# --------------------------------------------------------------------------
VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "menu": 0x12, "pause": 0x13,
    "capslock": 0x14, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21,
    "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C,
    "insert": 0x2D, "ins": 0x2D, "delete": 0x2E, "del": 0x2E, "win": 0x5B,
    "windows": 0x5B, "meta": 0x5B, "cmd": 0x5B, "apps": 0x5D, "contextmenu": 0x5D,
    "plus": 0xBB, "minus": 0xBD, "comma": 0xBC, "period": 0xBE,
}
_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D}


def _key(vk: int, up: bool = False) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
    return inp


def _unicode(code_unit: int, up: bool = False) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(0, code_unit, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, 0)
    return inp


def parse_vk(name: str) -> int:
    n = name.strip().lower()
    if n in VK:
        return VK[n]
    m = re.fullmatch(r"f(\d{1,2})", n)
    if m and 1 <= int(m.group(1)) <= 24:
        return 0x70 + int(m.group(1)) - 1
    if len(n) == 1:
        if n.isascii() and n.isalnum():
            return ord(n.upper())
        res = user32.VkKeyScanW(n)
        if res != -1:
            return res & 0xFF
    raise ValueError(f"Bilinmeyen tuş: {name!r}")


def normalize_combo(combo: str) -> str:
    return "+".join(p.strip().lower() for p in combo.split("+") if p.strip())


def press_combo(combo: str) -> None:
    """Press a key combination such as 'ctrl+s', 'alt+f4' or 'enter'."""
    parts = [p for p in normalize_combo(combo).split("+") if p]
    if not parts:
        raise ValueError("Boş tuş kombinasyonu")
    vks = [parse_vk(p) for p in parts]
    _send([_key(v) for v in vks] + [_key(v, up=True) for v in reversed(vks)])


def type_text(text: str, char_delay: float = 0.012) -> None:
    """Type arbitrary Unicode text (Turkish characters, emoji) via KEYEVENTF_UNICODE."""
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            press_combo("enter")
        elif ch == "\t":
            press_combo("tab")
        else:
            raw = ch.encode("utf-16-le")
            seq: list[INPUT] = []
            for i in range(0, len(raw), 2):
                unit = int.from_bytes(raw[i:i + 2], "little")
                seq += [_unicode(unit), _unicode(unit, up=True)]
            _send(seq)
        if char_delay:
            time.sleep(char_delay)


# --------------------------------------------------------------------------
# Clipboard (text only): pasting is far more reliable than typing long text
# --------------------------------------------------------------------------
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
user32.OpenClipboard.argtypes = (wintypes.HWND,)
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)


def _open_clipboard() -> bool:
    for _ in range(10):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def get_clipboard_text() -> str | None:
    if not _open_clipboard():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(ptr) if ptr else None
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        ptr = kernel32.GlobalLock(handle)
        ctypes.memmove(ptr, data, size)
        kernel32.GlobalUnlock(handle)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        user32.CloseClipboard()


def paste_text(text: str) -> bool:
    """Paste via Ctrl+V, then put the user's previous clipboard text back."""
    previous = get_clipboard_text()
    if not set_clipboard_text(text):
        return False
    press_combo("ctrl+v")
    time.sleep(0.25)  # the target reads the clipboard asynchronously
    if previous is not None:
        set_clipboard_text(previous)
    return True


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------
GW_OWNER = 4
GA_ROOT = 2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
DWMWA_CLOAKED = 14
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


@dataclass
class WinInfo:
    hwnd: int
    title: str
    pid: int
    process: str
    class_name: str
    minimized: bool
    rect: tuple[int, int, int, int]


_proc_cache: dict[int, str] = {}


def window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def process_name(pid: int) -> str:
    if pid in _proc_cache:
        return _proc_cache[pid]
    name = "?"
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if handle:
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                name = os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(handle)
    _proc_cache[pid] = name
    return name


def is_cloaked(hwnd: int) -> bool:
    val = wintypes.DWORD()
    res = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return res == 0 and val.value != 0


def info(hwnd: int) -> WinInfo:
    pid = window_pid(hwnd)
    return WinInfo(hwnd=hwnd, title=window_title(hwnd), pid=pid, process=process_name(pid),
                   class_name=class_name(hwnd), minimized=bool(user32.IsIconic(hwnd)),
                   rect=window_rect(hwnd))


def enum_windows() -> list[int]:
    """All top-level windows, top of the z-order first."""
    out: list[int] = []

    def cb(hwnd, _lparam):
        out.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def list_app_windows(exclude_pid: int | None = None) -> list[WinInfo]:
    """Windows a user could Alt+Tab to, z-order first."""
    result = []
    for hwnd in enum_windows():
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
            continue
        if user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            continue
        if is_cloaked(hwnd) or not window_title(hwnd):
            continue
        if class_name(hwnd) in SHELL_CLASSES:
            continue
        pid = window_pid(hwnd)
        if pid == exclude_pid:
            continue
        result.append(info(hwnd))
    return result


def list_popups(owner: WinInfo, limit: int = 3) -> list[WinInfo]:
    """Visible windows stacked above `owner` that belong to it: menus, flyouts, tooltips.

    Menus and XAML flyouts are separate top-level windows, so they are not inside
    the owner's UI Automation subtree.
    """
    popups = []
    for hwnd in enum_windows():
        if hwnd == owner.hwnd:
            break  # only windows above the owner in z-order
        if not user32.IsWindowVisible(hwnd) or is_cloaked(hwnd):
            continue
        cls = class_name(hwnd)
        if cls in SHELL_CLASSES:
            continue
        l, t, r, b = window_rect(hwnd)
        if r - l < 8 or b - t < 8:
            continue
        if window_pid(hwnd) == owner.pid or cls == "#32768":
            popups.append(info(hwnd))
            if len(popups) >= limit:
                break
    return popups


def foreground_window() -> int | None:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def activate(hwnd: int) -> bool:
    """Bring a window to the foreground, working around the foreground lock."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        time.sleep(0.15)
    if foreground_window() == hwnd:
        return True
    user32.SetForegroundWindow(hwnd)
    if foreground_window() != hwnd:
        fg = user32.GetForegroundWindow()
        fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        me = kernel32.GetCurrentThreadId()
        if fg_thread and fg_thread != me:
            user32.AttachThreadInput(me, fg_thread, True)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.AttachThreadInput(me, fg_thread, False)
    time.sleep(0.1)
    return foreground_window() == hwnd


def make_click_through(hwnd: int) -> None:
    """Overlay window: never takes focus, lets clicks fall through."""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                             ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)


def set_dpi_awareness() -> None:
    """Make UIA rectangles, SendInput and Tk all use physical pixels."""
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()
