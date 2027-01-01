"""TinyASR Voice Typer — Offline Focus-Safe Floating Dictation Capsule for Windows.

Open-source global edition (English default, 74 official TinyASR languages available):
  - Focus-safe always-on-top Studio Capsule (WS_EX_NOACTIVATE + High-DPI + Edge Snap)
  - Warm Persistent Rust Daemon (`WarmTinyASRDaemon`) for instant <20 ms start latency
  - 74 official Telegram TinyASR languages (download once into models/, remove any pack)
  - Dual customizable global hotkeys (Dictation + Switch Language) with live key recorder
  - Toggle & Push-to-Talk modes + Auto-Stop on Silence (Off / 2s / 3s / 5s)
  - Automation: Per-App Auto Language Switch, Custom Snippets, Voice Commands,
    Smart Auto-Formatting, and Optional Local Ollama LLM Polish
  - Microphone device selector + PortAudio sleep/wake recovery + Start/Stop chime
  - Recent Dictation History (last 10 clips) + Windows UIPI Admin-window fallback toast
  - Windows Startup (HKCU Run) & System Tray background execution
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import queue
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont

if sys.platform != "win32":
    try:  # Pillow loads this from C, so PyInstaller misses it unless it is named here.
        import PIL._tkinter_finder  # noqa: F401
    except ImportError:
        pass

from asr_engine import (
    DualLanguageOrchestrator,
    TinyASRStreamSession,
    WarmTinyASRDaemon,
    detect_backend,
    get_native_model,
    unload_native_models,
)
from settings_ui import SettingsUI
from ui_kit import mix, render_logo
from models_catalog import (
    PACK_BY_CODE,
    get_pack,
    is_pack_installed,
)
from startup_win import is_startup_enabled
from local_trainer import LocalTrainer
from memory_store import MemoryStore
from text_pipeline import process_dictated_text
from system_integration import (
    AudioDucker,
    SingleInstanceGuard,
    SystemEventMonitor,
    clamp_window_to_monitors,
    get_system_monitors,
)
from audio_dsp import BalancedNoiseFilter, PreRollBuffer, StreamResampler
from meeting_captions import MeetingCaptionSession, find_system_loopback_device
from portable_mode import ensure_portable_layout, resolve_runtime_paths
from stats_store import StatsStore
from voice_macros import VoiceMacroEngine
from voice_match import AppLauncher
from clipboard_ring import ClipboardRingStore
from hands_free import HandsFreeController
from theme_sync import resolve_synced_theme
from productivity_hub import (
    ChainedWorkflowEngine,
    DailyScratchpad,
    DictationHistoryStore,
    resolve_profile_for_app,
)
from spreadsheet_mode import execute_spreadsheet_actions, has_spreadsheet_commands, parse_spreadsheet_utterance
from voice_accessibility import (
    execute_cursor_edit,
    match_cursor_edit_command,
)
from developer_integrations import (
    LocalBridgeServer,
    PluginManager,
    VaultNoteSync,
    dispatch_local_webhook,
    match_cli_voice_command,
)
from quality_and_multilang import (
    AudioDeviceWatchdog,
    AudioHealthMonitor,
)
from privacy_and_polish import (
    CapsuleDisplayConfig,
    IncognitoController,
    ModelIdleUnloader,
    play_custom_cue,
)
from tinylid import TinyLIDDetector
from version import APP_VERSION, GITHUB_REPO
from typer_win import WindowsTyper, get_foreground_process_name

BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
IS_WINDOWS = sys.platform == "win32"

DEFAULT_CONFIG: dict[str, Any] = {
    "language": "en",
    "pinned_languages": ["en"],
    "dual_model_enabled": False,
    "secondary_language": "bn",
    "local_training_enabled": True,
    "save_training_audio": False,
    "community_consent_given": False,
    "auto_check_updates": True,
    "github_repo": GITHUB_REPO,
    "ui_language": "en",
    "theme": "graphite",
    "auto_sync_system_theme": False,
    "voice_macros_enabled": True,
    "hands_free_enabled": False,
    "hands_free_silence_s": 1.8,
    "hands_free_wake_word": False,
    "hands_free_speech_rms": 0.022,
    "tour_completed": False,
    "number_formatting": True,
    "voice_symbols_enabled": False,
    "profanity_masking": False,
    "long_form_rolling": False,
    "app_auto_profile": True,
    "incognito_mode": False,
    "capsule_mode": "pill",
    "capsule_size": "normal",
    "capsule_opacity": 0.96,
    "ram_idle_unload_min": 15,
    "sound_cue_volume": 0.35,
    "custom_cue_wav": "",
    "voice_cursor_edit": True,
    "cli_voice_commands": False,
    "local_bridge_enabled": True,
    "local_bridge_port": 18765,
    "local_webhook_url": "",
    "obsidian_vault_dir": "",
    "plugins_enabled": True,
    "audio_clip_warning": True,
    "auto_reconnect_mic": True,
    "spreadsheet_entry_mode": False,
    "workspace_profile": "Personal",
    "donate_patreon_url": "https://www.patreon.com/c/AhmadSZayan",
    "donate_solana_usdt_usdc": "5JDd65yG8raPRbSA6i6mv22oVxaMwNwZegfuRTcn3bDx",
    "donate_local_info": "USDT / USDC (Solana network only, min $1.00)",
    "hotkey": "Alt+V",
    "switch_lang_hotkey": "Alt+L",
    "dictation_mode": "toggle",       # "toggle" | "push_to_talk"
    "auto_stop_silence_s": 0,         # 0 (Off), 2, 3, 5
    "sound_cue": True,
    "mic_device": "default",
    "typing_mode": "clipboard",       # "clipboard" | "sendinput"
    "auto_space": True,
    "show_live_preview": True,
    "edge_snap": True,
    "voice_commands": True,
    "smart_auto_format": True,
    "ollama_enabled": False,
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "llama3.2:1b",
    "per_app_languages": {},
    "snippets": {},
    "launch_at_startup": False,
    "run_in_background": True,
    "backend": "auto",
    "sample_rate": 16000,
    "chunk_ms": 160,
    "models_dir": "models",
    "window_x": None,
    "window_y": None,
}

# ─────────────────────────────────────────────────────────────────────────────
# UI Strings (English-first global default, switchable to Bengali)
# ─────────────────────────────────────────────────────────────────────────────

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "app_name": "TinyASR",
        "listening": "Listening",
        "settings_title": "TinyASR Settings",
        "tab_home": "Home",
        "tab_tools": "Tools",
        "tab_rules": "Smart Rules",
        "tab_settings": "Settings",
        "tab_general": "General",
        "tab_voice": "Voice & Shortcuts",
        "tab_auto": "Automation",
        "tab_languages": "Languages",
        "tab_memory": "Memory & Train",
        "tab_dropzone": "Drop-Zone",
        "tab_history": "History",
        "sec_appearance": "Interface & Appearance",
        "lbl_ui_lang": "App language",
        "lbl_theme": "Theme",
        "theme_dark": "Graphite",
        "theme_light": "Porcelain",
        "sec_system": "Windows Integration",
        "lbl_startup": "Launch at Windows startup",
        "desc_startup": "Start silently in the taskbar tray when you sign in",
        "lbl_bg": "Run in background",
        "desc_bg": "Keep running in the taskbar tray when capsule is hidden",
        "lbl_edge_snap": "Magnetic screen edge snap",
        "sec_typing": "Text Injection",
        "lbl_typing_mode": "Typing method",
        "mode_clipboard": "Clipboard (Recommended)",
        "mode_sendinput": "Direct Unicode",
        "lbl_auto_space": "Add trailing space after phrases",
        "lbl_live_preview": "Show floating transcript preview",
        "sec_dictation": "Dictation Behavior",
        "lbl_dict_mode": "Trigger mode",
        "dict_toggle": "Toggle",
        "dict_ptt": "Push-to-Talk",
        "lbl_auto_stop": "Auto-stop on silence",
        "off": "Off",
        "lbl_sound_cue": "Subtle start / stop sound cue",
        "lbl_mic": "Microphone input",
        "mic_default": "System Default",
        "sec_shortcuts": "Global Shortcuts",
        "lbl_hk_dictate": "Start / Stop dictation",
        "lbl_hk_switch": "Switch active language",
        "hk_hint": "Click a shortcut button, then press your new key combination (e.g. Ctrl+Shift+Space).",
        "press_keys": "Press keys...",
        "sec_smart": "Smart Post-Processing",
        "lbl_voice_cmds": "Voice commands (new line, new paragraph, undo last)",
        "lbl_auto_fmt": "Smart auto-formatting & sentence capitalization",
        "lbl_ollama": "Local LLM polish via Ollama (100% offline)",
        "lbl_ollama_model": "Ollama model",
        "sec_per_app": "Per-App Auto Language Switch",
        "per_app_hint": "Auto-switch language based on focused app (e.g. whatsapp.exe -> bn, code.exe -> en).",
        "sec_snippets": "Custom Text Snippets & Word Corrections",
        "snippets_hint": "Replace spoken phrases automatically (e.g. next js -> Next.js).",
        "btn_add": "Add",
        "sec_lang_mgr": "Offline TinyASR Language Packs (74 Languages)",
        "lang_mgr_desc": "Downloaded once into models/ and cached permanently. Delete any inactive pack anytime.",
        "search_placeholder": "Search language (e.g. Bengali, Spanish, Japanese, ar)...",
        "status_active": "Active",
        "status_installed": "Installed",
        "btn_activate": "Use",
        "btn_download": "Download",
        "btn_downloading": "Downloading...",
        "btn_delete": "Remove",
        "btn_pin": "Pin",
        "btn_pinned": "Pinned",
        "sec_history": "Recent Dictation History",
        "history_desc": "Last 10 dictated clips from this session (stored in memory only).",
        "history_empty": "No dictation clips yet. Click the mic or press your hotkey to start.",
        "btn_copy": "Copy",
        "btn_clear": "Clear All",
        "tray_show": "Show Capsule",
        "tray_hide": "Hide Capsule",
        "tray_settings": "Settings",
        "tray_quit": "Quit TinyASR",
        "err_no_backend": "TinyASR engine missing. Run setup.bat or use Portable Release.",
        "err_no_model": "Model not downloaded. Open Settings -> Languages.",
        "toast_lang_switched": "Active language:",
        "toast_copied": "Copied to clipboard",
        "toast_undo": "Undid last dictation (Ctrl+Z)",
    },
    "bn": {
        "app_name": "TinyASR",
        "listening": "শুনছি",
        "settings_title": "TinyASR সেটিংস",
        "tab_home": "হোম",
        "tab_tools": "টুলস",
        "tab_rules": "স্মার্ট রুলস",
        "tab_settings": "সেটিংস",
        "tab_general": "সাধারণ",
        "tab_voice": "ভয়েস ও শর্টকাট",
        "tab_auto": "অটোমেশন",
        "tab_languages": "ভাষা ও মডেল",
        "tab_memory": "মেমোরি ও ট্রেনিং",
        "tab_history": "হিস্ট্রি",
        "sec_appearance": "ইন্টারফেস ও থিম",
        "lbl_ui_lang": "অ্যাপের ভাষা",
        "lbl_theme": "থিম",
        "theme_dark": "গ্রাফাইট",
        "theme_light": "পোরসেলিন",
        "sec_system": "উইন্ডোজ ইন্টিগ্রেশন",
        "lbl_startup": "উইন্ডোজ স্টার্টআপে চালু করুন",
        "desc_startup": "লগইনের সাথে সাথে টাস্কবার ট্রে-তে চালু হবে",
        "lbl_bg": "ব্যাকগ্রাউন্ডে চালু রাখুন",
        "desc_bg": "ক্যাপসুল বন্ধ করলে টাস্কবার ট্রে-তে চালু থাকবে",
        "lbl_edge_snap": "স্ক্রিন এজ ম্যাগনেটিক স্ন্যাপ",
        "sec_typing": "টাইপিং সেটিংস",
        "lbl_typing_mode": "টাইপিং পদ্ধতি",
        "mode_clipboard": "ক্লিপবোর্ড (প্রস্তাবিত)",
        "mode_sendinput": "ডাইরেক্ট ইউনিকোড",
        "lbl_auto_space": "বাক্যের শেষে অটো স্পেস যোগ করুন",
        "lbl_live_preview": "লাইভ ট্রান্সক্রিপ্ট প্রিভিউ দেখান",
        "sec_dictation": "ভয়েস ডিক্টেশন",
        "lbl_dict_mode": "ট্রিগার মোড",
        "dict_toggle": "টগল",
        "dict_ptt": "পুশ-টু-টক",
        "lbl_auto_stop": "নীরবতায় অটো-স্টপ",
        "off": "বন্ধ",
        "lbl_sound_cue": "শুরু ও বন্ধে মৃদু সাউন্ড কিউ",
        "lbl_mic": "মাইক্রোফোন ইনপুট",
        "mic_default": "সিস্টেম ডিফল্ট",
        "sec_shortcuts": "গ্লোবাল শর্টকাট",
        "lbl_hk_dictate": "ডিক্টেশন শুরু / বন্ধ",
        "lbl_hk_switch": "সক্রিয় ভাষা পরিবর্তন",
        "hk_hint": "বাটনে ক্লিক করে আপনার পছন্দের কি-কম্বিনেশন চাপুন (যেমন Ctrl+Shift+Space)।",
        "press_keys": "কি চাপুন...",
        "sec_smart": "স্মার্ট পোস্ট-প্রসেসিং",
        "lbl_voice_cmds": "ভয়েস কমান্ড (নতুন লাইন, নতুন প্যারাগ্রাফ, মুছে ফেলো)",
        "lbl_auto_fmt": "স্মার্ট অটো-ফরম্যাটিং ও ক্যাপিটালাইজেশন",
        "lbl_ollama": "লোকাল Ollama LLM পলিশ (১০০% অফলাইন)",
        "lbl_ollama_model": "Ollama মডেল",
        "sec_per_app": "অ্যাপ অনুযায়ী অটো ভাষা সুইচ",
        "per_app_hint": "অ্যাপ অনুযায়ী ভাষা ঠিক করুন (যেমন whatsapp.exe -> bn, code.exe -> en)।",
        "sec_snippets": "কাস্টম স্নিপেট ও শব্দ সংশোধন",
        "snippets_hint": "নির্দিষ্ট শব্দ বললে অটো রিপ্লেস হবে (যেমন next js -> Next.js)।",
        "btn_add": "যোগ করুন",
        "sec_lang_mgr": "অফলাইন TinyASR ভাষা প্যাক (৭৪টি ভাষা)",
        "lang_mgr_desc": "একবার ডাউনলোড করলে models/ ফোল্ডারে সেভ থাকবে। যেকোনো প্যাক মুছতে পারবেন।",
        "search_placeholder": "ভাষা খুঁজুন (যেমন Bengali, English, Arabic)...",
        "status_active": "সক্রিয়",
        "status_installed": "ইনস্টলড",
        "btn_activate": "ব্যবহার করুন",
        "btn_download": "ডাউনলোড",
        "btn_downloading": "ডাউনলোড হচ্ছে...",
        "btn_delete": "মুছুন",
        "btn_pin": "পিন",
        "btn_pinned": "পিন করা",
        "sec_history": "সাম্প্রতিক ডিক্টেশন হিস্ট্রি",
        "history_desc": "এই সেশনের সর্বশেষ ১০টি লেখা (শুধু মেমোরিতে সংরক্ষিত)।",
        "history_empty": "এখনো কোনো লেখা নেই। মাইকে ক্লিক করুন বা শর্টকাট চাপুন।",
        "btn_copy": "কপি",
        "btn_clear": "সব মুছুন",
        "tray_show": "ক্যাপসুল দেখান",
        "tray_hide": "ক্যাপসুল লুকান",
        "tray_settings": "সেটিংস",
        "tray_quit": "বন্ধ করুন",
        "err_no_backend": "TinyASR ইঞ্জিন পাওয়া যায়নি। আগে setup.bat রান করুন।",
        "err_no_model": "মডেল ডাউনলোড করা নেই। সেটিংস -> ভাষা ও মডেল থেকে ডাউনলোড করুন।",
        "toast_lang_switched": "সক্রিয় ভাষা:",
        "toast_copied": "ক্লিপবোর্ডে কপি হয়েছে",
        "toast_undo": "শেষ লেখা আনডু করা হয়েছে (Ctrl+Z)",
    },
}

THEMES: dict[str, dict[str, str]] = {
    "graphite": {
        "label": "Graphite",
        "key_bg": "#010102",
        "pill_top": "#262A33",
        "pill_bot": "#181A1F",
        "pill_border": "#353B48",
        "pill_border_rec": "#D96B52",
        "pill_spec": "#434A59",
        "fg": "#F1F3F6",
        "fg_muted": "#A0A7B4",
        "fg_subtle": "#7F8796",
        "accent": "#4A73C4",
        "accent_fg": "#FFFFFF",
        "accent_soft": "#252B38",
        "rec_ring": "#D96B52",
        "seg_bg": "#21252E",
        "win_bg": "#181A1F",
        "sidebar_bg": "#13151A",
        "card_bg": "#20232B",
        "card_border": "#2F3441",
        "input_bg": "#15171C",
        "btn_bg": "#2A2F3B",
        "danger": "#D96B52",
        "warn_bg": "#2B2219",
        "warn_fg": "#E8BE82",
    },
    "paper": {
        "label": "Warm Paper",
        "key_bg": "#FEFEFD",
        "pill_top": "#FFFFFF",
        "pill_bot": "#F4F1EA",
        "pill_border": "#DDD8CE",
        "pill_border_rec": "#C85A43",
        "pill_spec": "#FFFFFF",
        "fg": "#1F1E1C",
        "fg_muted": "#625E57",
        "fg_subtle": "#857F75",
        "accent": "#2B2A27",
        "accent_fg": "#FFFFFF",
        "accent_soft": "#DFD9CC",
        "rec_ring": "#C85A43",
        "seg_bg": "#EAE5DC",
        "win_bg": "#F5F3EE",
        "sidebar_bg": "#EFECE5",
        "card_bg": "#FFFFFF",
        "card_border": "#E3DED4",
        "input_bg": "#F6F4EF",
        "btn_bg": "#EBE7DF",
        "danger": "#C85A43",
        "warn_bg": "#FBF3E4",
        "warn_fg": "#8B5E2A",
    },
    "nordic": {
        "label": "Nordic Slate",
        "key_bg": "#010203",
        "pill_top": "#26303C",
        "pill_bot": "#1B222B",
        "pill_border": "#364352",
        "pill_border_rec": "#D07564",
        "pill_spec": "#435365",
        "fg": "#E6EDF5",
        "fg_muted": "#95A5B8",
        "fg_subtle": "#778A9E",
        "accent": "#4F6B88",
        "accent_fg": "#F5F8FC",
        "accent_soft": "#24303D",
        "rec_ring": "#D07564",
        "seg_bg": "#212A35",
        "win_bg": "#171D24",
        "sidebar_bg": "#13181F",
        "card_bg": "#1E2630",
        "card_border": "#2C3745",
        "input_bg": "#151B22",
        "btn_bg": "#28323F",
        "danger": "#D07564",
        "warn_bg": "#2B251C",
        "warn_fg": "#E0B982",
    },
    "sand": {
        "label": "Warm Sand",
        "key_bg": "#FDFCFA",
        "pill_top": "#F7F3EB",
        "pill_bot": "#EAE3D6",
        "pill_border": "#D4CBB9",
        "pill_border_rec": "#BA5B45",
        "pill_spec": "#FFFFFF",
        "fg": "#2B2620",
        "fg_muted": "#5F574D",
        "fg_subtle": "#857B6E",
        "accent": "#7A624E",
        "accent_fg": "#FFFFFF",
        "accent_soft": "#D3C8B5",
        "rec_ring": "#BA5B45",
        "seg_bg": "#E4DCCD",
        "win_bg": "#ECE6DA",
        "sidebar_bg": "#E4DCCD",
        "card_bg": "#F6F2E9",
        "card_border": "#D9D0C0",
        "input_bg": "#EFEAE0",
        "btn_bg": "#E2D9C9",
        "danger": "#BA5B45",
        "warn_bg": "#F7ECD8",
        "warn_fg": "#845828",
    },
    "midnight": {
        "label": "Ink",
        "key_bg": "#010101",
        "pill_top": "#181A1F",
        "pill_bot": "#0D0E12",
        "pill_border": "#262930",
        "pill_border_rec": "#D46A55",
        "pill_spec": "#30343D",
        "fg": "#F0F1F4",
        "fg_muted": "#8B909B",
        "fg_subtle": "#737882",
        "accent": "#D5D8DF",
        "accent_fg": "#121418",
        "accent_soft": "#191C22",
        "rec_ring": "#D46A55",
        "seg_bg": "#15171C",
        "win_bg": "#0B0C0E",
        "sidebar_bg": "#08090B",
        "card_bg": "#121418",
        "card_border": "#20232A",
        "input_bg": "#0D0E11",
        "btn_bg": "#1B1E24",
        "danger": "#D46A55",
        "warn_bg": "#211B13",
        "warn_fg": "#DFB274",
    },
}


for _theme in THEMES.values():
    _theme.setdefault("switch_on", _theme["accent"])
    _theme.setdefault("switch_knob", _theme["accent_fg"])

# ─────────────────────────────────────────────────────────────────────────────
# High-DPI & Multi-Monitor Edge Snap Helpers (Cross-Platform Testable)
# ─────────────────────────────────────────────────────────────────────────────

def enable_high_dpi() -> None:
    """Enable Windows Per-Monitor V2 DPI awareness before creating Tk windows."""
    if not IS_WINDOWS:
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def get_virtual_screen_bounds(fallback_w: int = 1920, fallback_h: int = 1080) -> tuple[int, int, int, int]:
    """Return (vx, vy, vw, vh) covering all connected monitors on Windows."""
    if not IS_WINDOWS:
        return (0, 0, fallback_w, fallback_h)
    try:
        user32 = ctypes.windll.user32
        vx = int(user32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
        vy = int(user32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
        vw = int(user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
        vh = int(user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
        if vw > 0 and vh > 0:
            return (vx, vy, vw, vh)
    except Exception:
        pass
    return (0, 0, fallback_w, fallback_h)


def snap_to_edges(
    x: int,
    y: int,
    win_w: int,
    win_h: int,
    bounds: tuple[int, int, int, int],
    margin: int = 12,
    threshold: int = 18,
    enabled: bool = True,
) -> tuple[int, int]:
    """Clamp window to multi-monitor bounds and magnetically snap near edges."""
    vx, vy, vw, vh = bounds
    min_x, max_x = vx + margin, vx + vw - win_w - margin
    min_y, max_y = vy + margin, vy + vh - win_h - margin
    nx = max(min_x, min(max_x, x))
    ny = max(min_y, min(max_y, y))
    if enabled:
        if abs(nx - min_x) <= threshold:
            nx = min_x
        elif abs(nx - max_x) <= threshold:
            nx = max_x
        if abs(ny - min_y) <= threshold:
            ny = min_y
        elif abs(ny - max_y) <= threshold:
            ny = max_y
    return nx, ny


# ─────────────────────────────────────────────────────────────────────────────
# Pure Helpers (Testable Cross-Platform)
# ─────────────────────────────────────────────────────────────────────────────

def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    if cfg.get("language") not in PACK_BY_CODE:
        cfg["language"] = "en"
    pinned = [c for c in cfg.get("pinned_languages", ["en"]) if c in PACK_BY_CODE]
    if not pinned:
        pinned = [cfg["language"]]
    if cfg["language"] not in pinned:
        pinned.append(cfg["language"])
    cfg["pinned_languages"] = pinned
    if cfg.get("ui_language") not in STRINGS:
        cfg["ui_language"] = "en"
    if cfg.get("theme") not in THEMES:
        cfg["theme"] = "graphite"
    if cfg.get("dictation_mode") not in ("toggle", "push_to_talk"):
        cfg["dictation_mode"] = "toggle"
    if not isinstance(cfg.get("per_app_languages"), dict):
        cfg["per_app_languages"] = {}
    if not isinstance(cfg.get("snippets"), dict):
        cfg["snippets"] = {}
    return cfg


def save_config(cfg: dict[str, Any], path: Path = CONFIG_PATH) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def resample_linear_int16(samples: np.ndarray, src_rate: int, dst_rate: int) -> bytes:
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return b""
    if src_rate != dst_rate and src_rate > 0 and dst_rate > 0:
        dst_len = max(1, int(round(arr.size * dst_rate / src_rate)))
        x_old = np.linspace(0.0, 1.0, arr.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, dst_len, endpoint=False)
        arr = np.interp(x_new, x_old, arr).astype(np.float32)
    clipped = np.clip(arr, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def render_capsule_pil(
    width: int,
    height: int,
    top_hex: str,
    bot_hex: str,
    border_hex: str,
    spec_hex: str,
    scale: int = 3,
) -> Image.Image:
    w, h = width * scale, height * scale
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    r1, g1, b1 = hex_to_rgb(top_hex)
    r2, g2, b2 = hex_to_rgb(bot_hex)
    grad = Image.new("RGBA", (w, h))
    gdraw = ImageDraw.Draw(grad)
    for y in range(h):
        t = y / max(1, h - 1)
        gdraw.line(
            [(0, y), (w, y)],
            fill=(int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t), 255),
        )
    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    rad = h // 2
    mdraw.rounded_rectangle([scale, scale, w - scale - 1, h - scale - 1], radius=rad, fill=255)
    img.paste(grad, (0, 0), mask)

    draw = ImageDraw.Draw(img)
    sr, sg, sb = hex_to_rgb(spec_hex)
    draw.rounded_rectangle(
        [scale * 2, scale * 2, w - scale * 2 - 1, h - scale * 2 - 1],
        radius=rad - scale,
        outline=(sr, sg, sb, 65),
        width=scale,
    )
    br, bg, bb = hex_to_rgb(border_hex)
    draw.rounded_rectangle(
        [scale, scale, w - scale - 1, h - scale - 1],
        radius=rad,
        outline=(br, bg, bb, 255),
        width=scale,
    )
    return img.resize((width, height), Image.Resampling.LANCZOS)


def render_capsule_shell(
    w: int, h: int, p: dict[str, str], box: dict[str, tuple[float, float, float]],
    lang_box: Optional[tuple[float, float, float, float]], recording: bool, hover: Optional[str], u: float,
) -> Image.Image:
    """Draw the capsule and all its icons at 4x, so edges stay smooth at every display scale."""
    S = 4
    img = render_capsule_pil(w * S, h * S, p["pill_top"], p["pill_bot"],
                             p["pill_border_rec"] if recording else p["pill_border"], p["pill_spec"], scale=1)
    d = ImageDraw.Draw(img)
    lw = lambda v: max(1, round(v * u * S))
    hi = mix(p["seg_bg"], p["fg"], 0.14)

    def disc(x: float, y: float, r: float, **kw: Any) -> None:
        d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], **kw)

    def line(pts: list[tuple[float, float]], color: str, width: float) -> None:
        d.line([(x * S, y * S) for x, y in pts], fill=color, width=lw(width))
        for x, y in (pts[0], pts[-1]):
            disc(x, y, width * u / 2, fill=color)

    x, y, r = box["mic"]
    fill, fg = (p["rec_ring"], "#FFFFFF") if recording else (p["accent"], p["accent_fg"])
    if hover == "mic":
        fill = mix(fill, fg, 0.16)
    disc(x, y, r, fill=fill)
    if recording:
        q = 4.4 * u
        d.rounded_rectangle([(x - q) * S, (y - q) * S, (x + q) * S, (y + q) * S], radius=1.8 * u * S, fill=fg)
    else:
        d.rounded_rectangle([(x - 2.8 * u) * S, (y - 8 * u) * S, (x + 2.8 * u) * S, (y + 2 * u) * S], radius=2.8 * u * S, fill=fg)
        d.arc([(x - 5.6 * u) * S, (y - 6 * u) * S, (x + 5.6 * u) * S, (y + 5 * u) * S], 10, 170, fill=fg, width=lw(1.5))
        line([(x, y + 5 * u), (x, y + 8 * u)], fg, 1.5)

    if lang_box and hover == "lang":
        x0, y0, x1, y1 = (v * S for v in lang_box)
        d.rounded_rectangle([x0, y0, x1, y1], radius=(y1 - y0) / 2, fill=hi)
    if "menu" in box:
        x, y, r = box["menu"]
        if hover == "menu":
            disc(x, y, r, fill=hi)
        for dx in (-4.6, 0, 4.6):
            disc(x + dx * u, y, 1.45 * u, fill=p["fg"] if hover == "menu" else p["fg_muted"])
    return img.resize((w, h), Image.Resampling.LANCZOS)


def render_tray_icon_pil(active: bool = False) -> Image.Image:
    return render_logo(64, "#D96B52", "#A84B36", cursor="#FFFFFF") if active else render_logo(64)


# ─────────────────────────────────────────────────────────────────────────────
# Hotkey Parsing & Key-Recorder Formatting
# ─────────────────────────────────────────────────────────────────────────────

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

SPECIAL_VKS: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "BACKSPACE": 0x08,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
}


def parse_hotkey(hotkey_str: str) -> tuple[int, int]:
    parts = [p.strip().upper() for p in hotkey_str.split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = 0
    for p in parts:
        if p in ("ALT", "MENU"):
            mods |= MOD_ALT
        elif p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif p in ("WIN", "SUPER", "META"):
            mods |= MOD_WIN
        elif p in SPECIAL_VKS:
            vk = SPECIAL_VKS[p]
        elif len(p) == 1 and ("A" <= p <= "Z" or "0" <= p <= "9"):
            vk = ord(p)
    if vk == 0:
        raise ValueError(f"Invalid hotkey: {hotkey_str!r}")
    return mods, vk


def format_tk_key_event(keysym: str, state: int) -> Optional[str]:
    ignore = {
        "Shift_L", "Shift_R", "Control_L", "Control_R",
        "Alt_L", "Alt_R", "Meta_L", "Meta_R", "Super_L", "Super_R",
        "Win_L", "Win_R", "Caps_Lock", "Num_Lock", "Escape",
    }
    if not keysym or keysym in ignore:
        return None
    mods: list[str] = []
    if state & 0x0004:
        mods.append("Ctrl")
    if state & 0x0001:
        mods.append("Shift")
    # On Windows 0x0008 is NumLock, so it may only mean Alt on X11.
    if state & 0x20000 or (not IS_WINDOWS and state & 0x0008):
        mods.append("Alt")
    key_upper = keysym.upper()
    if key_upper == "SPACE":
        key_name = "Space"
    elif key_upper in SPECIAL_VKS:
        key_name = key_upper if key_upper.startswith("F") else key_upper.title()
    elif len(key_upper) == 1 and ("A" <= key_upper <= "Z" or "0" <= key_upper <= "9"):
        key_name = key_upper
    else:
        return None
    if not mods and not key_upper.startswith("F"):
        return None
    return "+".join(mods + [key_name])


def synthesize_chime(start: bool = True, sr: int = 16000) -> np.ndarray:
    dur = 0.075
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    f0, f1 = (540.0, 720.0) if start else (660.0, 480.0)
    freqs = np.linspace(f0, f1, t.size, dtype=np.float32)
    phase = 2.0 * math.pi * np.cumsum(freqs) / sr
    env = np.hanning(t.size).astype(np.float32)
    return (0.11 * np.sin(phase) * env).astype(np.float32)


def play_sound_cue(start: bool = True, volume: float = 0.35, custom_wav: str = "") -> None:
    def _worker() -> None:
        try:
            import sounddevice as sd

            if custom_wav and play_custom_cue("start" if start else "stop", volume, custom_wav):
                return
            gain = max(0.0, min(1.0, volume)) / 0.35
            sd.play(np.clip(synthesize_chime(start=start) * gain, -1, 1), samplerate=16000, blocking=False)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


# ─────────────────────────────────────────────────────────────────────────────
# Windows Focus-Safe Overlay + Dual Global Hotkey Listener
# ─────────────────────────────────────────────────────────────────────────────

def apply_win32_noactivate(hwnd: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    try:
        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_TOPMOST = 0x00000008
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020
        HWND_TOPMOST = ctypes.c_void_p(-1)

        user32 = ctypes.windll.user32
        is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
        get_wl = user32.GetWindowLongPtrW if is_64 else user32.GetWindowLongW
        set_wl = user32.SetWindowLongPtrW if is_64 else user32.SetWindowLongW
        get_wl.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_wl.restype = ctypes.c_ssize_t
        set_wl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_wl.restype = ctypes.c_ssize_t

        style = get_wl(hwnd, GWL_EXSTYLE)
        style |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
        set_wl(hwnd, GWL_EXSTYLE, style)
        user32.SetWindowPos(
            ctypes.c_void_p(hwnd),
            HWND_TOPMOST,
            0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def paint_layered_window(hwnd: int, img: Image.Image, opacity: float) -> bool:
    """Show an RGBA image as the whole window with per-pixel transparency, so curved edges are smooth."""
    try:
        from ctypes import wintypes as wt

        class BitmapInfo(ctypes.Structure):
            _fields_ = [("size", wt.DWORD), ("w", wt.LONG), ("h", wt.LONG), ("planes", wt.WORD), ("bits", wt.WORD),
                        ("rest", wt.DWORD * 6)]

        class Blend(ctypes.Structure):
            _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]

        user32, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        P = ctypes.c_void_p
        user32.GetWindowLongW.argtypes = [P, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [P, ctypes.c_int, wt.LONG]
        user32.GetDC.argtypes, user32.GetDC.restype = [P], P
        user32.ReleaseDC.argtypes = [P, P]
        user32.UpdateLayeredWindow.argtypes = [P, P, P, P, P, P, wt.DWORD, P, wt.DWORD]
        gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [P], P
        gdi.CreateDIBSection.argtypes, gdi.CreateDIBSection.restype = [P, P, wt.UINT, P, P, wt.DWORD], P
        gdi.SelectObject.argtypes, gdi.SelectObject.restype = [P, P], P
        gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = [P]

        style = user32.GetWindowLongW(hwnd, -20)
        if not style & 0x80000:  # WS_EX_LAYERED
            user32.SetWindowLongW(hwnd, -20, style | 0x80000)
        w, h = img.size
        data = img.convert("RGBa").tobytes("raw", "BGRa")
        screen = user32.GetDC(None)
        mem = gdi.CreateCompatibleDC(screen)
        info, bits = BitmapInfo(40, w, -h, 1, 32), P()
        bmp = gdi.CreateDIBSection(mem, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        try:
            if not bmp:
                return False
            ctypes.memmove(bits, data, len(data))
            old = gdi.SelectObject(mem, bmp)
            size, src = wt.SIZE(w, h), wt.POINT(0, 0)
            blend = Blend(0, 0, round(255 * opacity), 1)
            ok = user32.UpdateLayeredWindow(hwnd, screen, None, ctypes.byref(size), mem, ctypes.byref(src), 0, ctypes.byref(blend), 2)
            gdi.SelectObject(mem, old)
            return bool(ok)
        finally:
            if bmp:
                gdi.DeleteObject(bmp)
            gdi.DeleteDC(mem)
            user32.ReleaseDC(None, screen)
    except Exception:
        return False


@lru_cache(maxsize=16)
def _capsule_font(px: int, bold: bool) -> Any:
    return ImageFont.truetype("seguisb.ttf" if bold else "segoeui.ttf", px)


def show_win32_noactivate(hwnd: int) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    try:
        ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 4)
    except Exception:
        pass


class Win32HotkeyListener:
    ID_DICTATE = 1001
    ID_SWITCH = 1002
    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012
    WM_APP_REBIND = 0x8001

    def __init__(
        self,
        dictate_hk: str,
        switch_hk: str,
        on_dictate_down: Callable[[int], None],
        on_switch_lang: Callable[[], None],
        on_conflict: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_conflict = on_conflict or (lambda hk: None)
        self._dictate_hk = dictate_hk
        self._switch_hk = switch_hk
        self._on_dictate_down = on_dictate_down
        self._on_switch_lang = on_switch_lang
        self._thread: Optional[threading.Thread] = None
        self._tid: Optional[int] = None
        self._dictate_vk: int = 0
        self._stop_flag = False
        self._lock = threading.Lock()

    def start(self) -> None:
        if not IS_WINDOWS:
            self._start_linux_hotkeys()
            return
        self._stop_flag = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()


    def _to_pynput_combo(self, hk: str) -> str:
        names = {"ctrl": "<ctrl>", "control": "<ctrl>", "alt": "<alt>", "shift": "<shift>", "win": "<cmd>",
                 "super": "<cmd>", "cmd": "<cmd>", "pageup": "<page_up>", "pagedown": "<page_down>"}
        parts = [p.strip().lower() for p in hk.split("+") if p.strip()]
        return "+".join(names.get(p) or (p if len(p) == 1 else f"<{p}>") for p in parts)

    def _start_linux_hotkeys(self) -> None:
        self._stop_linux_hotkeys()
        try:
            from pynput import keyboard  # type: ignore

            mapping: dict[str, Callable[[], None]] = {}
            if self._dictate_hk:
                mapping[self._to_pynput_combo(self._dictate_hk)] = lambda: self._on_dictate_down(0)
            if self._switch_hk:
                mapping[self._to_pynput_combo(self._switch_hk)] = lambda: self._on_switch_lang()
            if mapping:
                self._linux_listener = keyboard.GlobalHotKeys(mapping)
                self._linux_listener.daemon = True
                self._linux_listener.start()
        except Exception:
            self._linux_listener = None

    def _stop_linux_hotkeys(self) -> None:
        listener, self._linux_listener = getattr(self, "_linux_listener", None), None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

    def update_hotkeys(self, dictate_hk: str, switch_hk: str) -> None:
        with self._lock:
            self._dictate_hk = dictate_hk
            self._switch_hk = switch_hk
        if not IS_WINDOWS:
            self._start_linux_hotkeys()
            return
        if self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, self.WM_APP_REBIND, 0, 0)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop_flag = True
        self._stop_linux_hotkeys()
        if IS_WINDOWS and self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, self.WM_QUIT, 0, 0)
            except Exception:
                pass

    def _register_all(self, user32: Any) -> None:
        user32.UnregisterHotKey(None, self.ID_DICTATE)
        user32.UnregisterHotKey(None, self.ID_SWITCH)
        with self._lock:
            d_hk, s_hk = self._dictate_hk, self._switch_hk
        self._dictate_vk = 0
        for hk_id, hk in ((self.ID_DICTATE, d_hk), (self.ID_SWITCH, s_hk)):
            if not hk:
                continue
            try:
                mods, vk = parse_hotkey(hk)
            except ValueError:
                continue
            if hk_id == self.ID_DICTATE:
                self._dictate_vk = vk
            if not user32.RegisterHotKey(None, hk_id, mods, vk):
                self._on_conflict(hk)

    def _run(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        self._register_all(user32)

        msg = wintypes.MSG()
        try:
            while not self._stop_flag:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                if msg.message == self.WM_APP_REBIND:
                    self._register_all(user32)
                elif msg.message == self.WM_HOTKEY:
                    if msg.wParam == self.ID_DICTATE:
                        self._on_dictate_down(self._dictate_vk)
                    elif msg.wParam == self.ID_SWITCH:
                        self._on_switch_lang()
        finally:
            user32.UnregisterHotKey(None, self.ID_DICTATE)
            user32.UnregisterHotKey(None, self.ID_SWITCH)


def is_vk_pressed(vk: int) -> bool:
    if not IS_WINDOWS or vk <= 0:
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False


def list_input_microphones() -> list[str]:
    try:
        import sounddevice as sd

        names: list[str] = []
        seen: set[str] = set()
        for d in sd.query_devices():
            if d.get("max_input_channels", 0) > 0:
                name = str(d.get("name", "")).strip()
                if name and name not in seen:
                    seen.add(name)
                    names.append(name)
        return names
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
# Main Desktop Application
# ─────────────────────────────────────────────────────────────────────────────

class TinyASRCapsuleApp(SettingsUI):
    CAPSULE_W = 172
    CAPSULE_H = 42
    THEMES = THEMES
    list_microphones = staticmethod(list_input_microphones)
    format_key_event = staticmethod(format_tk_key_event)

    def __init__(self, start_minimized: bool = False, portable: bool = False) -> None:
        self.base_dir = BASE_DIR
        self.runtime_paths = resolve_runtime_paths(BASE_DIR, force_portable=portable)
        ensure_portable_layout(self.runtime_paths)
        self.stats = StatsStore(self.runtime_paths.user_data_dir)
        self.macros = VoiceMacroEngine(self.runtime_paths.user_data_dir)
        self.clipboard_ring = ClipboardRingStore(self.runtime_paths.user_data_dir)
        self.hands_free = HandsFreeController()
        self.workflows = ChainedWorkflowEngine(self.runtime_paths.user_data_dir, self.macros)
        self.app_launcher = AppLauncher()
        self.app_launcher.load_in_background()
        self.scratchpad = DailyScratchpad(self.runtime_paths.user_data_dir)
        self.history_store = DictationHistoryStore(self.runtime_paths.user_data_dir)
        self.incognito = IncognitoController(False)
        self.audio_health = AudioHealthMonitor()
        self.audio_watchdog = AudioDeviceWatchdog(timeout_s=4.5)
        self.plugins = PluginManager(BASE_DIR / 'plugins')
        self.plugins.load_all()
        self.vault_sync = VaultNoteSync(None)
        self.local_bridge: Optional[LocalBridgeServer] = None
        self._meeting_session: Optional[MeetingCaptionSession] = None
        self._meeting_mode = False
        self._meeting_device: Optional[int] = None
        enable_high_dpi()
        import tkinter as tk
        from PIL import ImageTk

        self.tk = tk
        self.ImageTk = ImageTk
        self.cfg = load_config(self.runtime_paths.config_path)
        if self.cfg.get("auto_sync_system_theme", False):
            self.cfg["theme"] = resolve_synced_theme(self.cfg.get("theme", "graphite"), True)
        self.hands_free.silence_pause_s = float(self.cfg.get("hands_free_silence_s", 1.8))
        self.hands_free.wake_word_enabled = bool(self.cfg.get("hands_free_wake_word", False))
        self.hands_free.speech_rms_threshold = float(self.cfg.get("hands_free_speech_rms", 0.022))
        self.models_dir = self.runtime_paths.models_dir if self.runtime_paths.portable else (BASE_DIR / self.cfg.get("models_dir", "models")).resolve()
        self.backend = detect_backend(self.cfg.get("backend", "auto"))

        if IS_WINDOWS:
            self.cfg["launch_at_startup"] = is_startup_enabled()

        self.memory = MemoryStore(self.runtime_paths.user_data_dir / "memory.json")
        self.trainer = LocalTrainer(self.runtime_paths.user_data_dir.parent, self.memory)
        self.idle_unloader = ModelIdleUnloader(
            idle_minutes=int(self.cfg.get("ram_idle_unload_min", 15)), unload_fn=unload_native_models)
        self.warm_daemon: Optional[WarmTinyASRDaemon] = (
            WarmTinyASRDaemon(self.models_dir) if self.backend == "rust" else None
        )
        self.dual_daemon: Optional[DualLanguageOrchestrator] = (
            DualLanguageOrchestrator(self.models_dir) if self.backend == "rust" else None
        )
        self.cli_session: Optional[TinyASRStreamSession] = None
        self._clip: Optional[dict[str, Any]] = None  # this dictation's sound and words, if training is on
        self._update_info: Any = None
        self._update_status: str = ""
        self.typer = WindowsTyper(
            mode=self.cfg["typing_mode"],
            auto_space=self.cfg["auto_space"],
            on_uipi_warning=lambda msg: self._ui_queue.put(("toast", msg, True)),
        )

        self._ui_queue: queue.Queue[tuple] = queue.Queue()
        self._recording = False
        self._ptt_vk = 0
        self._audio_stream: Any = None
        self._audio_rate = 16000
        self._rms_level = 0.0
        self._eq_bars = [0.15] * 9
        self._speech_detected = False
        self._last_voice_ts = 0.0
        self._session_id = 0
        self._feed_lock = threading.Lock()
        self._commit_queue: queue.Queue = queue.Queue()
        threading.Thread(target=self._commit_worker, daemon=True, name="CommitWorker").start()
        self._lid_state = "off"       # off | waiting | running | done
        self._lid_buf = bytearray()
        self._clip_warned = False
        self._monitor: Any = None     # hands-free listening stream
        self._hf_session = False
        self._hf_resume_at = 0.0
        self._downloading_codes: set[str] = set()
        self._visible = not start_minimized
        self._lang_search_query = ""
        self._lang_filter = "all"
        self._lang_gen = 0
        self._lang_after: Any = None
        self._lang_holder: Any = None
        self._hist_query = ""
        self._dl_labels: dict[str, Any] = {}
        self._dl_percent: dict[str, int] = {}
        self._subtab: dict[str, str] = {}
        self._scroll: Any = None
        self._page: Any = None
        self._toast_lbl: Any = None
        self._update_busy = False
        self._tx_status: Any = None
        self._tx: dict[str, Any] = {"busy": False, "status": "", "text": "", "result": None, "error": False}
        self._tucked_side: Optional[str] = None

        self._sync_bridge()

        # Root window (Studio Capsule)
        self.root = tk.Tk()
        self.root.title("TinyASR")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        # Real DPI scale: text already follows it, so every pixel size must too.
        self.ui_scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self._apply_theme_colors()
        self._size_capsule()

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        bounds = get_virtual_screen_bounds(sw, sh)
        x = self.cfg.get("window_x")
        y = self.cfg.get("window_y")
        if x is None or y is None:
            x = (sw - self.CAPSULE_W) // 2
            y = sh - self.CAPSULE_H - round(60 * self.ui_scale)
        x, y = snap_to_edges(
            int(x), int(y), self.CAPSULE_W, self.CAPSULE_H, bounds, enabled=bool(self.cfg.get("edge_snap", True))
        )
        self.root.geometry(f"{self.CAPSULE_W}x{self.CAPSULE_H}+{x}+{y}")

        self._layered = IS_WINDOWS  # smooth per-pixel edges; cleared if Windows refuses
        self.canvas = tk.Canvas(
            self.root,
            width=self.CAPSULE_W,
            height=self.CAPSULE_H,
            bg=self.palette["key_bg"],
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        if IS_WINDOWS:
            if not self._layered:
                self.root.wm_attributes("-transparentcolor", self.palette["key_bg"])

        self._drag_origin: Optional[tuple[int, int, int, int]] = None
        self._dragged = False
        self._pill_img_ref: Any = None
        self._hitboxes: dict[str, tuple[int, int, int, int]] = {}
        self._hover: Optional[str] = None

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Leave>", lambda e: self._set_hover(None))
        for ev in ("<Button-3>", "<Button-2>", "<Control-Button-1>"):
            self.canvas.bind(ev, self._open_capsule_menu)

        self.preview_win: Optional[tk.Toplevel] = None
        self.preview_lbl: Optional[tk.Label] = None
        self._toast_hide_after: Optional[str] = None

        self.settings_win: Optional[tk.Toplevel] = None
        self._settings_tab = "home"
        self._recording_hk_field: Optional[str] = None

        self._apply_opacity()
        self._redraw_capsule()
        self.root.update_idletasks()
        if IS_WINDOWS:
            apply_win32_noactivate(self._get_hwnd(self.root))
        if start_minimized:
            self.root.withdraw()

        self.hotkey_listener = Win32HotkeyListener(
            dictate_hk=self.cfg["hotkey"],
            switch_hk=self.cfg["switch_lang_hotkey"],
            on_dictate_down=lambda vk: self._ui_queue.put(("hotkey_dictate", vk)),
            on_switch_lang=lambda: self._ui_queue.put(("hotkey_switch",)),
            on_conflict=lambda hk: self._ui_queue.put(("toast", self.L(
                f"{hk} is used by another app. Choose another shortcut in Settings.",
                f"{hk} অন্য অ্যাপ ব্যবহার করছে। সেটিংস থেকে অন্য শর্টকাট দিন।"), True)),
        )
        self.hotkey_listener.start()

        self.audio_ducker = AudioDucker(
            target_level=float(self.cfg.get("duck_volume_level", 0.20)),
            enabled=bool(self.cfg.get("auto_audio_ducking", True)),
        )
        self.lid_detector = TinyLIDDetector(self.models_dir)
        self.noise_filter = BalancedNoiseFilter(
            sample_rate=int(self.cfg.get("sample_rate", 16000)),
            preset=self.cfg.get("noise_filter", "balanced"),
        )
        self.preroll_buf = PreRollBuffer(
            sample_rate=int(self.cfg.get("sample_rate", 16000)),
            max_seconds=1.5,
        )
        self._recent_errors: list[str] = []
        self.sys_monitor = SystemEventMonitor(
            on_session_resume=lambda reason: self._ui_queue.put(("session_resume", reason)),
            on_display_change=lambda: self._ui_queue.put(("display_change",)),
        )
        self.sys_monitor.start()

        self.tray_icon: Any = None
        self._start_tray()
        self._preload_active_model()
        if self.cfg.get('auto_check_updates', True):
            threading.Thread(target=self._check_updates_bg, args=(True,), daemon=True).start()
        self._last_slow_tick = 0.0
        self.root.after(30, self._tick)

    # ── Small shared helpers ────────────────────────────────────────────────

    def _save_config(self) -> None:
        save_config(self.cfg, self.runtime_paths.config_path)

    def _sync_bridge(self) -> None:
        """Start or stop the localhost bridge used by the browser extension."""
        want = bool(self.cfg.get("local_bridge_enabled", True))
        if not want and self.local_bridge is not None:
            bridge, self.local_bridge = self.local_bridge, None
            threading.Thread(target=bridge.stop, daemon=True).start()
        elif want and self.local_bridge is None:
            try:
                self.local_bridge = LocalBridgeServer(
                    port=int(self.cfg.get("local_bridge_port", 18765)),
                    stats_provider=lambda: {
                        "status": "ok",
                        "version": APP_VERSION,
                        "language": self.cfg.get("language", "en"),
                        "recording": self._recording,
                        "language_name": get_pack(self.cfg.get("language", "en")).name,
                        "languages": [{"code": c, "name": get_pack(c).name} for c in self.cfg["pinned_languages"]
                                      if c in PACK_BY_CODE and is_pack_installed(c, self.models_dir)],
                        "hotkey": self.cfg["hotkey"],
                        "ui_language": self.cfg.get("ui_language", "en"),
                        "total_words": self.stats.snapshot().total_words,
                        "minutes_saved": self.stats.snapshot().minutes_saved,
                    },
                )
                self.local_bridge.control = self._bridge_control
                self.local_bridge.start()
            except Exception:
                self.local_bridge = None

    def _bridge_control(self, action: str, value: str) -> bool:
        """Start/stop or change language for the browser extension. Called on the bridge thread."""
        if action in ("start", "stop", "toggle"):
            def run() -> None:
                if action == "toggle" or (action == "start") != self._recording:
                    self.toggle_recording()
            self._post(run)
            return True
        if action == "language" and value in self.cfg["pinned_languages"] and is_pack_installed(value, self.models_dir):
            self._post(lambda: self.set_active_language(value))
            return True
        return False

    def _reload_everything(self) -> None:
        """Re-read settings and stores from disk after a restore."""
        ud = self.runtime_paths.user_data_dir
        self.cfg = load_config(self.runtime_paths.config_path)
        self.stats = StatsStore(ud)
        self.macros = VoiceMacroEngine(ud)
        self.workflows = ChainedWorkflowEngine(ud, self.macros)
        self.clipboard_ring = ClipboardRingStore(ud)
        self.memory = MemoryStore(ud / "memory.json")
        self.trainer = LocalTrainer(ud.parent, self.memory)
        self.typer.mode, self.typer.auto_space = self.cfg["typing_mode"], self.cfg["auto_space"]
        self.hotkey_listener.update_hotkeys(self.cfg["hotkey"], self.cfg["switch_lang_hotkey"])
        self._apply_theme_colors()
        self._apply_capsule_style()

    # ── Localization & Theme ────────────────────────────────────────────────

    def t(self, key: str) -> str:
        lang = self.cfg.get("ui_language", "en")
        return STRINGS.get(lang, STRINGS["en"]).get(key, key)

    def _apply_theme_colors(self) -> None:
        self.palette = THEMES.get(self.cfg.get("theme", "graphite"), THEMES["graphite"])
        self.root.configure(bg=self.palette["key_bg"])
        if hasattr(self, "canvas"):
            self.canvas.configure(bg=self.palette["key_bg"])
        if IS_WINDOWS:
            try:
                if not self._layered:
                    self.root.wm_attributes("-transparentcolor", self.palette["key_bg"])
            except Exception:
                pass

    def _get_hwnd(self, win: Any) -> int:
        try:
            return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        except Exception:
            return 0

    def _preload_active_model(self) -> None:
        """Warm the model in the background so the first dictation starts at once."""
        code = self.cfg["language"]
        if not is_pack_installed(code, self.models_dir):
            return

        def _worker() -> None:
            try:
                if self.warm_daemon is not None:
                    self.warm_daemon.preload(code)
                elif self.backend == "native_py":
                    get_native_model(code, self.models_dir)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    # ── Capsule Rendering ───────────────────────────────────────────────────

    def _size_capsule(self) -> None:
        disp = CapsuleDisplayConfig(
            mode=str(self.cfg.get("capsule_mode", "pill")), size=str(self.cfg.get("capsule_size", "normal")),
            opacity=float(self.cfg.get("capsule_opacity", 0.96)),
        )
        w, h = disp.dimensions()
        self.CAPSULE_W, self.CAPSULE_H = round(w * self.ui_scale), round(h * self.ui_scale)
        self._opacity = disp.clamped_opacity()

    def _apply_opacity(self) -> None:
        if self._layered:
            return  # painted together with the capsule
        try:
            self.root.attributes("-alpha", self._opacity)
        except Exception:
            pass

    def _apply_capsule_style(self) -> None:
        """Resize in place around the same centre and keep the capsule on screen."""
        cx = self.root.winfo_x() + self.CAPSULE_W // 2
        cy = self.root.winfo_y() + self.CAPSULE_H // 2
        self._size_capsule()
        self._apply_opacity()
        self._tucked_side = None
        bounds = get_virtual_screen_bounds(self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        x, y = snap_to_edges(cx - self.CAPSULE_W // 2, cy - self.CAPSULE_H // 2, self.CAPSULE_W, self.CAPSULE_H, bounds, enabled=False)
        self.canvas.configure(width=self.CAPSULE_W, height=self.CAPSULE_H)
        self.root.geometry(f"{self.CAPSULE_W}x{self.CAPSULE_H}+{x}+{y}")
        self.cfg["window_x"], self.cfg["window_y"] = x, y
        self._save_config()
        self._redraw_capsule()

    def _fit_text(self, text: str, font: tuple, width: int) -> str:
        from tkinter import font as tkfont

        f = tkfont.Font(root=self.root, font=font)
        if f.measure(text) <= width:
            return text
        while text and f.measure(text + "…") > width:
            text = text[:-1]
        return text.rstrip() + "…"

    def _redraw_capsule(self) -> None:
        c, p, u = self.canvas, self.palette, self.ui_scale
        dot = self.cfg.get("capsule_mode") == "mini_dot"
        W, H = self.CAPSULE_W, self.CAPSULE_H
        cy = H / 2
        z = H / (42 * u)                     # contents scale with the capsule height
        px = lambda v: v * u * z
        rec = self._recording

        box = {"mic": (W / 2 if dot else px(21), cy, px(15))}
        self._hitboxes = {}
        if not dot:
            right = W - px(10)
            if not rec:
                box["menu"] = (W - px(21), cy, px(12))
                right = W - px(36)
                self._hitboxes["lang"] = (px(40), cy - px(13), right, cy + px(13))
        self._hitboxes.update({k: (x - r, y - r, x + r, y + r) for k, (x, y, r) in box.items()})

        key = (W, H, dot, rec, self._hover, self.cfg["theme"])
        if getattr(self, "_shell_key", None) != key:
            self._shell_key = key
            self._shell_img = render_capsule_shell(W, H, p, box, self._hitboxes.get("lang"), rec, self._hover, u * z)
            self._pill_img_ref = self.ImageTk.PhotoImage(self._shell_img)
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._pill_img_ref)
        self._texts: list[tuple] = []
        self._wave_box = self._timer_id = None
        if not rec:
            self._rec_started = 0.0
        elif not getattr(self, "_rec_started", 0.0):
            self._rec_started = time.monotonic()
        if dot:
            self._paint_layered()
            return

        k = self._make_kit()
        f1, f2 = k.font(10 if z > 0.95 else 9, True), k.font(9 if z > 0.95 else 8)
        if rec:
            self._texts = [[W - px(14), "0:00", f2, p["fg_muted"], "rm"]]
            self._timer_id = c.create_text(W - px(14), cy, text="0:00", fill=p["fg_muted"], font=f2, anchor="e")
            self._wave_box = (round(px(44)), round(cy - px(12)), round(W - px(14) - k.s(34)), round(cy + px(12)))
            self._draw_wave()
        else:
            x0, _, x1, _ = self._hitboxes["lang"]
            pack = get_pack(self.cfg["language"])
            room = int(x1 - x0 - px(16))
            name = pack.name.split(" (")[0]
            if self._fit_text(name, f1, room) != name:
                name = pack.short
            name = self._fit_text(name, f1, room)
            self._texts = [[x0 + px(8), name, f1, p["fg"], "lm"]]
            c.create_text(x0 + px(8), cy, text=name, fill=p["fg"], font=f1, anchor="w")
            self._paint_layered()

    def _paint_layered(self, wave: Optional[Image.Image] = None) -> None:
        """Windows: put the finished capsule on screen with smooth edges. Falls back to the canvas."""
        if not self._layered:
            return
        im = self._shell_img.copy()
        if wave is not None:
            im.paste(wave, self._wave_box[:2])
        try:
            d = ImageDraw.Draw(im)
            pt = float(self.root.tk.call("tk", "scaling"))
            for x, text, font, color, anchor in self._texts:
                d.text((x, im.height / 2), text, fill=color, font=_capsule_font(round(font[1] * pt), "Semibold" in font[0] or "bold" in font), anchor=anchor)
            done = paint_layered_window(self._get_hwnd(self.root), im, self._opacity)
        except Exception:
            done = False
        if not done:
            self._layered = False
            self.root.wm_attributes("-transparentcolor", self.palette["key_bg"])
            self._apply_opacity()

    def _draw_wave(self) -> None:
        """Live voice bars, drawn at 4x on top of the capsule so they stay smooth."""
        if not getattr(self, "_wave_box", None):
            return
        x0, y0, x1, y1 = self._wave_box
        w, h, n = x1 - x0, y1 - y0, len(self._eq_bars)
        im = self._shell_img.crop(self._wave_box).resize((w * 4, h * 4))
        d = ImageDraw.Draw(im)
        step = w * 4 / n
        bw = step * 0.46
        for i, lvl in enumerate(self._eq_bars):
            edge = 1 - 0.45 * abs(i - (n - 1) / 2) / ((n - 1) / 2)
            half = max(bw / 2, lvl * edge * h * 2)
            x = step * (i + 0.5)
            d.rounded_rectangle([x - bw / 2, h * 2 - half, x + bw / 2, h * 2 + half], radius=bw / 2, fill=self.palette["rec_ring"])
        im = im.resize((w, h), Image.Resampling.LANCZOS)
        s = int(time.monotonic() - self._rec_started)
        clock = f"{s // 60}:{s % 60:02d}"
        if self._layered:
            self._texts[0][1] = clock
            self._paint_layered(im)
            return
        self._wave_img = self.ImageTk.PhotoImage(im)
        self.canvas.delete("wave")
        self.canvas.create_image(x0, y0, anchor="nw", image=self._wave_img, tags="wave")
        self.canvas.itemconfigure(self._timer_id, text=clock)

    def _set_hover(self, name: Optional[str]) -> None:
        if name != self._hover:
            self._hover = name
            self.canvas.configure(cursor="hand2" if name else "fleur")
            self._redraw_capsule()

    def _on_hover(self, event: Any) -> None:
        if not self._drag_origin:
            self._set_hover(self._hit_test(event.x, event.y))

    def _open_capsule_menu(self, event: Any) -> str:
        L = self.L
        m = self._make_kit().menu(self.root)
        m.add_command(label=L("Stop", "থামান") if self._recording else L(f"Start dictation    {self.cfg['hotkey']}", f"কথা শুরু করুন    {self.cfg['hotkey']}"),
                      command=self.toggle_recording)
        m.add_separator()
        for code in self.cfg["pinned_languages"]:
            if code in PACK_BY_CODE:
                mark = "●  " if code == self.cfg["language"] else "     "
                m.add_command(label=mark + get_pack(code).name, command=lambda c=code: self.set_active_language(c))
        m.add_separator()
        dot = self.cfg.get("capsule_mode") == "mini_dot"
        m.add_command(label=L("Show full capsule", "পুরো ক্যাপসুল দেখান") if dot else L("Shrink to a dot", "ছোট ডট করুন"),
                      command=lambda: self._set_capsule_shape(self.cfg.get("capsule_size", "normal") if dot else "mini_dot"))
        m.add_command(label=L("History", "হিস্ট্রি"), command=lambda: self.open_settings("history"))
        m.add_command(label=L("Settings", "সেটিংস"), command=self.open_settings)
        m.add_separator()
        m.add_command(label=L("Hide", "লুকান"), command=self._on_capsule_close)
        m.add_command(label=L("Quit", "বন্ধ করুন"), command=self.quit_app)
        m.tk_popup(event.x_root, event.y_root)
        return "break"

    # ── Mouse & Edge Snap ───────────────────────────────────────────────────

    def _hit_test(self, x: int, y: int) -> Optional[str]:
        for name, (x0, y0, x1, y1) in self._hitboxes.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                return name
        return None

    def _on_press(self, event: Any) -> None:
        self._dragged = False
        self._drag_origin = (event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y())

    def _on_drag(self, event: Any) -> None:
        if not self._drag_origin:
            return
        ox, oy, wx, wy = self._drag_origin
        dx, dy = event.x_root - ox, event.y_root - oy
        if abs(dx) > 4 or abs(dy) > 4:
            self._dragged = True
            self.root.geometry(f"+{wx + dx}+{wy + dy}")
            self._reposition_preview()

    def _untuck_capsule(self) -> None:
        """Slide the tucked capsule cleanly back into view."""
        if not self._tucked_side:
            return
        bounds = get_virtual_screen_bounds(self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        vx, vy, vw, vh = bounds
        cur_y = max(vy + 12, min(vy + vh - self.CAPSULE_H - 12, self.root.winfo_y()))
        nx = (vx + 14) if self._tucked_side == "left" else (vx + vw - self.CAPSULE_W - 14)
        self._tucked_side = None
        self.root.geometry(f"+{nx}+{cur_y}")
        self.cfg["window_x"] = nx
        self.cfg["window_y"] = cur_y
        save_config(self.cfg, self.runtime_paths.config_path)
        self._reposition_preview()

    def _on_release(self, event: Any) -> None:
        if self._dragged:
            bounds = get_virtual_screen_bounds(self.root.winfo_screenwidth(), self.root.winfo_screenheight())
            vx, vy, vw, vh = bounds
            cur_x = self.root.winfo_x()
            cur_y = max(vy + 12, min(vy + vh - self.CAPSULE_H - 12, self.root.winfo_y()))
            peek_px = 24
            if cur_x + self.CAPSULE_W > vx + vw + 28:
                # Tuck cleanly into the right screen edge, leaving a small peeking handle
                nx = vx + vw - peek_px
                ny = cur_y
                self._tucked_side = "right"
            elif cur_x < vx - 28:
                # Tuck cleanly into the left screen edge, leaving a small peeking handle
                nx = vx - self.CAPSULE_W + peek_px
                ny = cur_y
                self._tucked_side = "left"
            else:
                self._tucked_side = None
                nx, ny = snap_to_edges(
                    cur_x, cur_y,
                    self.CAPSULE_W, self.CAPSULE_H, bounds,
                    enabled=bool(self.cfg.get("edge_snap", True)),
                )
            self.root.geometry(f"+{nx}+{ny}")
            self.cfg["window_x"] = nx
            self.cfg["window_y"] = ny
            save_config(self.cfg, self.runtime_paths.config_path)
            self._reposition_preview()
            self._drag_origin = None
            return
        self._drag_origin = None
        if self._tucked_side:
            self._untuck_capsule()
            return
        hit = self._hit_test(event.x, event.y)
        if hit == "mic":
            self.toggle_recording()
        elif hit == "lang":
            self.cycle_language()
        elif hit == "menu":
            self._open_capsule_menu(event)

    # ── Language Switching & Per-App Auto Language ──────────────────────────

    def _apply_per_app_language(self) -> None:
        rules = self.cfg.get("per_app_languages") or {}
        if not rules:
            return
        proc_name = get_foreground_process_name()
        if not proc_name:
            return
        mapped_code = rules.get(proc_name)
        if mapped_code and mapped_code != self.cfg["language"] and is_pack_installed(mapped_code, self.models_dir):
            self.cfg["language"] = mapped_code
            if mapped_code not in self.cfg["pinned_languages"]:
                self.cfg["pinned_languages"].append(mapped_code)
            save_config(self.cfg, self.runtime_paths.config_path)
            self._redraw_capsule()

    def cycle_language(self) -> None:
        pinned = self.cfg.get("pinned_languages", ["en"])
        if not pinned:
            pinned = [self.cfg["language"]]
        cur = self.cfg["language"]
        idx = pinned.index(cur) if cur in pinned else -1
        self.set_active_language(pinned[(idx + 1) % len(pinned)])

    def set_active_language(self, code: str) -> None:
        if code not in PACK_BY_CODE:
            return
        was_recording = self._recording
        if was_recording:
            self.stop_recording(flush=True)
        self.cfg["language"] = code
        if code not in self.cfg["pinned_languages"]:
            self.cfg["pinned_languages"].append(code)
        save_config(self.cfg, self.runtime_paths.config_path)
        self._redraw_capsule()
        self._preload_active_model()
        pack = get_pack(code)
        self._show_toast(f"{self.t('toast_lang_switched')} {pack.name} ({pack.short})")
        if was_recording:
            self.start_recording()

    # ── Dictation Lifecycle ─────────────────────────────────────────────────

    def toggle_recording(self) -> None:
        if self._recording:
            self.stop_recording(flush=True)
        else:
            self.start_recording()

    def start_recording(self, ptt_vk: int = 0, preroll: bytes = b"") -> None:
        if self._recording:
            return
        if self.backend == "missing":
            self._show_toast(self.t("err_no_backend"), warn=True)
            return

        # Check Per-App Auto Language rule before starting session
        self._apply_per_app_language()

        code = self.cfg["language"]
        if not is_pack_installed(code, self.models_dir):
            self._show_toast(self.t("err_no_model"), warn=True)
            self.open_settings(tab="languages")
            return

        self._close_monitor()
        self._recording = True
        self._session_id += 1
        self._ptt_vk = ptt_vk
        self._speech_detected = False
        self._clip_warned = False
        self._last_voice_ts = time.monotonic()
        keep = self.cfg.get("save_training_audio", False) and not self.cfg.get("incognito_mode", False)
        self._clip = {"pcm": bytearray(), "texts": [], "lang": code} if keep and not self._meeting_mode else None
        self.noise_filter.preset = self.cfg.get("noise_filter", "balanced")
        self.noise_filter.reset()
        self._lid_buf.clear()
        pins = [c for c in self.cfg["pinned_languages"] if is_pack_installed(c, self.models_dir)]
        detect = self.cfg.get("auto_detect_language_lid", False) and len(pins) > 1 and self.lid_detector.is_available()
        self._lid_state = "waiting" if detect else "off"
        self._redraw_capsule()
        self._sync_mic_button()
        self.root.update_idletasks()
        try:
            self._start_engine(code)
        except Exception as exc:
            self._recording = False
            self._redraw_capsule()
            self._sync_mic_button()
            self._show_toast(str(exc), warn=True)
            return

        if self.cfg.get("sound_cue", True) and not self._hf_session:
            play_sound_cue(True, float(self.cfg.get("sound_cue_volume", 0.35)), str(self.cfg.get("custom_cue_wav", "")))
        self.audio_ducker.enabled = bool(self.cfg.get('auto_audio_ducking', True)) and not self._meeting_mode
        self.audio_ducker.duck()
        # A short silence first: the engine often mishears the first word when sound starts at once.
        with self._feed_lock:
            self._push_audio(b"\0" * 9600)
        if preroll:
            self._feed(preroll)
        self.audio_watchdog.heartbeat()
        if not self._open_audio_stream():
            self.stop_recording(flush=False)

    def _start_engine(self, code: str) -> None:
        sid = self._session_id
        put = self._ui_queue.put
        clip = self._clip
        if clip is not None:
            clip["lang"], clip["texts"] = code, []
        heard = clip["texts"] if clip is not None else []

        def commit(txt: str, lang: str = code) -> None:
            heard.append(txt)
            put(("commit", txt, lang))

        partial = lambda txt: put(("partial", txt, sid))
        error = lambda msg: put(("error", msg, sid))
        if self.warm_daemon is not None:
            sec = str(self.cfg.get("secondary_language", "bn"))
            if self.cfg.get("dual_model_enabled", False) and self.dual_daemon is not None and is_pack_installed(sec, self.models_dir):
                self.dual_daemon.start_session(
                    primary_lang=code, secondary_lang=sec, on_partial=partial,
                    on_commit=commit, on_error=error)
                return
            self.warm_daemon.start_session(
                lang_code=code, on_ready=lambda: None, on_partial=partial,
                on_commit=commit, on_error=error)
            return
        self.cli_session = TinyASRStreamSession(
            language=code, models_dir=self.models_dir, on_partial=partial,
            on_commit=commit, on_error=error)
        self.cli_session.start()

    def _stop_engine(self, flush: bool) -> None:
        clip = self._clip if flush else None

        def keep() -> None:
            """Once the last words are in, save the recording next to exactly what was heard in it."""
            if clip is not None:
                self.trainer.add_clip(bytes(clip["pcm"]), " ".join(clip["texts"]), clip["lang"])
                self._post(lambda: self._refresh("tools.training"))

        if self.dual_daemon is not None and self.dual_daemon._active:
            self._bg(lambda: (self.dual_daemon.stop_session(flush), keep()))
        elif self.warm_daemon is not None:
            if flush:
                self._bg(lambda: (self.warm_daemon.stop_session(True), keep()))
            else:
                self.warm_daemon.stop_session(False)
        elif self.cli_session is not None:
            sess, self.cli_session = self.cli_session, None
            self._bg(lambda: (sess.stop(flush), clip and sess.done.wait(15), keep()))

    def _push_audio(self, pcm: bytes) -> None:
        if self.dual_daemon is not None and self.dual_daemon._active:
            self.dual_daemon.push_pcm16(pcm)
        elif self.warm_daemon is not None:
            self.warm_daemon.push_pcm16(pcm)
        elif self.cli_session is not None:
            # The engine takes at most one second per push.
            for i in range(0, len(pcm), 16000):
                self.cli_session.push_pcm16(pcm[i : i + 16000])

    def _feed(self, pcm: bytes) -> None:
        """Send 16 kHz audio to the engine, keeping a copy while the language is undecided."""
        pcm = self.noise_filter.process_pcm16(pcm)
        with self._feed_lock:
            if self._lid_state in ("waiting", "running") and len(self._lid_buf) < 8 * 32000:
                self._lid_buf.extend(pcm)
            self._push_audio(pcm)

    def _input_device(self, sd: Any) -> tuple[Optional[int], int]:
        """Resolve the chosen input (or the loopback source for meetings) and its sample rate."""
        idx: Optional[int] = self._meeting_device if self._meeting_mode else None
        name = self.cfg.get("mic_device", "default")
        if idx is None and name and name != "default":
            for i, d in enumerate(sd.query_devices()):
                if d.get("max_input_channels", 0) > 0 and str(d.get("name", "")).strip() == name:
                    idx = i
                    break
        return idx, int(sd.query_devices(idx, "input").get("default_samplerate", 16000)) or 16000

    def _open_audio_stream(self) -> bool:
        try:
            import sounddevice as sd
        except Exception as exc:
            self._show_toast(f"Audio library error: {exc}", warn=True)
            return False

        for attempt in range(2):
            try:
                dev_idx, sr = self._input_device(sd)
                self._audio_rate = sr
                blocksize = max(256, int(sr * (self.cfg.get("chunk_ms", 160) / 1000.0)))
                hands_free, frame_ms = self._hf_session, blocksize * 1000.0 / sr

                resampler = StreamResampler(sr)

                def _cb(indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
                    if not self._recording:
                        return
                    mono = indata[:, 0] if indata.ndim > 1 else indata
                    self.audio_watchdog.heartbeat()
                    rms = float(np.sqrt(np.mean(np.square(mono), dtype=np.float32)))
                    self._rms_level = min(1.0, rms * 11.0)
                    if rms > 0.014:
                        self._speech_detected = True
                        self._last_voice_ts = time.monotonic()
                    if self.cfg.get("audio_clip_warning", True) and not self._clip_warned:
                        if self.audio_health.inspect_frame(mono).state == "clipping":
                            self._clip_warned = True
                            self._ui_queue.put(("toast", self.L("Your microphone is too loud. Move back a little.",
                                                                "মাইকে আওয়াজ বেশি জোরে আসছে। একটু দূর থেকে বলুন।"), True))
                    pcm = resampler.process(mono)
                    clip = self._clip
                    if clip is not None and len(clip["pcm"]) <= LocalTrainer.MAX_BYTES:
                        clip["pcm"].extend(pcm)
                    self._feed(pcm)
                    if hands_free and self.hands_free.feed_rms(rms, frame_ms).action == "commit":
                        self._ui_queue.put(("hands_free_stop",))

                self._audio_stream = sd.InputStream(
                    device=dev_idx, channels=1, samplerate=sr, dtype="float32", blocksize=blocksize, callback=_cb
                )
                self._audio_stream.start()
                return True
            except Exception as exc:
                if attempt == 0:
                    try:
                        sd._terminate()
                        sd._initialize()
                    except Exception:
                        pass
                else:
                    self._show_toast(f"Microphone error: {exc}", warn=True)
                    return False
        return False

    def stop_recording(self, flush: bool = True) -> None:
        if not self._recording:
            return
        if flush and self._audio_stream is not None and not self._hf_session:
            # The microphone delivers sound in blocks; wait for the one that holds the last word.
            time.sleep(min(0.3, self.cfg.get("chunk_ms", 160) / 1000.0 + 0.03))
        self._recording = False
        self._ptt_vk = 0
        self._rms_level = 0.0
        self._eq_bars = [0.15] * 9

        if self._audio_stream is not None:
            try:
                self._audio_stream.stop()
                self._audio_stream.close()
            except Exception:
                pass
            self._audio_stream = None

        self._stop_engine(flush)
        self._lid_state = "off"
        self.audio_ducker.restore()
        if self.cfg.get("sound_cue", True) and not self._hf_session:
            play_sound_cue(False, float(self.cfg.get("sound_cue_volume", 0.35)), str(self.cfg.get("custom_cue_wav", "")))
        self._hf_session = False
        self._hf_resume_at = time.monotonic() + 0.6
        self._sync_mic_button()

        self._hide_preview()
        self._redraw_capsule()

    def _commit_worker(self) -> None:
        """Type sentences one at a time, so a slow one cannot be overtaken by the next."""
        while True:
            item = self._commit_queue.get()
            if item is None:
                return
            try:
                self._handle_committed_text(*item)
            except Exception as exc:
                self._ui_queue.put(("toast", str(exc), True))

    def _handle_committed_text(self, raw_text: str, lang_code: str) -> None:
        self.idle_unloader.touch()
        self.incognito.enabled = bool(self.cfg.get("incognito_mode", False))
        if self.incognito.should_record_local_data():
            try:
                self.stats.record_dictation(raw_text, lang_code=lang_code)
            except Exception:
                pass
        if self._meeting_mode and self._meeting_session is not None:
            entry = self._meeting_session.add_caption(raw_text, language=lang_code)
            if entry is not None:
                overlay = "\n".join(self._meeting_session.get_overlay_lines(max_lines=2))
                self._post(lambda o=overlay: self._show_preview_text(o))
            return
        """Run wake-word -> Voice Macros -> Pinned Templates -> Text Pipeline in worker thread."""
        if bool(self.cfg.get("hands_free_enabled", False)) and bool(self.cfg.get("hands_free_wake_word", False)):
            self.hands_free.wake_word_enabled = True
            stripped = self.hands_free.strip_wake_word(raw_text)
            if stripped is None:
                return
            raw_text = stripped
            if not raw_text:
                self._ui_queue.put(("toast", "Hands-free wake word ready", False))
                return

        if bool(self.cfg.get("voice_macros_enabled", True)):
            wf_hit, wf_steps = self.workflows.try_execute(raw_text)
            if wf_hit:
                self._ui_queue.put(("toast", f"Workflow ran ({len(wf_steps)} steps)", False))
                return
        if bool(self.cfg.get("voice_macros_enabled", True)):
            macro_res = self.macros.try_execute(raw_text, enabled=True)
            if macro_res.matched:
                self._ui_queue.put(("toast", f"Macro: {macro_res.label} ({macro_res.message})", not macro_res.executed))
                return

        if self._run_voice_command(raw_text, lang_code):
            return
        if bool(self.cfg.get("voice_macros_enabled", True)):
            opened = self.app_launcher.try_open(raw_text)
            if opened:
                self._ui_queue.put(("toast", self.L(f"Opening {opened.title()}", f"খুলছি: {opened.title()}"), False))
                return

        tpl = self.clipboard_ring.match_voice_template(raw_text)
        if tpl is not None:
            self.clipboard_ring.push_dictation(tpl.text, language=lang_code)
            self.typer.type_text(tpl.text)
            self._ui_queue.put(("toast", f"Inserted template: {tpl.name}", False))
            return

        res = process_dictated_text(
            raw_text,
            lang_code=lang_code,
            voice_commands=bool(self.cfg.get("voice_commands", True)),
            memory=self.memory,
            snippets=self.cfg.get("snippets", {}),
            smart_format=bool(self.cfg.get("smart_auto_format", True)),
                    filler_cleaner=bool(self.cfg.get("filler_cleaner", False)),
                    profile=(
                        resolve_profile_for_app(get_foreground_process_name() or "", str(self.cfg.get("dictation_profile", "chat")))
                        if bool(self.cfg.get("app_auto_profile", True))
                        else str(self.cfg.get("dictation_profile", "chat"))
                    ),
                    number_formatting=bool(self.cfg.get("number_formatting", True)),
                    voice_symbols=bool(self.cfg.get("voice_symbols_enabled", False)),
                    profanity_masking=bool(self.cfg.get("profanity_masking", False)),
                    tinypar_enabled=bool(self.cfg.get("tinypar_enabled", False)),
            ollama_enabled=bool(self.cfg.get("ollama_enabled", False)),
            ollama_url=str(self.cfg.get("ollama_url", "http://127.0.0.1:11434")),
            ollama_model=str(self.cfg.get("ollama_model", "llama3.2:1b")),
        )
        if res.action == "undo":
            self.typer.send_undo()
            self._ui_queue.put(("toast", self.t("toast_undo"), False))
        elif res.action == "type" and res.text:
            if self.incognito.should_record_local_data():
                try:
                    self.clipboard_ring.push_dictation(res.text, language=lang_code)
                    self.history_store.add(res.text, language=lang_code, profile=str(self.cfg.get("dictation_profile", "chat")))
                except Exception:
                    pass
                self._post(lambda: self._refresh("tools.history"))
            final_txt = self.plugins.apply_text_transforms(res.text, lang_code) if bool(self.cfg.get("plugins_enabled", True)) else res.text
            self.typer.type_text(final_txt)
            if bool(self.cfg.get("plugins_enabled", True)):
                self.plugins.notify_commit(final_txt, lang_code)
            wh_url = str(self.cfg.get("local_webhook_url", "")).strip()
            if wh_url and self.incognito.should_record_local_data():
                threading.Thread(
                    target=dispatch_local_webhook,
                    args=(wh_url, {"text": final_txt, "language": lang_code}),
                    daemon=True,
                ).start()

    def _run_voice_command(self, raw_text: str, lang_code: str) -> bool:
        """Editing, terminal and spreadsheet commands. Returns True when one was handled."""
        if self.cfg.get("voice_cursor_edit", True):
            cmd = match_cursor_edit_command(raw_text)
            if cmd is not None:
                execute_cursor_edit(cmd)
                self._ui_queue.put(("toast", cmd.label, False))
                return True
        if self.cfg.get("cli_voice_commands", False):
            cli = match_cli_voice_command(raw_text)
            if cli is not None:
                self.typer.type_text(cli.command, auto_space=False)
                return True
        if self.cfg.get("spreadsheet_entry_mode", False) and has_spreadsheet_commands(raw_text):
            def cell(text: str) -> None:
                res = process_dictated_text(
                    text, lang_code=lang_code, voice_commands=False, memory=self.memory,
                    snippets=self.cfg.get("snippets", {}), smart_format=False,
                    number_formatting=bool(self.cfg.get("number_formatting", True)))
                self.typer.type_text(res.text or text, auto_space=False)

            execute_spreadsheet_actions(parse_spreadsheet_utterance(raw_text), type_fn=cell)
            return True
        return False

    # ── Preview Bubble & Toast ──────────────────────────────────────────────

    def _ensure_preview_win(self) -> None:
        if self.preview_win is not None:
            return
        win = self.tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.withdraw()
        k = self._make_kit()
        lbl = self.tk.Label(win, text="", font=k.font(10), padx=k.s(14), pady=k.s(8), wraplength=k.s(380), justify="left")
        lbl.pack(padx=1, pady=1)
        win.update_idletasks()
        if IS_WINDOWS:
            apply_win32_noactivate(self._get_hwnd(win))
        self.preview_win = win
        self.preview_lbl = lbl

    def _reposition_preview(self) -> None:
        if not self.preview_win or str(self.preview_win.state()) == "withdrawn":
            return
        self.preview_win.update_idletasks()
        pw, ph = self.preview_win.winfo_reqwidth(), self.preview_win.winfo_reqheight()
        rx = self.root.winfo_x() + (self.CAPSULE_W - pw) // 2
        vx, _, vw, _ = get_virtual_screen_bounds(self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        rx = max(vx + 8, min(rx, vx + vw - pw - 8))
        ry = self.root.winfo_y() - ph - 8
        if ry < 8:
            ry = self.root.winfo_y() + self.CAPSULE_H + 8
        self.preview_win.geometry(f"+{rx}+{ry}")

    def _show_preview_text(self, text: str) -> None:
        if not (self.cfg.get("show_live_preview", True) or self._meeting_mode) or not text:
            return
        if self._toast_hide_after:
            self.root.after_cancel(self._toast_hide_after)
            self._toast_hide_after = None
        if len(text) > 240:  # keep the newest words in view during long dictation
            text = "…" + text[-240:].split(" ", 1)[-1]
        self._ensure_preview_win()
        p = self.palette
        self.preview_win.configure(bg=p["card_border"])  # type: ignore[union-attr]
        self.preview_lbl.configure(text=text, bg=p["card_bg"], fg=p["fg"])  # type: ignore[union-attr]
        self._reposition_preview()
        if IS_WINDOWS:
            show_win32_noactivate(self._get_hwnd(self.preview_win))
        else:
            self.preview_win.deiconify()

    def _show_toast(self, text: str, warn: bool = False, duration_ms: int = 2600) -> None:
        p = self.palette
        if self._settings_open() and self.settings_win.state() != "iconic" and not self._recording:
            self._settings_toast(text, warn, duration_ms)
            return

        self._ensure_preview_win()
        self.preview_win.configure(bg=p["card_border"])  # type: ignore[union-attr]
        self.preview_lbl.configure(text=text, bg=p["warn_bg"] if warn else p["card_bg"], fg=p["warn_fg"] if warn else p["fg"])  # type: ignore[union-attr]
        self._reposition_preview()
        if IS_WINDOWS:
            show_win32_noactivate(self._get_hwnd(self.preview_win))
        else:
            self.preview_win.deiconify()
        if self._toast_hide_after:
            try:
                self.root.after_cancel(self._toast_hide_after)
            except Exception:
                pass
        self._toast_hide_after = self.root.after(duration_ms, self._hide_preview)

    def _hide_preview(self) -> None:
        if self.preview_win is not None:
            self.preview_win.withdraw()

    # ── UI Pump ─────────────────────────────────────────────────────────────

    def _tick(self) -> None:
        try:
            while True:
                ev = self._ui_queue.get_nowait()
                kind = ev[0]
                if kind == "hotkey_dictate":
                    vk = ev[1]
                    if self.cfg.get("dictation_mode") == "push_to_talk":
                        if not self._recording:
                            self.start_recording(ptt_vk=vk)
                    else:
                        self.toggle_recording()
                elif kind == "hotkey_switch":
                    self.cycle_language()
                elif kind == "call":
                    try:
                        ev[1]()
                    except Exception as exc:
                        self._recent_errors.append(f"{type(exc).__name__}: {exc}"[:180])
                elif kind == "partial":
                    if self._recording and ev[2] == self._session_id:
                        self._show_preview_text(ev[1])
                elif kind == "hands_free_start":
                    if self._monitor is not None and not self._recording:
                        opening = self.preroll_buf.get_bytes()
                        self._hf_session = True
                        self.start_recording(preroll=opening)
                        if not self._recording:
                            self._hf_session = False
                            self._hf_resume_at = time.monotonic() + 15
                elif kind == "hands_free_stop":
                    if self._recording and self._hf_session:
                        self.stop_recording(flush=True)
                elif kind == "commit":
                    self._commit_queue.put((ev[1], ev[2]))
                elif kind == "toast":
                    self._show_toast(ev[1], warn=bool(ev[2]))
                elif kind == "session_resume":
                    # Re-register global hotkeys cleanly after Sleep / Lock-Unlock
                    try:
                        self.hotkey_listener.update_hotkeys(
                            self.cfg["hotkey"], self.cfg["switch_lang_hotkey"]
                        )
                    except Exception:
                        pass
                elif kind == "display_change":
                    # Multi-monitor unplug recovery: snap capsule back into active display
                    try:
                        monitors, primary = get_system_monitors(
                            self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                        )
                        cur_x = self.root.winfo_x()
                        cur_y = self.root.winfo_y()
                        nx, ny, recovered = clamp_window_to_monitors(
                            cur_x, cur_y, self.CAPSULE_W, self.CAPSULE_H, monitors, primary
                        )
                        if recovered:
                            self.root.geometry(f"{self.CAPSULE_W}x{self.CAPSULE_H}+{nx}+{ny}")
                            self.cfg["window_x"], self.cfg["window_y"] = nx, ny
                            save_config(self.cfg, self.runtime_paths.config_path)
                    except Exception:
                        pass
                elif kind == "error":
                    if len(ev) > 2 and ev[2] != self._session_id:
                        continue
                    self._recent_errors.append(str(ev[1])[:180])
                    if len(self._recent_errors) > 30:
                        self._recent_errors = self._recent_errors[-20:]
                    self.stop_recording(flush=False)
                    self._show_toast(ev[1], warn=True, duration_ms=3500)
                elif kind == "download_done":
                    code, ok, msg = ev[1], ev[2], ev[3]
                    self._downloading_codes.discard(code)
                    if ok:
                        self._show_toast(self.L(f"{get_pack(code).name} is ready.", f"{get_pack(code).name} প্রস্তুত।"))
                        if code not in self.cfg["pinned_languages"]:
                            self.cfg["pinned_languages"].append(code)
                        if not is_pack_installed(self.cfg["language"], self.models_dir):
                            self.cfg["language"] = code
                        self._save_config()
                        self._redraw_capsule()
                        self._preload_active_model()
                    else:
                        self._show_toast(self.L(f"Download failed: {msg}", f"ডাউনলোড হয়নি: {msg}"), warn=True, duration_ms=5000)
                    self._refresh("languages", "home")
        except queue.Empty:
            pass

        if self._recording:
            base = self._rms_level
            now = time.monotonic()
            for i in range(len(self._eq_bars)):
                wave = 0.25 + 0.75 * abs(math.sin(now * 8.0 + i * 0.85))
                target = max(0.16, min(1.0, base * wave + 0.12))
                self._eq_bars[i] = self._eq_bars[i] * 0.55 + target * 0.45
            self._draw_wave()
            self._maybe_detect_language()
            if self.cfg.get("auto_reconnect_mic", True) and self.audio_watchdog.check_and_recover(True):
                self._reconnect_mic()

            if self._ptt_vk > 0 and not is_vk_pressed(self._ptt_vk):
                self.stop_recording(flush=True)

            silence_limit = int(self.cfg.get("auto_stop_silence_s", 0) or 0)
            if silence_limit > 0 and self._speech_detected:
                if (time.monotonic() - self._last_voice_ts) >= silence_limit:
                    self.stop_recording(flush=True)

        now = time.monotonic()
        if now - self._last_slow_tick > 1.0:
            self._last_slow_tick = now
            self._sync_hands_free()
            if self._recording:
                self.idle_unloader.touch()
            else:
                self.idle_unloader.check()
            if int(now) % 20 == 0:
                self._sync_system_theme()
        self.root.after(35, self._tick)

    def _reconnect_mic(self) -> None:
        """The stream went silent (unplugged or asleep): reopen it without ending the dictation."""
        stream, self._audio_stream = self._audio_stream, None
        try:
            if stream is not None:
                stream.abort()
                stream.close()
        except Exception:
            pass
        if not self._open_audio_stream():
            self.stop_recording(flush=True)

    # ── System Tray ─────────────────────────────────────────────────────────

    def _start_tray(self) -> None:
        def _run_tray() -> None:
            try:
                import pystray

                def _set_profile(prof: str):
                    def _cb(icon, item):
                        self.cfg["dictation_profile"] = prof
                        save_config(self.cfg, self.runtime_paths.config_path)
                        self._post(lambda p=prof: self._show_toast(f"Profile → {p.capitalize()}", duration_ms=1400))
                    return _cb

                def _set_mic(mic_name: str):
                    def _cb(icon, item):
                        self.cfg["mic_device"] = mic_name
                        save_config(self.cfg, self.runtime_paths.config_path)
                        self._post(lambda m=mic_name: self._show_toast(f"Mic → {m[:28]}", duration_ms=1600))
                    return _cb

                profile_items = [
                    pystray.MenuItem(
                        label,
                        _set_profile(key),
                        checked=lambda item, k=key: self.cfg.get("dictation_profile", "chat") == k,
                    )
                    for key, label in (("raw", "Raw"), ("chat", "Chat"), ("email", "Email"), ("code", "Code"))
                ]

                mics = list_input_microphones()[:8] or ["default"]
                mic_items = [
                    pystray.MenuItem(
                        m[:36],
                        _set_mic(m),
                        checked=lambda item, name=m: self.cfg.get("mic_device", "default") == name,
                    )
                    for m in mics
                ]

                menu = pystray.Menu(
                    pystray.MenuItem(
                        lambda _: self.t("tray_hide") if self._visible else self.t("tray_show"),
                        lambda icon, item: self._post(self.toggle_capsule_visibility),
                        default=True,
                    ),
                    pystray.MenuItem(
                        lambda _: "Stop Meeting Captions (.md)" if self._meeting_mode else "Live Meeting Captions (Loopback)",
                        lambda icon, item: self._post(self.toggle_meeting_captions),
                    ),
                    pystray.MenuItem("Quick Profile", pystray.Menu(*profile_items)),
                    pystray.MenuItem("Microphone", pystray.Menu(*mic_items)),
                    pystray.MenuItem(
                        lambda _: self.t("tray_settings"),
                        lambda icon, item: self._post(self.open_settings),
                    ),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem(
                        lambda _: self.t("tray_quit"),
                        lambda icon, item: self._post(self.quit_app),
                    ),
                )
                self.tray_icon = pystray.Icon("TinyASR", render_tray_icon_pil(False), "TinyASR Voice Typer", menu)
                self.tray_icon.run()
            except Exception:
                pass

        threading.Thread(target=_run_tray, daemon=True).start()

    def toggle_capsule_visibility(self) -> None:
        if self._visible:
            self.root.withdraw()
            self._hide_preview()
            self._visible = False
        else:
            if IS_WINDOWS:
                show_win32_noactivate(self._get_hwnd(self.root))
            else:
                self.root.deiconify()
            self._visible = True

    def _on_capsule_close(self) -> None:
        if self.cfg.get("run_in_background", True):
            self.root.withdraw()
            self._hide_preview()
            self._visible = False
        else:
            self.quit_app()

    def quit_app(self) -> None:
        self._commit_queue.put(None)
        try:
            self.audio_ducker.restore()
            self.sys_monitor.stop()
        except Exception:
            pass
        self._close_monitor()
        self.stop_recording(flush=False)
        self.hotkey_listener.stop()
        if self.local_bridge is not None:
            self._bg(self.local_bridge.stop)
        if self.warm_daemon is not None:
            self.warm_daemon.shutdown()
        if self.dual_daemon is not None:
            self.dual_daemon.shutdown()
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _apply_win11_titlebar(self, win: Any) -> None:
        """Match the Windows title bar and icon to the theme."""
        try:
            ico_path = BASE_DIR / "tinyasr.ico"
            if not ico_path.exists() and getattr(sys, "_MEIPASS", None):
                ico_path = Path(sys._MEIPASS) / "tinyasr.ico"
            if IS_WINDOWS and ico_path.exists():
                win.iconbitmap(str(ico_path))
        except Exception:
            pass
        if not IS_WINDOWS:
            return
        try:
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
            val = ctypes.c_int(0 if self.cfg.get("theme", "graphite") in ("paper", "sand") else 1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

    def _maybe_detect_language(self) -> None:
        """Once two seconds are buffered, check the spoken language in the background."""
        if self._lid_state != "waiting" or len(self._lid_buf) < 2 * 32000:
            return
        self._lid_state = "running"
        sid, pcm, cur = self._session_id, bytes(self._lid_buf), self.cfg["language"]

        def work() -> None:
            try:
                found, conf = self.lid_detector.detect_from_pcm(
                    pcm, allowed_languages=self.cfg.get("pinned_languages", [cur]), fallback_language=cur)
            except Exception:
                found, conf = cur, 0.0
            self._post(lambda: self._language_detected(sid, found if conf >= 0.6 else cur))

        self._bg(work)

    def _language_detected(self, session_id: int, code: str) -> None:
        """Switch packs mid-dictation and replay what was already said, so no words are lost."""
        if session_id != self._session_id or not self._recording or self._lid_state != "running":
            return
        cur = self.cfg["language"]
        if cur == "bn" and code == "en":
            code = cur  # The Bangla pack also writes English; the English pack cannot write Bangla.
        if code == cur or not is_pack_installed(code, self.models_dir):
            self._lid_state = "done"
            self._lid_buf.clear()
            return
        try:
            self._stop_engine(flush=False)
            self.cfg["language"] = code
            self._save_config()
            self._start_engine(code)
            with self._feed_lock:
                self._push_audio(b"\0" * 9600)
                self._push_audio(bytes(self._lid_buf))
                self._lid_state = "done"
                self._lid_buf.clear()
        except Exception as exc:
            self._ui_queue.put(("error", str(exc), self._session_id))
            return
        self._redraw_capsule()
        self._show_toast(f"{self.t('toast_lang_switched')} {get_pack(code).name}", duration_ms=1600)

    # ── Hands-free ──────────────────────────────────────────────────────────

    def _sync_hands_free(self) -> None:
        """Keep a quiet listening stream open only while hands-free is on and idle."""
        want = (
            bool(self.cfg.get("hands_free_enabled", False)) and not self._recording and not self._meeting_mode
            and self.backend != "missing" and is_pack_installed(self.cfg["language"], self.models_dir)
            and time.monotonic() >= self._hf_resume_at
        )
        if not want:
            self._close_monitor()
            return
        if self._monitor is not None:
            return
        try:
            import sounddevice as sd

            dev, sr = self._input_device(sd)
            frame_ms = 80
            self.hands_free.reset()
            self.hands_free.silence_pause_s = float(self.cfg.get("hands_free_silence_s", 1.8))
            self.preroll_buf.clear()
            resampler = StreamResampler(sr)

            def cb(indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
                mono = indata[:, 0]
                self.preroll_buf.append(resampler.process(mono))
                rms = float(np.sqrt(np.mean(np.square(mono), dtype=np.float32)))
                if self.hands_free.feed_rms(rms, frame_ms).action == "start":
                    self._ui_queue.put(("hands_free_start",))

            self._monitor = sd.InputStream(device=dev, channels=1, samplerate=sr, dtype="float32",
                                           blocksize=int(sr * frame_ms / 1000), callback=cb)
            self._monitor.start()
        except Exception as exc:
            self._monitor = None
            self._hf_resume_at = time.monotonic() + 15
            self._show_toast(self.L(f"Hands-free could not open the microphone: {exc}", f"মাইক্রোফোন খোলা যায়নি: {exc}"), warn=True)

    def _close_monitor(self) -> None:
        mon, self._monitor = self._monitor, None
        if mon is not None:
            try:
                mon.stop()
                mon.close()
            except Exception:
                pass

    def toggle_meeting_captions(self) -> None:
        """Toggle Live Meeting Captions (WASAPI / PulseAudio Loopback) and export .md on stop."""
        if self._meeting_mode:
            self.stop_recording(flush=True)
            # Let the last sentence arrive before the notes are written.
            self.root.after(1500, self._finish_meeting)
            return

        dev = find_system_loopback_device()
        self._meeting_session = MeetingCaptionSession(
            meetings_dir=self.runtime_paths.meetings_dir,
            title="Live Meeting Notes",
            language=self.cfg.get("language", "en"),
        )
        self._meeting_mode = True
        # Only real input devices (Stereo Mix, PulseAudio monitor) can be recorded from.
        self._meeting_device = dev.index if dev is not None and self._is_input(dev.index) else None
        if self._recording:
            self.stop_recording(flush=True)
        self.start_recording()
        if not self._recording:
            self._meeting_mode, self._meeting_session = False, None
            return
        self._show_toast(
            self.L(f"Captions on. Listening to {dev.name}.", f"ক্যাপশন চালু। শুনছে: {dev.name}") if self._meeting_device is not None
            else self.L("Captions on, from your microphone only. Enable “Stereo Mix” in Windows sound settings to hear the computer too.",
                        "ক্যাপশন চালু, তবে শুধু মাইক থেকে। কম্পিউটারের আওয়াজও ধরতে Windows সাউন্ড সেটিংসে “Stereo Mix” চালু করুন।"),
            duration_ms=5000)

    def _finish_meeting(self) -> None:
        session, self._meeting_session, self._meeting_mode = self._meeting_session, None, False
        self._hide_preview()
        if session is not None:
            out = session.export_markdown()
            self._show_toast(self.L(f"Notes saved: {out}", f"নোট সেভ হয়েছে: {out}"), duration_ms=5000)
        self._refresh("home")

    @staticmethod
    def _is_input(index: int) -> bool:
        try:
            import sounddevice as sd

            return sd.query_devices(index).get("max_input_channels", 0) > 0
        except Exception:
            return False

    def run(self) -> None:
        if not self.cfg.get("tour_completed", False):
            self.root.after(900, self.open_quick_tour)
        self.root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser(description="TinyASR Voice Typer (Windows & Linux)")
    parser.add_argument("--minimized", action="store_true", help="Start silently in the system tray")
    parser.add_argument("--portable", action="store_true", help="Store all models, config & user_data in PortableData/ (USB mode)")
    args = parser.parse_args()

    guard = SingleInstanceGuard()
    if not guard.acquire():
        print("TinyASR Voice Typer is already running.")
        return 0
    try:
        app = TinyASRCapsuleApp(start_minimized=args.minimized, portable=args.portable)
        app.run()
    finally:
        guard.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
