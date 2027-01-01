"""Cross-platform Unicode text typing utilities (Windows + Linux X11/Wayland)
with UIPI elevation check, Keyboard Modifier Lock-Conflict Guard, foreground
process detection (for Per-App Auto Language), and Undo support.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_MACOS = sys.platform == "darwin"
IS_WAYLAND = IS_LINUX and bool(os.environ.get("WAYLAND_DISPLAY"))

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_V = 0x56
VK_Z = 0x5A
CF_UNICODETEXT = 13

MODIFIER_VKS = (VK_MENU, VK_SHIFT, VK_CONTROL, VK_LWIN, VK_RWIN)

if IS_WINDOWS:
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("ki", KEYBDINPUT),
            ("mi", MOUSEINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("u", _INPUT_UNION),
        ]

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _advapi32 = ctypes.windll.advapi32
    _send_input = _user32.SendInput
    _send_input.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _send_input.restype = wintypes.UINT
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = ctypes.c_void_p
    _user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD


def get_foreground_process_name() -> Optional[str]:
    """Return lowercase executable name of the active foreground window (Windows & Linux)."""
    if IS_WINDOWS:
        try:
            from ctypes import wintypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            hwnd = _user32.GetForegroundWindow()
            if not hwnd:
                return None
            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return None
            hproc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if not hproc:
                return None
            try:
                buf_size = wintypes.DWORD(260)
                buf = ctypes.create_unicode_buffer(260)
                if _kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_size)):
                    return Path(buf.value).name.lower()
            finally:
                _kernel32.CloseHandle(hproc)
        except Exception:
            return None
        return None

    if IS_LINUX:
        # X11 active window -> PID -> /proc/<pid>/comm
        if shutil.which("xdotool"):
            try:
                pid_str = subprocess.check_output(
                    ["xdotool", "getactivewindow", "getwindowpid"],
                    text=True,
                    stderr=subprocess.DEVNULL,
                    timeout=0.5,
                ).strip()
                if pid_str.isdigit():
                    comm = Path(f"/proc/{pid_str}/comm").read_text(encoding="utf-8").strip().lower()
                    if comm:
                        return comm
            except Exception:
                pass
        # Wayland compositors (Hyprland / Sway)
        if IS_WAYLAND and shutil.which("hyprctl"):
            try:
                import json

                out = subprocess.check_output(["hyprctl", "activewindow", "-j"], text=True, timeout=0.5)
                cls = json.loads(out).get("class", "").strip().lower()
                if cls:
                    return cls
            except Exception:
                pass

    if IS_MACOS and shutil.which("osascript"):
        try:
            out = subprocess.check_output(
                ["osascript", "-e", 'tell application "System Events" to get name of first application process whose frontmost is true'],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=0.5,
            ).strip().lower()
            if out:
                return out
        except Exception:
            pass
    return None


def is_process_elevated() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def is_foreground_window_elevated() -> bool:
    """Return True if the active Windows foreground app is elevated while we are not (UIPI block)."""
    if not IS_WINDOWS or is_process_elevated():
        return False
    try:
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        TOKEN_QUERY = 0x0008
        TokenElevation = 20

        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return False

        hproc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return _kernel32.GetLastError() == 5
        try:
            htok = ctypes.c_void_p()
            if not _advapi32.OpenProcessToken(hproc, TOKEN_QUERY, ctypes.byref(htok)):
                return _kernel32.GetLastError() == 5
            try:
                elev = wintypes.DWORD(0)
                ret_len = wintypes.DWORD(0)
                if _advapi32.GetTokenInformation(
                    htok, TokenElevation, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(ret_len)
                ):
                    return bool(elev.value)
            finally:
                _kernel32.CloseHandle(htok)
        finally:
            _kernel32.CloseHandle(hproc)
    except Exception:
        return False
    return False


def _make_vk_input(vk: int, key_up: bool = False) -> "INPUT":
    flags = KEYEVENTF_KEYUP if key_up else 0
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0),
    )


def _make_unicode_input(code_unit: int, key_up: bool = False) -> "INPUT":
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if key_up else 0)
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=flags, time=0, dwExtraInfo=0),
    )


def encode_utf16_units(text: str) -> list[int]:
    raw = text.encode("utf-16-le")
    return [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]


def wait_and_release_modifiers(max_wait_s: float = 0.25) -> list[int]:
    """Modifier Lock-Conflict Guard:
    Waits briefly for user-held Ctrl/Alt/Shift/Win keys to be released, then
    sends explicit KEYUP events for any still-stuck modifiers before typing.
    Returns list of VK codes that had to be forcefully released.
    """
    if not IS_WINDOWS:
        return []
    deadline = time.monotonic() + max(0.0, max_wait_s)
    while time.monotonic() < deadline:
        held = [vk for vk in MODIFIER_VKS if _user32.GetAsyncKeyState(vk) & 0x8000]
        if not held:
            return []
        time.sleep(0.015)

    stuck = [vk for vk in MODIFIER_VKS if _user32.GetAsyncKeyState(vk) & 0x8000]
    if stuck:
        events_list = [_make_vk_input(vk, True) for vk in stuck]
        arr = (INPUT * len(events_list))(*events_list)
        _send_input(len(events_list), arr, ctypes.sizeof(INPUT))
        time.sleep(0.025)
    return stuck


def _send_ctrl_combo(vk_key: int) -> None:
    wait_and_release_modifiers(0.20)
    events = (INPUT * 4)(
        _make_vk_input(VK_CONTROL, False),
        _make_vk_input(vk_key, False),
        _make_vk_input(vk_key, True),
        _make_vk_input(VK_CONTROL, True),
    )
    _send_input(4, events, ctypes.sizeof(INPUT))


def _send_unicode_text(text: str, chunk_size: int = 64) -> None:
    wait_and_release_modifiers(0.25)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    segments = normalized.split("\n")
    for seg_idx, segment in enumerate(segments):
        if segment:
            code_units = encode_utf16_units(segment)
            for start in range(0, len(code_units), chunk_size):
                batch = code_units[start : start + chunk_size]
                events = (INPUT * (len(batch) * 2))()
                idx = 0
                for cu in batch:
                    events[idx] = _make_unicode_input(cu, False)
                    events[idx + 1] = _make_unicode_input(cu, True)
                    idx += 2
                _send_input(len(events), events, ctypes.sizeof(INPUT))
                if start + chunk_size < len(code_units):
                    time.sleep(0.005)
        if seg_idx + 1 < len(segments):
            ret = (INPUT * 2)(
                _make_vk_input(VK_RETURN, False),
                _make_vk_input(VK_RETURN, True),
            )
            _send_input(2, ret, ctypes.sizeof(INPUT))


def _clipboard_has_text() -> bool:
    if not IS_WINDOWS:
        return True
    try:
        return bool(_user32.IsClipboardFormatAvailable(CF_UNICODETEXT))
    except Exception:
        return False


def _retry_clipboard_op(fn, *args, retries: int = 6, delay_s: float = 0.025):
    last_exc = None
    for _ in range(retries):
        try:
            return fn(*args)
        except Exception as exc:
            last_exc = exc
            time.sleep(delay_s)
    raise last_exc


# ---------------------------------------------------------------------------
# Linux X11 / Wayland Clipboard & Typing Helpers
# ---------------------------------------------------------------------------

def _linux_copy_clipboard(text: str) -> bool:
    if IS_WAYLAND and shutil.which("wl-copy"):
        try:
            subprocess.run(["wl-copy"], input=text, text=True, check=True, timeout=1.5)
            return True
        except Exception:
            pass
    if shutil.which("xclip"):
        try:
            subprocess.run(["xclip", "-selection", "clipboard"], input=text, text=True, check=True, timeout=1.5)
            return True
        except Exception:
            pass
    if shutil.which("xsel"):
        try:
            subprocess.run(["xsel", "--clipboard", "--input"], input=text, text=True, check=True, timeout=1.5)
            return True
        except Exception:
            pass
    try:
        import pyperclip

        pyperclip.copy(text)
        return True
    except Exception:
        return False


def _linux_read_clipboard() -> Optional[str]:
    if IS_WAYLAND and shutil.which("wl-paste"):
        try:
            return subprocess.check_output(["wl-paste", "--no-newline"], text=True, timeout=1.0)
        except Exception:
            pass
    if shutil.which("xclip"):
        try:
            return subprocess.check_output(["xclip", "-selection", "clipboard", "-o"], text=True, timeout=1.0)
        except Exception:
            pass
    return None


def _linux_send_paste() -> bool:
    if IS_WAYLAND and shutil.which("wtype"):
        try:
            subprocess.run(["wtype", "-M", "ctrl", "v", "-m", "ctrl"], check=True, timeout=1.5)
            return True
        except Exception:
            pass
    if shutil.which("xdotool"):
        try:
            # --clearmodifiers prevents Ctrl/Alt/Shift lock conflicts on Linux
            subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], check=True, timeout=1.5)
            return True
        except Exception:
            pass
    return False


def _linux_send_unicode(text: str) -> bool:
    if IS_WAYLAND and shutil.which("wtype"):
        try:
            subprocess.run(["wtype", "--", text], check=True, timeout=3.0)
            return True
        except Exception:
            pass
    if shutil.which("xdotool"):
        try:
            subprocess.run(["xdotool", "type", "--clearmodifiers", "--delay", "2", "--", text], check=True, timeout=5.0)
            return True
        except Exception:
            pass
    return False


def _linux_send_undo() -> bool:
    if IS_WAYLAND and shutil.which("wtype"):
        try:
            subprocess.run(["wtype", "-M", "ctrl", "z", "-m", "ctrl"], check=True, timeout=1.5)
            return True
        except Exception:
            pass
    if shutil.which("xdotool"):
        try:
            subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+z"], check=True, timeout=1.5)
            return True
        except Exception:
            pass
    return False



def _macos_copy_clipboard(text: str) -> bool:
    if shutil.which("pbcopy"):
        try:
            subprocess.run(["pbcopy"], input=text, text=True, check=True, timeout=1.5)
            return True
        except Exception:
            pass
    return False


def _macos_read_clipboard() -> Optional[str]:
    if shutil.which("pbpaste"):
        try:
            return subprocess.check_output(["pbpaste"], text=True, timeout=1.0)
        except Exception:
            pass
    return None


def _macos_send_cmd_key(key_char: str) -> bool:
    if shutil.which("osascript"):
        try:
            subprocess.run(
                ["osascript", "-e", f'tell application "System Events" to keystroke "{key_char}" using command down'],
                check=True,
                timeout=1.5,
            )
            return True
        except Exception:
            pass
    return False


class WindowsTyper:
    """Thread-safe cross-platform Unicode typer (Windows + Linux X11/Wayland)."""

    def __init__(
        self,
        mode: str = "clipboard",
        auto_space: bool = True,
        paste_wait_s: float = 0.25,
        on_uipi_warning: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.mode = mode
        self.auto_space = auto_space
        self.paste_wait_s = paste_wait_s
        self.on_uipi_warning = on_uipi_warning
        self._lock = threading.Lock()

    def format_text(self, text: str, auto_space: Optional[bool] = None) -> str:
        if not text:
            return ""
        if (self.auto_space if auto_space is None else auto_space) and not text.endswith((" ", "\n")):
            return text + " "
        return text

    def copy_only(self, text: str) -> bool:
        if IS_LINUX:
            return _linux_copy_clipboard(text)
        if IS_MACOS:
            return _macos_copy_clipboard(text)
        if not IS_WINDOWS:
            return True
        try:
            import pyperclip

            _retry_clipboard_op(pyperclip.copy, text, retries=4, delay_s=0.02)
            return True
        except Exception:
            return False

    def send_undo(self) -> bool:
        """Send Ctrl+Z to the active window for the 'undo last' voice command."""
        if IS_LINUX:
            with self._lock:
                return _linux_send_undo()
        if IS_MACOS:
            with self._lock:
                return _macos_send_cmd_key("z")
        if not IS_WINDOWS:
            return True
        if is_foreground_window_elevated():
            return False
        with self._lock:
            try:
                _send_ctrl_combo(VK_Z)
                return True
            except Exception:
                return False

    def type_text(self, text: str, auto_space: Optional[bool] = None) -> bool:
        payload = self.format_text(text, auto_space)
        if not payload:
            return False

        if IS_LINUX:
            with self._lock:
                if self.mode == "clipboard":
                    prev = _linux_read_clipboard()
                    if _linux_copy_clipboard(payload) and _linux_send_paste():
                        time.sleep(min(0.20, self.paste_wait_s))
                        if prev is not None:
                            _linux_copy_clipboard(prev)
                        return True
                return _linux_send_unicode(payload) or _linux_copy_clipboard(payload)
        if IS_MACOS:
            with self._lock:
                prev = _macos_read_clipboard()
                if _macos_copy_clipboard(payload) and _macos_send_cmd_key("v"):
                    time.sleep(min(0.20, self.paste_wait_s))
                    if prev is not None:
                        _macos_copy_clipboard(prev)
                    return True
                return _macos_copy_clipboard(payload)

        if not IS_WINDOWS:
            return True

        if is_foreground_window_elevated():
            self.copy_only(payload)
            if self.on_uipi_warning:
                self.on_uipi_warning("Admin window detected — copied to clipboard (press Ctrl+V).")
            return False

        with self._lock:
            if self.mode == "clipboard":
                try:
                    import pyperclip

                    had_text = _clipboard_has_text()
                    prev = _retry_clipboard_op(pyperclip.paste) if had_text else None
                    _retry_clipboard_op(pyperclip.copy, payload)
                    time.sleep(0.03)
                    _send_ctrl_combo(VK_V)
                    time.sleep(self.paste_wait_s)
                    if had_text and prev is not None:
                        try:
                            _retry_clipboard_op(pyperclip.copy, prev, retries=3, delay_s=0.02)
                        except Exception:
                            pass
                    return True
                except Exception:
                    pass
            _send_unicode_text(payload)
            return True
