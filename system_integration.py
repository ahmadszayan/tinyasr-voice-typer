"""Cross-platform OS reliability utilities for Windows and Linux:
  1. SingleInstanceGuard   — Windows CreateMutexW / Linux fcntl.flock
  2. SystemEventMonitor    — Sleep/Lock-Unlock hotkey recovery & Display-change recovery
  3. AudioDucker           — Auto-lower background media volume during dictation & restore
  4. clamp_window_to_monitors — Multi-monitor unplug recovery for the floating capsule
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
from typing import Callable, Optional, Sequence, Tuple

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_MACOS = sys.platform == "darwin"

Rect = Tuple[int, int, int, int]  # (left, top, right, bottom)


# ---------------------------------------------------------------------------
# 1. Single-Instance Guard (Windows Mutex + Linux flock)
# ---------------------------------------------------------------------------

class SingleInstanceGuard:
    """Ensures only one instance of TinyASR Voice Typer runs at a time."""

    def __init__(self, app_id: str = "TinyASRVoiceTyper_SingleInstance_v1") -> None:
        self.app_id = app_id
        self._win_handle = None
        self._lock_file = None
        self._acquired = False

    def acquire(self) -> bool:
        """Return True if this process owns the single-instance lock, False if already running."""
        if self._acquired:
            return True
        if IS_WINDOWS:
            return self._acquire_windows()
        return self._acquire_posix()

    def _acquire_windows(self) -> bool:
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            handle = kernel32.CreateMutexW(None, True, f"Global\\{self.app_id}")
            if not handle:
                return True  # fail-open if OS refuses mutex creation
            err = kernel32.GetLastError()
            ERROR_ALREADY_EXISTS = 183
            if err == ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(handle)
                self._notify_existing_windows_instance()
                return False
            self._win_handle = handle
            self._acquired = True
            return True
        except Exception:
            return True

    def _notify_existing_windows_instance(self) -> None:
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "TinyASR Voice Typer")
            if hwnd:
                SW_SHOWNOACTIVATE = 4
                user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        except Exception:
            pass

    def _acquire_posix(self) -> bool:
        try:
            import fcntl

            runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
            uid = os.getuid() if hasattr(os, "getuid") else 0
            lock_path = Path(runtime_dir) / f"{self.app_id.lower()}_{uid}.lock"
            fh = open(lock_path, "w", encoding="utf-8")
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fh.close()
                return False
            fh.write(str(os.getpid()))
            fh.flush()
            self._lock_file = fh
            self._acquired = True
            return True
        except Exception:
            return True

    def release(self) -> None:
        if not self._acquired:
            return
        if IS_WINDOWS and self._win_handle:
            try:
                ctypes.windll.kernel32.ReleaseMutex(self._win_handle)
                ctypes.windll.kernel32.CloseHandle(self._win_handle)
            except Exception:
                pass
            self._win_handle = None
        if self._lock_file is not None:
            try:
                import fcntl

                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
                self._lock_file.close()
            except Exception:
                pass
            self._lock_file = None
        self._acquired = False


# ---------------------------------------------------------------------------
# 2. Multi-Monitor Unplug Recovery
# ---------------------------------------------------------------------------

def clamp_window_to_monitors(
    x: int,
    y: int,
    width: int,
    height: int,
    monitors: Sequence[Rect],
    primary: Optional[Rect] = None,
    min_visible_px: int = 40,
) -> Tuple[int, int, bool]:
    """Ensure the floating capsule remains visible after a monitor is unplugged or resized.

    Returns `(new_x, new_y, was_recovered)`.
    """
    if not monitors:
        return x, y, False

    primary_rect = primary or monitors[0]
    win_right = x + width
    win_bottom = y + height

    for left, top, right, bottom in monitors:
        overlap_x = min(win_right, right) - max(x, left)
        overlap_y = min(win_bottom, bottom) - max(y, top)
        if overlap_x >= min_visible_px and overlap_y >= min_visible_px:
            # Clamp slightly if partially overhanging edges
            clamped_x = max(left + 8, min(x, right - width - 8))
            clamped_y = max(top + 8, min(y, bottom - height - 8))
            return clamped_x, clamped_y, (clamped_x != x or clamped_y != y)

    # Window is completely off-screen (monitor unplugged) -> center near bottom of primary
    pl, pt, pr, pb = primary_rect
    new_x = pl + max(16, (pr - pl - width) // 2)
    new_y = max(pt + 16, pb - height - 64)
    return new_x, new_y, True


def get_system_monitors(fallback_w: int = 1920, fallback_h: int = 1080) -> Tuple[list[Rect], Rect]:
    """Enumerate active display work areas on Windows or Linux."""
    if IS_WINDOWS:
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            monitors: list[Rect] = []
            primary: Optional[Rect] = None

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", wintypes.LONG),
                    ("top", wintypes.LONG),
                    ("right", wintypes.LONG),
                    ("bottom", wintypes.LONG),
                ]

            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", RECT),
                    ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            MONITORENUMPROC = ctypes.WINFUNCTYPE(
                wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM
            )

            def _cb(hmon, hdc, lprect, lparam):
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    rc = (mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom)
                    monitors.append(rc)
                    if mi.dwFlags & 1:  # MONITORINFOF_PRIMARY
                        nonlocal primary
                        primary = rc
                return True

            user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
            if monitors:
                return monitors, primary or monitors[0]
        except Exception:
            pass
    elif IS_LINUX and shutil.which("xrandr"):
        try:
            out = subprocess.check_output(["xrandr", "--query"], text=True, timeout=1.5)
            monitors = []
            primary = None
            import re

            for line in out.splitlines():
                if " connected" in line:
                    m = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", line)
                    if m:
                        w, h, ox, oy = map(int, m.groups())
                        rc = (ox, oy, ox + w, oy + h)
                        monitors.append(rc)
                        if " primary " in line:
                            primary = rc
            if monitors:
                return monitors, primary or monitors[0]
        except Exception:
            pass

    default_rect = (0, 0, fallback_w, fallback_h)
    return [default_rect], default_rect


# ---------------------------------------------------------------------------
# 3. Sleep / Lock-Unlock & Display-Change Recovery Monitor
# ---------------------------------------------------------------------------

class SystemEventMonitor:
    """Watches for Sleep/Wake, Lock/Unlock, and Monitor topology changes.

    - Triggers `on_session_resume()` so global hotkeys & audio streams are safely re-registered.
    - Triggers `on_display_change()` so an off-screen capsule snaps back to an active monitor.
    """

    def __init__(
        self,
        on_session_resume: Optional[Callable[[str], None]] = None,
        on_display_change: Optional[Callable[[], None]] = None,
        poll_interval_s: float = 2.0,
    ) -> None:
        self.on_session_resume = on_session_resume
        self.on_display_change = on_display_change
        self.poll_interval_s = max(0.5, poll_interval_s)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_monitors: Optional[list[Rect]] = None
        self._was_locked = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="SystemEventMonitor")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _is_windows_workstation_locked(self) -> bool:
        if not IS_WINDOWS:
            return False
        try:
            user32 = ctypes.windll.user32
            hdesk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
            if not hdesk:
                return True
            user32.CloseDesktop(hdesk)
            return False
        except Exception:
            return False

    def _run_loop(self) -> None:
        last_wall = time.time()
        last_mono = time.monotonic()
        self._last_monitors, _ = get_system_monitors()

        while not self._stop_event.wait(self.poll_interval_s):
            now_wall = time.time()
            now_mono = time.monotonic()
            wall_delta = now_wall - last_wall
            mono_delta = now_mono - last_mono
            last_wall, last_mono = now_wall, now_mono

            # 1. Detect Sleep / Hibernate resume (wall clock jumped significantly ahead of poll interval)
            if (wall_delta - mono_delta) > 5.0 or mono_delta > (self.poll_interval_s * 4.0):
                if self.on_session_resume:
                    try:
                        self.on_session_resume("sleep_wake")
                    except Exception:
                        pass

            # 2. Detect Windows Lock -> Unlock transition
            if IS_WINDOWS:
                locked = self._is_windows_workstation_locked()
                if self._was_locked and not locked:
                    if self.on_session_resume:
                        try:
                            self.on_session_resume("session_unlock")
                        except Exception:
                            pass
                self._was_locked = locked

            # 3. Detect Monitor Unplug / Topology change
            try:
                monitors, _ = get_system_monitors()
                if self._last_monitors is not None and monitors != self._last_monitors:
                    self._last_monitors = monitors
                    if self.on_display_change:
                        self.on_display_change()
                else:
                    self._last_monitors = monitors
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 4. Auto Audio Ducking (Windows Core Audio + Linux PipeWire / PulseAudio)
# ---------------------------------------------------------------------------

class AudioDucker:
    """Temporarily lowers background media volume during voice dictation and restores it on stop."""

    def __init__(self, target_level: float = 0.20, enabled: bool = True) -> None:
        self.target_level = max(0.05, min(0.80, float(target_level)))
        self.enabled = enabled
        self._is_ducked = False
        self._saved_win_sessions: list[tuple] = []
        self._saved_linux_backend: Optional[str] = None
        self._saved_linux_volume: Optional[str] = None
        self._lock = threading.Lock()

    @property
    def is_ducked(self) -> bool:
        return self._is_ducked

    def duck(self) -> bool:
        with self._lock:
            if not self.enabled or self._is_ducked:
                return False
            ok = self._duck_windows() if IS_WINDOWS else (self._duck_linux() if IS_LINUX else (self._duck_macos() if IS_MACOS else False))
            if ok:
                self._is_ducked = True
            return ok

    def restore(self) -> bool:
        with self._lock:
            if not self._is_ducked:
                return False
            ok = self._restore_windows() if IS_WINDOWS else (self._restore_linux() if IS_LINUX else (self._restore_macos() if IS_MACOS else False))
            self._is_ducked = False
            return ok

    def _duck_windows(self) -> bool:
        try:
            from pycaw.pycaw import AudioUtilities  # type: ignore

            my_pid = os.getpid()
            self._saved_win_sessions.clear()
            sessions = AudioUtilities.GetAllSessions()
            for session in sessions:
                if not session.Process or session.Process.pid == my_pid:
                    continue
                vol = session.SimpleAudioVolume
                if vol is None:
                    continue
                current = float(vol.GetMasterVolume())
                if current > self.target_level:
                    self._saved_win_sessions.append((vol, current))
                    vol.SetMasterVolume(self.target_level, None)
            return len(self._saved_win_sessions) > 0
        except Exception:
            return False

    def _restore_windows(self) -> bool:
        restored = False
        for vol, orig in self._saved_win_sessions:
            try:
                vol.SetMasterVolume(orig, None)
                restored = True
            except Exception:
                pass
        self._saved_win_sessions.clear()
        return restored

    def _duck_linux(self) -> bool:
        # Prefer PipeWire (wpctl), fall back to PulseAudio (pactl)
        if shutil.which("wpctl"):
            try:
                out = subprocess.check_output(
                    ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], text=True, timeout=1.0
                ).strip()
                # Format: "Volume: 0.75" or "Volume: 0.75 [MUTED]"
                parts = out.split()
                if len(parts) >= 2:
                    cur = float(parts[1])
                    if cur > self.target_level:
                        self._saved_linux_backend = "wpctl"
                        self._saved_linux_volume = f"{cur:.2f}"
                        subprocess.run(
                            ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{self.target_level:.2f}"],
                            check=False,
                            timeout=1.0,
                        )
                        return True
            except Exception:
                pass

        if shutil.which("pactl"):
            try:
                import re

                out = subprocess.check_output(
                    ["pactl", "get-sink-volume", "@DEFAULT_SINK@"], text=True, timeout=1.0
                )
                m = re.search(r"(\d+)%", out)
                if m:
                    cur_pct = int(m.group(1))
                    target_pct = int(round(self.target_level * 100))
                    if cur_pct > target_pct:
                        self._saved_linux_backend = "pactl"
                        self._saved_linux_volume = f"{cur_pct}%"
                        subprocess.run(
                            ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{target_pct}%"],
                            check=False,
                            timeout=1.0,
                        )
                        return True
            except Exception:
                pass
        return False

    def _restore_linux(self) -> bool:
        if not self._saved_linux_backend or not self._saved_linux_volume:
            return False
        try:
            if self._saved_linux_backend == "wpctl":
                subprocess.run(
                    ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", self._saved_linux_volume],
                    check=False,
                    timeout=1.0,
                )
            elif self._saved_linux_backend == "pactl":
                subprocess.run(
                    ["pactl", "set-sink-volume", "@DEFAULT_SINK@", self._saved_linux_volume],
                    check=False,
                    timeout=1.0,
                )
            return True
        except Exception:
            return False
        finally:
            self._saved_linux_backend = None
            self._saved_linux_volume = None

    def _duck_macos(self) -> bool:
        if not shutil.which("osascript"):
            return False
        try:
            out = subprocess.check_output(
                ["osascript", "-e", "output volume of (get volume settings)"], text=True, timeout=1.0
            ).strip()
            cur = int(out)
            target = int(round(self.target_level * 100))
            if cur > target:
                self._saved_linux_volume = str(cur)
                subprocess.run(["osascript", "-e", f"set volume output volume {target}"], check=False, timeout=1.0)
                return True
        except Exception:
            pass
        return False

    def _restore_macos(self) -> bool:
        if not self._saved_linux_volume or not shutil.which("osascript"):
            return False
        try:
            subprocess.run(
                ["osascript", "-e", f"set volume output volume {self._saved_linux_volume}"],
                check=False,
                timeout=1.0,
            )
            return True
        except Exception:
            return False
        finally:
            self._saved_linux_volume = None
