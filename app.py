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
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
from PIL import Image, ImageDraw

from asr_engine import DualLanguageOrchestrator, TinyASRStreamSession, WarmTinyASRDaemon, detect_backend
from download_models import ensure_pack_downloaded
from models_catalog import (
    LANGUAGE_CATALOG,
    PACK_BY_CODE,
    delete_pack_files,
    get_pack,
    is_pack_installed,
    search_packs,
)
from startup_win import is_startup_enabled, set_startup_enabled
from local_trainer import LocalTrainer
from memory_store import MemoryStore
from text_pipeline import process_dictated_text
from updater import apply_windows_update_and_restart, check_for_updates, download_and_stage_update
from audio_dropzone import SUPPORTED_AUDIO_EXTENSIONS, transcribe_audio_file
from download_models import ensure_tinylid_downloaded, is_tinylid_installed
from system_integration import (
    AudioDucker,
    SingleInstanceGuard,
    SystemEventMonitor,
    clamp_window_to_monitors,
    get_system_monitors,
)
from audio_dsp import BalancedNoiseFilter, PreRollBuffer
from backup_restore import create_backup, restore_backup
from diagnostics import build_diagnostics_report
from download_models import ensure_tinypar_downloaded, is_tinypar_installed
from meeting_captions import MeetingCaptionSession, find_system_loopback_device
from portable_mode import ensure_portable_layout, resolve_runtime_paths
from stats_store import StatsStore
from voice_macros import VoiceMacroEngine
from clipboard_ring import ClipboardRingStore
from hands_free import HandsFreeController
from theme_sync import resolve_synced_theme
from meeting_summary import summarize_transcript
from mic_calibration import run_live_mic_calibration
from quick_tour import get_tour_steps
from dictation_enhancers import RollingDictationBuffer, format_selected_text_offline
from productivity_hub import (
    ChainedWorkflowEngine,
    DailyScratchpad,
    DictationHistoryStore,
    export_community_pack,
    import_community_pack,
    resolve_profile_for_app,
)
from media_pro import AudioTimestampPlayer, DualSpeakerCaptionLog, batch_transcribe_folder
from spreadsheet_mode import execute_spreadsheet_actions, has_spreadsheet_commands, parse_spreadsheet_utterance
from workspace_profiles import WorkspaceProfileManager
from voice_accessibility import (
    MicMuteController,
    execute_cursor_edit,
    match_cursor_edit_command,
    read_back_text,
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
    get_lexicon_pack,
)
from privacy_and_polish import (
    CapsuleDisplayConfig,
    IncognitoController,
    ModelIdleUnloader,
    create_encrypted_backup,
    play_custom_cue,
    restore_encrypted_backup,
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
        "theme_dark": "অবসিডিয়ান",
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
        "fg_subtle": "#6E7584",
        "accent": "#4E7AD1",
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
        "fg_subtle": "#9A948A",
        "accent": "#2B2A27",
        "accent_fg": "#FFFFFF",
        "accent_soft": "#ECE8DF",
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
        "fg_subtle": "#617285",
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
        "fg_muted": "#6E655A",
        "fg_subtle": "#9C9285",
        "accent": "#7A624E",
        "accent_fg": "#FFFFFF",
        "accent_soft": "#E4DCCE",
        "rec_ring": "#BA5B45",
        "seg_bg": "#E4DCCD",
        "win_bg": "#ECE6DA",
        "sidebar_bg": "#E5DEC9",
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
        "fg_subtle": "#575B64",
        "accent": "#2E333D",
        "accent_fg": "#F5F6F8",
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


def render_tray_icon_pil(active: bool = False) -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (16, 185, 129, 255) if active else (28, 31, 38, 255)
    ring = (110, 231, 183, 255) if active else (75, 85, 99, 255)
    draw.ellipse([2, 2, size - 3, size - 3], fill=bg, outline=ring, width=3)
    fg = (255, 255, 255, 255)
    draw.rounded_rectangle([24, 14, 40, 36], radius=8, fill=fg)
    draw.arc([18, 22, 46, 44], start=0, end=180, fill=fg, width=4)
    draw.line([(32, 44), (32, 51)], fill=fg, width=4)
    draw.line([(24, 51), (40, 51)], fill=fg, width=4)
    return img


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
    if state & 0x20000 or state & 0x0008:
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


def play_sound_cue(start: bool = True) -> None:
    def _worker() -> None:
        try:
            import sounddevice as sd

            sd.play(synthesize_chime(start=start), samplerate=16000, blocking=False)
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
    ) -> None:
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
        parts = [p.strip().lower() for p in hk.split("+") if p.strip()]
        mapped = []
        for p in parts:
            if p in ("ctrl", "control"):
                mapped.append("<ctrl>")
            elif p == "alt":
                mapped.append("<alt>")
            elif p == "shift":
                mapped.append("<shift>")
            elif p in ("win", "super", "cmd"):
                mapped.append("<cmd>")
            elif len(p) > 1 and p.startswith("f") and p[1:].isdigit():
                mapped.append(f"<{p}>")
            else:
                mapped.append(p)
        return "+".join(mapped)

    def _start_linux_hotkeys(self) -> None:
        try:
            from pynput import keyboard  # type: ignore

            if getattr(self, "_linux_listener", None):
                try:
                    self._linux_listener.stop()
                except Exception:
                    pass
            mapping = {}
            c1 = self._to_pynput_combo(self.dictate_hk)
            c2 = self._to_pynput_combo(self.switch_hk)
            if c1:
                mapping[c1] = lambda: self.on_dictate_down(0)
            if c2:
                mapping[c2] = lambda: self.on_switch_lang()
            if mapping:
                self._linux_listener = keyboard.GlobalHotKeys(mapping)
                self._linux_listener.daemon = True
                self._linux_listener.start()
        except Exception:
            self._linux_listener = None

    def update_hotkeys(self, dictate_hk: str, switch_hk: str) -> None:
        with self._lock:
            self._dictate_hk = dictate_hk
            self._switch_hk = switch_hk
        if IS_WINDOWS and self._tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, self.WM_APP_REBIND, 0, 0)
            except Exception:
                pass

    def stop(self) -> None:
        self._stop_flag = True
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
        try:
            mods, vk = parse_hotkey(d_hk)
            self._dictate_vk = vk
            user32.RegisterHotKey(None, self.ID_DICTATE, mods, vk)
        except Exception:
            self._dictate_vk = 0
        try:
            mods, vk = parse_hotkey(s_hk)
            user32.RegisterHotKey(None, self.ID_SWITCH, mods, vk)
        except Exception:
            pass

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

class TinyASRCapsuleApp:
    CAPSULE_W = 296
    CAPSULE_H = 48

    def __init__(self, start_minimized: bool = False, portable: bool = False) -> None:
        self.runtime_paths = resolve_runtime_paths(BASE_DIR, force_portable=portable)
        ensure_portable_layout(self.runtime_paths)
        self.stats = StatsStore(self.runtime_paths.user_data_dir)
        self.macros = VoiceMacroEngine(self.runtime_paths.user_data_dir)
        self.clipboard_ring = ClipboardRingStore(self.runtime_paths.user_data_dir)
        self.hands_free = HandsFreeController()
        self.workflows = ChainedWorkflowEngine(self.runtime_paths.user_data_dir, self.macros)
        self.scratchpad = DailyScratchpad(self.runtime_paths.user_data_dir)
        self.history_store = DictationHistoryStore(self.runtime_paths.user_data_dir)
        self.rolling_buffer = RollingDictationBuffer()
        self.incognito = IncognitoController(False)
        self.idle_unloader = ModelIdleUnloader(idle_minutes=15)
        self.audio_player = AudioTimestampPlayer()
        self.dual_speaker_log = DualSpeakerCaptionLog()
        self.mic_mute = MicMuteController(False)
        self.audio_health = AudioHealthMonitor()
        self.audio_watchdog = AudioDeviceWatchdog(timeout_s=4.5)
        self.plugins = PluginManager(BASE_DIR / 'plugins')
        self.plugins.load_all()
        self.vault_sync = VaultNoteSync(None)
        self.local_bridge: Optional[LocalBridgeServer] = None
        self.workspace_profiles = WorkspaceProfileManager(self.runtime_paths.user_data_dir)
        self._meeting_session: Optional[MeetingCaptionSession] = None
        self._meeting_mode = False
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

        self.memory = MemoryStore(BASE_DIR / "user_data" / "memory.json")
        self.trainer = LocalTrainer(BASE_DIR, self.memory)
        self.warm_daemon: Optional[WarmTinyASRDaemon] = (
            WarmTinyASRDaemon(self.models_dir) if self.backend == "rust" else None
        )
        self.dual_daemon: Optional[DualLanguageOrchestrator] = (
            DualLanguageOrchestrator(self.models_dir) if self.backend == "rust" else None
        )
        self.cli_session: Optional[TinyASRStreamSession] = None
        self._session_pcm_buf: bytearray = bytearray()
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
        self._eq_bars = [0.15] * 7
        self._speech_detected = False
        self._last_voice_ts = 0.0
        self._history: deque[dict[str, str]] = deque(maxlen=10)
        self._downloading_codes: set[str] = set()
        self._visible = not start_minimized
        self._lang_search_query = ""
        self._tucked_side: Optional[str] = None
        self._settings_toast_lbl: Any = None
        self._settings_toast_after: Any = None
        self._settings_canvas: Any = None
        self._lang_list_frame: Any = None

        # Auto-start 100% offline localhost bridge for Browser Extension & scripts
        if self.cfg.get("local_bridge_enabled", True):
            try:
                self.local_bridge = LocalBridgeServer(
                    port=int(self.cfg.get("local_bridge_port", 18765)),
                    stats_provider=lambda: {
                        "status": "ok",
                        "version": APP_VERSION,
                        "language": self.cfg.get("language", "en"),
                        "recording": self._recording,
                        **self.stats.summary(),
                    },
                )
                self.local_bridge.start()
            except Exception:
                self.local_bridge = None

        # Root window (Studio Capsule)
        self.root = tk.Tk()
        self.root.title("TinyASR")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self._apply_theme_colors()

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        bounds = get_virtual_screen_bounds(sw, sh)
        x = self.cfg.get("window_x")
        y = self.cfg.get("window_y")
        if x is None or y is None:
            x = (sw - self.CAPSULE_W) // 2
            y = sh - 108
        x, y = snap_to_edges(
            int(x), int(y), self.CAPSULE_W, self.CAPSULE_H, bounds, enabled=bool(self.cfg.get("edge_snap", True))
        )
        self.root.geometry(f"{self.CAPSULE_W}x{self.CAPSULE_H}+{x}+{y}")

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
            self.root.wm_attributes("-transparentcolor", self.palette["key_bg"])

        self._drag_origin: Optional[tuple[int, int, int, int]] = None
        self._dragged = False
        self._pill_img_ref: Any = None
        self._hitboxes: dict[str, tuple[int, int, int, int]] = {}

        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        self.preview_win: Optional[tk.Toplevel] = None
        self.preview_lbl: Optional[tk.Label] = None
        self._toast_hide_after: Optional[str] = None

        self.settings_win: Optional[tk.Toplevel] = None
        self._settings_tab = "home"
        self._recording_hk_field: Optional[str] = None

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
        self.root.after(30, self._tick)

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
                self.root.wm_attributes("-transparentcolor", self.palette["key_bg"])
            except Exception:
                pass

    def _get_hwnd(self, win: Any) -> int:
        try:
            return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        except Exception:
            return 0

    def _preload_active_model(self) -> None:
        if not self.warm_daemon:
            return
        code = self.cfg["language"]
        if not is_pack_installed(code, self.models_dir):
            return

        def _worker() -> None:
            try:
                self.warm_daemon.preload(code)  # type: ignore[union-attr]
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    # ── Capsule Rendering ───────────────────────────────────────────────────

    def _redraw_capsule(self) -> None:
        c = self.canvas
        p = self.palette
        c.delete("all")

        border = p["pill_border_rec"] if self._recording else p["pill_border"]
        pil_pill = render_capsule_pil(
            self.CAPSULE_W, self.CAPSULE_H, p["pill_top"], p["pill_bot"], border, p["pill_spec"]
        )
        self._pill_img_ref = self.ImageTk.PhotoImage(pil_pill)
        c.create_image(0, 0, anchor="nw", image=self._pill_img_ref)

        cy = self.CAPSULE_H // 2

        # 6-dot drag grip
        for dx in (15, 20):
            for dy in (cy - 6, cy, cy + 6):
                c.create_oval(dx - 1, dy - 1, dx + 1, dy + 1, fill=p["fg_subtle"], outline="")

        # Vector Mic Button
        mx, mr = 44, 15
        self._hitboxes["mic"] = (mx - mr - 2, cy - mr - 2, mx + mr + 2, cy + mr + 2)
        mic_fill = p["rec_ring"] if self._recording else p["seg_bg"]
        mic_outline = p["rec_ring"] if self._recording else p["pill_border"]
        c.create_oval(mx - mr, cy - mr, mx + mr, cy + mr, fill=mic_fill, outline=mic_outline, width=1.2)
        fg_icon = "#FFFFFF" if self._recording else p["fg"]
        c.create_rectangle(mx - 3, cy - 7, mx + 3, cy + 1, fill=fg_icon, outline=fg_icon, width=1)
        c.create_oval(mx - 3, cy - 9, mx + 3, cy - 4, fill=fg_icon, outline="")
        c.create_oval(mx - 3, cy - 2, mx + 3, cy + 3, fill=fg_icon, outline="")
        c.create_arc(mx - 6, cy - 4, mx + 6, cy + 6, start=180, extent=180, style="arc", outline=fg_icon, width=1.5)
        c.create_line(mx, cy + 6, mx, cy + 9, fill=fg_icon, width=1.5)
        c.create_line(mx - 3, cy + 9, mx + 3, cy + 9, fill=fg_icon, width=1.5)

        # Center Zone
        if self._recording:
            bx_start = 74
            for i, lvl in enumerate(self._eq_bars):
                bh = max(4, int(lvl * 22))
                x0 = bx_start + i * 8
                c.create_rectangle(x0, cy - bh // 2, x0 + 4, cy + bh // 2, fill=p["rec_ring"], outline="")
            c.create_text(136, cy, text=self.t("listening"), fill=p["rec_ring"], font=("Segoe UI Semibold", 9), anchor="w")
        else:
            pack = get_pack(self.cfg["language"])
            c.create_text(70, cy - 6, text=pack.name[:14], fill=p["fg"], font=("Segoe UI Semibold", 9), anchor="w")
            c.create_text(70, cy + 8, text=self.cfg["hotkey"], fill=p["fg_muted"], font=("Segoe UI", 8), anchor="w")

        # Language Pill
        lx0, ly0, lx1, ly1 = 180, 12, 228, 36
        self._hitboxes["lang"] = (lx0, ly0, lx1, ly1)
        c.create_rectangle(lx0 + 8, ly0, lx1 - 8, ly1, fill=p["seg_bg"], outline="")
        c.create_oval(lx0, ly0, lx0 + 16, ly1, fill=p["seg_bg"], outline="")
        c.create_oval(lx1 - 16, ly0, lx1, ly1, fill=p["seg_bg"], outline="")
        c.create_text((lx0 + lx1) // 2, cy, text=get_pack(self.cfg["language"]).short, fill=p["fg"], font=("Segoe UI Semibold", 9))

        # Settings Gear
        gx = 248
        self._hitboxes["settings"] = (gx - 12, cy - 12, gx + 12, cy + 12)
        c.create_oval(gx - 5, cy - 5, gx + 5, cy + 5, outline=p["fg_muted"], width=1.6)
        c.create_oval(gx - 1.8, cy - 1.8, gx + 1.8, cy + 1.8, fill=p["fg_muted"], outline="")
        for ang in range(0, 360, 60):
            rad = math.radians(ang)
            c.create_line(
                gx + math.cos(rad) * 5.2, cy + math.sin(rad) * 5.2,
                gx + math.cos(rad) * 7.6, cy + math.sin(rad) * 7.6,
                fill=p["fg_muted"], width=1.6,
            )

        # Hide / Close 'x'
        cx_btn = 276
        self._hitboxes["close"] = (cx_btn - 11, cy - 11, cx_btn + 11, cy + 11)
        c.create_line(cx_btn - 4, cy - 4, cx_btn + 4, cy + 4, fill=p["fg_subtle"], width=1.5)
        c.create_line(cx_btn + 4, cy - 4, cx_btn - 4, cy + 4, fill=p["fg_subtle"], width=1.5)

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
        elif hit == "settings":
            self.open_settings()
        elif hit == "close":
            self._on_capsule_close()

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

    def start_recording(self, ptt_vk: int = 0) -> None:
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

        self._recording = True
        self._ptt_vk = ptt_vk
        self._speech_detected = False
        self._last_voice_ts = time.monotonic()
        self._redraw_capsule()

        if self.cfg.get("sound_cue", True):
            play_sound_cue(start=True)

        self._session_pcm_buf.clear()
        use_dual = (
            bool(self.cfg.get("dual_model_enabled", False))
            and self.dual_daemon is not None
            and is_pack_installed(str(self.cfg.get("secondary_language", "bn")), self.models_dir)
        )
        try:
            if use_dual:
                sec_code = str(self.cfg.get("secondary_language", "bn"))
                self.dual_daemon.start_session(  # type: ignore[union-attr]
                    primary_lang=code,
                    secondary_lang=sec_code,
                    on_partial=lambda txt: self._ui_queue.put(("partial", txt)),
                    on_commit=lambda txt, chosen: self._ui_queue.put(("commit", txt, chosen)),
                    on_error=lambda msg: self._ui_queue.put(("error", msg)),
                )
            elif self.warm_daemon is not None:
                self.warm_daemon.start_session(
                    lang_code=code,
                    on_ready=lambda: None,
                    on_partial=lambda txt: self._ui_queue.put(("partial", txt)),
                    on_commit=lambda txt: self._ui_queue.put(("commit", txt, code)),
                    on_error=lambda msg: self._ui_queue.put(("error", msg)),
                )
            else:
                self.cli_session = TinyASRStreamSession(
                    language=code,
                    models_dir=self.models_dir,
                    on_partial=lambda txt: self._ui_queue.put(("partial", txt)),
                    on_commit=lambda txt: self._ui_queue.put(("commit", txt, code)),
                    on_error=lambda msg: self._ui_queue.put(("error", msg)),
                )
                self.cli_session.start()
        except Exception as exc:
            self._recording = False
            self._redraw_capsule()
            self._show_toast(str(exc), warn=True)
            return

        self.audio_ducker.enabled = bool(self.cfg.get('auto_audio_ducking', True))
        self.noise_filter.reset()
        self.preroll_buf.clear()
        self.audio_ducker.duck()
        if not self._open_audio_stream():
            self.stop_recording(flush=False)

    def _open_audio_stream(self) -> bool:
        try:
            import sounddevice as sd
        except Exception as exc:
            self._show_toast(f"Audio library error: {exc}", warn=True)
            return False

        target_name = self.cfg.get("mic_device", "default")
        for attempt in range(2):
            try:
                dev_idx: Optional[int] = None
                if target_name and target_name != "default":
                    for i, d in enumerate(sd.query_devices()):
                        if d.get("max_input_channels", 0) > 0 and d.get("name") == target_name:
                            dev_idx = i
                            break
                dev_info = sd.query_devices(dev_idx, "input")
                sr = int(dev_info.get("default_samplerate", 16000)) or 16000
                self._audio_rate = sr
                blocksize = max(256, int(sr * (self.cfg.get("chunk_ms", 160) / 1000.0)))

                def _cb(indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
                    if not self._recording:
                        return
                    mono = indata[:, 0] if indata.ndim > 1 else indata
                    rms = float(np.sqrt(np.mean(np.square(mono), dtype=np.float32)))
                    self._rms_level = min(1.0, rms * 11.0)
                    if rms > 0.014:
                        self._speech_detected = True
                        self._last_voice_ts = time.monotonic()
                    pcm = resample_linear_int16(mono, self._audio_rate, 16000)
                    if self.cfg.get("save_training_audio", False) and len(self._session_pcm_buf) < 1_920_000:
                        self._session_pcm_buf.extend(pcm)
                    if self.cfg.get("dual_model_enabled", False) and self.dual_daemon is not None and self.dual_daemon._active:
                        self.dual_daemon.push_pcm16(pcm)
                    elif self.warm_daemon is not None:
                        self.warm_daemon.push_pcm16(pcm)
                    elif self.cli_session is not None:
                        self.cli_session.push_pcm16(pcm)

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
        self._recording = False
        self._ptt_vk = 0
        self._rms_level = 0.0
        self._eq_bars = [0.15] * 7

        if self._audio_stream is not None:
            try:
                self._audio_stream.stop()
                self._audio_stream.close()
            except Exception:
                pass
            self._audio_stream = None

        if self.dual_daemon is not None and self.dual_daemon._active:
            threading.Thread(target=self.dual_daemon.stop_session, args=(flush,), daemon=True).start()
        elif self.warm_daemon is not None:
            threading.Thread(target=self.warm_daemon.stop_session, args=(flush,), daemon=True).start()
        elif self.cli_session is not None:
            sess = self.cli_session
            self.cli_session = None
            threading.Thread(target=sess.stop, args=(flush,), daemon=True).start()

        self.audio_ducker.restore()
        if self.cfg.get("sound_cue", True):
            play_sound_cue(start=False)

        self._hide_preview()
        self._redraw_capsule()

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
                self.root.after(0, lambda o=overlay: self._show_preview_text(o))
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

        tpl = self.clipboard_ring.match_voice_template(raw_text)
        if tpl is not None:
            self.clipboard_ring.push_dictation(tpl.text, language=lang_code)
            self._ui_queue.put(("history_add", tpl.text, lang_code))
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
                self._ui_queue.put(("history_add", res.text, lang_code))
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

    # ── Preview Bubble & Toast ──────────────────────────────────────────────

    def _ensure_preview_win(self) -> None:
        if self.preview_win is not None:
            return
        win = self.tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.withdraw()
        lbl = self.tk.Label(win, text="", font=("Segoe UI", 9), padx=12, pady=6, wraplength=320, justify="left")
        lbl.pack()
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
        ry = self.root.winfo_y() - ph - 8
        if ry < 8:
            ry = self.root.winfo_y() + self.CAPSULE_H + 8
        self.preview_win.geometry(f"+{max(8, rx)}+{ry}")

    def _show_preview_text(self, text: str) -> None:
        if not self.cfg.get("show_live_preview", True) or not text:
            return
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
        # If Settings window is open & visible, display toast cleanly inside Settings status bar
        if (
            self.settings_win is not None
            and self.settings_win.winfo_exists()
            and self._settings_toast_lbl is not None
            and self._settings_toast_lbl.winfo_exists()
        ):
            self._settings_toast_lbl.configure(
                text=text,
                bg=p["warn_bg"] if warn else p["accent_soft"],
                fg=p["warn_fg"] if warn else p["fg"],
            )
            self._settings_toast_lbl.pack(side="bottom", fill="x", padx=20, pady=(0, 10))
            if self._settings_toast_after:
                try:
                    self.settings_win.after_cancel(self._settings_toast_after)
                except Exception:
                    pass
            def _clear_settings_toast() -> None:
                try:
                    if self._settings_toast_lbl and self._settings_toast_lbl.winfo_exists():
                        self._settings_toast_lbl.pack_forget()
                except Exception:
                    pass
            self._settings_toast_after = self.settings_win.after(duration_ms, _clear_settings_toast)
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
                elif kind == "partial":
                    self._show_preview_text(ev[1])
                elif kind == "commit":
                    threading.Thread(target=self._handle_committed_text, args=(ev[1], ev[2]), daemon=True).start()
                elif kind == "history_add":
                    txt, lang_code = ev[1], ev[2]
                    self._history.appendleft(
                        {"time": datetime.now().strftime("%H:%M"), "lang": lang_code.upper(), "text": txt}
                    )
                    if self.settings_win and self._settings_tab == "history":
                        self._render_settings_body()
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
                    self._recent_errors.append(str(ev[1])[:180])
                    if len(self._recent_errors) > 30:
                        self._recent_errors = self._recent_errors[-20:]
                    self.stop_recording(flush=False)
                    self._show_toast(ev[1], warn=True, duration_ms=3500)
                elif kind == "download_done":
                    code, ok, msg = ev[1], ev[2], ev[3]
                    self._downloading_codes.discard(code)
                    if ok:
                        self._show_toast(f"{get_pack(code).name} installed offline")
                        self._preload_active_model()
                    else:
                        self._show_toast(msg, warn=True, duration_ms=3500)
                    if self.settings_win and self._settings_tab == "languages":
                        self._render_settings_body()
        except queue.Empty:
            pass

        if self._recording:
            base = self._rms_level
            now = time.monotonic()
            for i in range(7):
                wave = 0.25 + 0.75 * abs(math.sin(now * 8.0 + i * 0.85))
                target = max(0.16, min(1.0, base * wave + 0.12))
                self._eq_bars[i] = self._eq_bars[i] * 0.55 + target * 0.45
            self._redraw_capsule()

            if self._ptt_vk > 0 and not is_vk_pressed(self._ptt_vk):
                self.stop_recording(flush=True)

            silence_limit = int(self.cfg.get("auto_stop_silence_s", 0) or 0)
            if silence_limit > 0 and self._speech_detected:
                if (time.monotonic() - self._last_voice_ts) >= silence_limit:
                    self.stop_recording(flush=True)

        self.root.after(35, self._tick)

    # ── System Tray ─────────────────────────────────────────────────────────

    def _start_tray(self) -> None:
        def _run_tray() -> None:
            try:
                import pystray

                def _set_profile(prof: str):
                    def _cb(icon, item):
                        self.cfg["dictation_profile"] = prof
                        save_config(self.cfg, self.runtime_paths.config_path)
                        self.root.after(0, lambda p=prof: self._show_toast(f"Profile → {p.capitalize()}", duration_ms=1400))
                    return _cb

                def _set_mic(mic_name: str):
                    def _cb(icon, item):
                        self.cfg["mic_device"] = mic_name
                        save_config(self.cfg, self.runtime_paths.config_path)
                        self.root.after(0, lambda m=mic_name: self._show_toast(f"Mic → {m[:28]}", duration_ms=1600))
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
                        lambda icon, item: self.root.after(0, self.toggle_capsule_visibility),
                        default=True,
                    ),
                    pystray.MenuItem(
                        lambda _: "Stop Meeting Captions (.md)" if self._meeting_mode else "Live Meeting Captions (Loopback)",
                        lambda icon, item: self.root.after(0, self.toggle_meeting_captions),
                    ),
                    pystray.MenuItem("Quick Profile", pystray.Menu(*profile_items)),
                    pystray.MenuItem("Microphone", pystray.Menu(*mic_items)),
                    pystray.MenuItem(
                        lambda _: self.t("tray_settings"),
                        lambda icon, item: self.root.after(0, self.open_settings),
                    ),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem(
                        lambda _: self.t("tray_quit"),
                        lambda icon, item: self.root.after(0, self.quit_app),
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
        try:
            self.audio_ducker.restore()
            self.sys_monitor.stop()
        except Exception:
            pass
        self.stop_recording(flush=False)
        self.hotkey_listener.stop()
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

    # ── 5-Tab Fluent Settings Window ────────────────────────────────────────

    def _apply_win11_titlebar(self, win: Any) -> None:
        """Apply Windows 11 native dark/light title bar & custom app icon."""
        try:
            ico_path = BASE_DIR / "tinyasr.ico"
            if not ico_path.exists() and getattr(sys, "_MEIPASS", None):
                ico_path = Path(sys._MEIPASS) / "tinyasr.ico"
            if IS_WINDOWS and ico_path.exists():
                win.iconbitmap(default=str(ico_path))
        except Exception:
            pass
        if not IS_WINDOWS:
            return
        try:
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            if not hwnd:
                hwnd = win.winfo_id()
            is_dark = self.cfg.get("theme", "graphite") not in ("paper", "sand")
            val = ctypes.c_int(1 if is_dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

    def _on_settings_mousewheel(self, event: Any) -> None:
        canvas = self._settings_canvas
        if not canvas or not canvas.winfo_exists():
            return
        if getattr(event, "num", None) == 4:
            canvas.yview_scroll(-3, "units")
        elif getattr(event, "num", None) == 5:
            canvas.yview_scroll(3, "units")
        elif getattr(event, "delta", 0):
            step = int(-1 * (event.delta / 120))
            if step == 0:
                step = -1 if event.delta > 0 else 1
            canvas.yview_scroll(step * 3, "units")

    def open_settings(self, tab: Optional[str] = None) -> None:
        if tab:
            self._settings_tab = tab
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            self._render_settings_window()
            return

        win = self.tk.Toplevel(self.root)
        win.title(self.t("settings_title"))
        win.geometry("880x640")
        win.minsize(720, 520)
        win.resizable(True, True)
        win.protocol("WM_DELETE_WINDOW", self._close_settings)
        self.settings_win = win
        self._apply_win11_titlebar(win)
        self._render_settings_window()

    def _close_settings(self) -> None:
        self._recording_hk_field = None
        self._settings_canvas = None
        self._settings_toast_lbl = None
        self._lang_list_frame = None
        if self.settings_win is not None:
            self.settings_win.destroy()
            self.settings_win = None

    def _render_settings_window(self) -> None:
        win = self.settings_win
        if not win or not win.winfo_exists():
            return
        for child in win.winfo_children():
            child.destroy()

        from tkinter import ttk
        p = self.palette
        win.title(self.t("settings_title"))
        win.configure(bg=p["win_bg"])
        self._apply_win11_titlebar(win)

        # Sleek theme-matched scrollbar style
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TinyASR.Vertical.TScrollbar",
            background=p["btn_bg"],
            troughcolor=p["win_bg"],
            bordercolor=p["win_bg"],
            arrowcolor=p["fg_muted"],
            lightcolor=p["btn_bg"],
            darkcolor=p["btn_bg"],
            gripcount=0,
            width=10,
        )
        style.map("TinyASR.Vertical.TScrollbar", background=[("active", p["accent"])])

        shell = self.tk.Frame(win, bg=p["win_bg"])
        shell.pack(fill="both", expand=True)

        # Clean Left Sidebar Navigation
        sidebar = self.tk.Frame(shell, bg=p["sidebar_bg"], width=188)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        self.tk.Label(
            sidebar, text="TinyASR", font=("Segoe UI Semibold", 13),
            fg=p["fg"], bg=p["sidebar_bg"], anchor="w", padx=20, pady=20,
        ).pack(fill="x")

        tabs = [
            ("home", self.t("tab_home")),
            ("languages", self.t("tab_languages")),
            ("tools", self.t("tab_tools")),
            ("rules", self.t("tab_rules")),
            ("settings", self.t("tab_settings")),
        ]
        for key, label in tabs:
            active = self._settings_tab == key
            self.tk.Button(
                sidebar,
                text=label,
                font=("Segoe UI Semibold" if active else "Segoe UI", 9),
                fg=p["fg"] if active else p["fg_muted"],
                bg=p["accent_soft"] if active else p["sidebar_bg"],
                activebackground=p["accent_soft"],
                activeforeground=p["fg"],
                bd=0, anchor="w", padx=18, pady=10, cursor="hand2",
                command=lambda k=key: self._switch_settings_tab(k),
            ).pack(fill="x", padx=10, pady=3)

        self.tk.Label(
            sidebar, text=f"v{APP_VERSION} · Offline", font=("Segoe UI", 8),
            fg=p["fg_subtle"], bg=p["sidebar_bg"], anchor="w", padx=20, pady=16,
        ).pack(side="bottom", fill="x")

        self.tk.Frame(shell, bg=p["card_border"], width=1).pack(side="left", fill="y")

        # Right main column: scrollable content + inline anchored status toast bar
        right_col = self.tk.Frame(shell, bg=p["win_bg"])
        right_col.pack(side="left", fill="both", expand=True)

        self._settings_toast_lbl = self.tk.Label(
            right_col, text="", font=("Segoe UI Semibold", 9),
            bg=p["accent_soft"], fg=p["fg"], anchor="w", padx=14, pady=8,
        )

        scroll_wrap = self.tk.Frame(right_col, bg=p["win_bg"])
        scroll_wrap.pack(side="top", fill="both", expand=True)

        canvas = self.tk.Canvas(scroll_wrap, bg=p["win_bg"], highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(scroll_wrap, orient="vertical", command=canvas.yview, style="TinyASR.Vertical.TScrollbar")
        body_holder = self.tk.Frame(canvas, bg=p["win_bg"])

        body_win_id = canvas.create_window((0, 0), window=body_holder, anchor="nw")
        body_holder.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(body_win_id, width=max(420, e.width)))
        canvas.configure(yscrollcommand=sb.set)

        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y", padx=(0, 2), pady=4)
        self._settings_canvas = canvas

        # Bind MouseWheel globally on this Settings window so scrolling works over EVERY child widget
        win.bind("<MouseWheel>", self._on_settings_mousewheel)
        win.bind("<Button-4>", self._on_settings_mousewheel)
        win.bind("<Button-5>", self._on_settings_mousewheel)

        self._settings_body = self.tk.Frame(body_holder, bg=p["win_bg"])
        self._settings_body.pack(fill="both", expand=True, padx=24, pady=18)
        self._render_settings_body()

    def _switch_settings_tab(self, tab_key: str) -> None:
        self._recording_hk_field = None
        self._settings_tab = tab_key
        self._render_settings_window()

    def _render_settings_body(self) -> None:
        if not hasattr(self, "_settings_body") or not self._settings_body.winfo_exists():
            return
        for child in self._settings_body.winfo_children():
            child.destroy()

        if self._settings_tab == "home":
            self._build_tab_home(self._settings_body)
        elif self._settings_tab == "languages":
            self._build_tab_languages(self._settings_body)
        elif self._settings_tab == "tools":
            self._build_tab_dropzone(self._settings_body)
        elif self._settings_tab == "rules":
            self._build_tab_memory(self._settings_body)
        elif self._settings_tab in ("settings", "general"):
            self._build_tab_general(self._settings_body)
        elif self._settings_tab == "voice":
            self._build_tab_voice(self._settings_body)
        elif self._settings_tab == "auto":
            self._build_tab_automation(self._settings_body)
        elif self._settings_tab == "history":
            self._build_tab_history(self._settings_body)

    def _section_label(self, parent: Any, text: str) -> None:
        p = self.palette
        self.tk.Label(
            parent, text=text.upper(), font=("Segoe UI Semibold", 8), fg=p["fg_subtle"], bg=p["win_bg"], anchor="w"
        ).pack(fill="x", pady=(6, 4))

    def _card(self, parent: Any) -> Any:
        p = self.palette
        frame = self.tk.Frame(
            parent, bg=p["card_bg"], highlightbackground=p["card_border"], highlightthickness=1, padx=12, pady=8
        )
        frame.pack(fill="x", pady=(0, 8))
        return frame

    def _build_tab_general(self, body: Any) -> None:
        p = self.palette
        self._section_label(body, self.t("sec_appearance"))
        c1 = self._card(body)

        r1 = self.tk.Frame(c1, bg=p["card_bg"])
        r1.pack(fill="x", pady=4)
        self.tk.Label(r1, text=self.t("lbl_ui_lang"), font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        for code, lbl in (("bn", "বাংলা"), ("en", "English")):
            active = self.cfg["ui_language"] == code
            self.tk.Button(
                r1, text=lbl, font=("Segoe UI Semibold" if active else "Segoe UI", 8),
                bg=p["accent"] if active else p["btn_bg"], fg="#FFFFFF" if active else p["fg"],
                bd=0, padx=10, pady=4, cursor="hand2", command=lambda c=code: self._set_ui_lang(c),
            ).pack(side="right", padx=(6, 0))

        r2 = self.tk.Frame(c1, bg=p["card_bg"])
        r2.pack(fill="x", pady=4)
        self.tk.Label(r2, text=self.t("lbl_theme"), font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        for th in ("midnight", "sand", "nordic", "paper", "graphite"):
            active = self.cfg["theme"] == th
            self.tk.Button(
                r2, text=THEMES[th]["label"], font=("Segoe UI Semibold" if active else "Segoe UI", 8),
                bg=p["accent"] if active else p["btn_bg"], fg=p["accent_fg"] if active else p["fg"],
                bd=0, padx=8, pady=4, cursor="hand2", command=lambda t_=th: self._set_theme(t_),
            ).pack(side="right", padx=(4, 0))

        self._add_toggle_row(
            c1,
            "Auto-sync OS Dark / Light theme",
            "Automatically switch between Graphite (Dark) and Warm Paper (Light)",
            bool(self.cfg.get("auto_sync_system_theme", False)),
            self._toggle_auto_sync_theme,
        )

        self._section_label(body, self.t("sec_system"))
        c2 = self._card(body)
        self._add_toggle_row(c2, self.t("lbl_startup"), self.t("desc_startup"), self.cfg["launch_at_startup"], self._toggle_startup)
        self._add_toggle_row(c2, self.t("lbl_bg"), self.t("desc_bg"), self.cfg["run_in_background"], lambda v: self._set_cfg("run_in_background", v))
        self._add_toggle_row(c2, self.t("lbl_edge_snap"), "", self.cfg.get("edge_snap", True), lambda v: self._set_cfg("edge_snap", v))
        self._add_toggle_row(
            c2,
            "Private / Incognito dictation mode",
            "Pause History, Stats & Clipboard Ring while typing sensitive info",
            bool(self.cfg.get("incognito_mode", False)),
            lambda v: self._set_cfg("incognito_mode", v),
        )
        self._add_toggle_row(
            c2,
            "Mini-Dot floating capsule mode",
            "Shrink capsule to a compact minimal corner dot",
            str(self.cfg.get("capsule_mode", "pill")) == "mini_dot",
            lambda v: self._set_cfg("capsule_mode", "mini_dot" if v else "pill"),
        )
        self._add_toggle_row(
            c2,
            "App-specific auto-profile switching",
            "VS Code -> Code, Outlook/Gmail -> Email, WhatsApp/Slack -> Chat",
            bool(self.cfg.get("app_auto_profile", True)),
            lambda v: self._set_cfg("app_auto_profile", v),
        )
        self._add_toggle_row(
            c2,
            "Voice cursor navigation & editing",
            "Say 'delete last word', 'select all', 'copy all', or 'শেষ শব্দ মুছো'",
            bool(self.cfg.get("voice_cursor_edit", True)),
            lambda v: self._set_cfg("voice_cursor_edit", v),
        )
        self._add_toggle_row(
            c2,
            "Safe Terminal / CLI voice commands",
            "Types allowlisted commands ('git status', 'run tests') without pressing Enter",
            bool(self.cfg.get("cli_voice_commands", False)),
            lambda v: self._set_cfg("cli_voice_commands", v),
        )
        self._add_toggle_row(
            c2,
            "Enable custom plugins/ folder & mic clipping alerts",
            "Loads plugins/*.py safely and warns on mic audio clipping",
            bool(self.cfg.get("plugins_enabled", True)),
            lambda v: self._set_cfg("plugins_enabled", v),
        )

        self._section_label(body, self.t("sec_typing"))
        c3 = self._card(body)
        rt = self.tk.Frame(c3, bg=p["card_bg"])
        rt.pack(fill="x", pady=4)
        self.tk.Label(rt, text=self.t("lbl_typing_mode"), font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        for mode, lbl in (("sendinput", self.t("mode_sendinput")), ("clipboard", self.t("mode_clipboard"))):
            active = self.cfg["typing_mode"] == mode
            self.tk.Button(
                rt, text=lbl, font=("Segoe UI Semibold" if active else "Segoe UI", 8),
                bg=p["accent"] if active else p["btn_bg"], fg="#FFFFFF" if active else p["fg"],
                bd=0, padx=10, pady=4, cursor="hand2", command=lambda m=mode: self._set_typing_mode(m),
            ).pack(side="right", padx=(6, 0))
        self._add_toggle_row(c3, self.t("lbl_auto_space"), "", self.cfg["auto_space"], self._set_auto_space)
        self._add_toggle_row(c3, self.t("lbl_live_preview"), "", self.cfg["show_live_preview"], lambda v: self._set_cfg("show_live_preview", v))

    def _build_tab_voice(self, body: Any) -> None:
        p = self.palette
        self._section_label(body, self.t("sec_dictation"))
        c1 = self._card(body)

        r1 = self.tk.Frame(c1, bg=p["card_bg"])
        r1.pack(fill="x", pady=4)
        self.tk.Label(r1, text=self.t("lbl_dict_mode"), font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        for mode, lbl in (("push_to_talk", self.t("dict_ptt")), ("toggle", self.t("dict_toggle"))):
            active = self.cfg["dictation_mode"] == mode
            self.tk.Button(
                r1, text=lbl, font=("Segoe UI Semibold" if active else "Segoe UI", 8),
                bg=p["accent"] if active else p["btn_bg"], fg="#FFFFFF" if active else p["fg"],
                bd=0, padx=9, pady=4, cursor="hand2", command=lambda m=mode: self._set_cfg("dictation_mode", m),
            ).pack(side="right", padx=(6, 0))

        r2 = self.tk.Frame(c1, bg=p["card_bg"])
        r2.pack(fill="x", pady=4)
        self.tk.Label(r2, text=self.t("lbl_auto_stop"), font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        for sec in (5, 3, 2, 0):
            active = int(self.cfg.get("auto_stop_silence_s", 0)) == sec
            self.tk.Button(
                r2, text=self.t("off") if sec == 0 else f"{sec}s",
                font=("Segoe UI Semibold" if active else "Segoe UI", 8),
                bg=p["accent"] if active else p["btn_bg"], fg="#FFFFFF" if active else p["fg"],
                bd=0, padx=9, pady=4, cursor="hand2", command=lambda s=sec: self._set_cfg("auto_stop_silence_s", s),
            ).pack(side="right", padx=(5, 0))

        self._add_toggle_row(
            c1,
            "Hands-free Auto-Pause mode",
            "Auto-start on speech and auto-commit after 1.8s silence (zero extra models)",
            bool(self.cfg.get("hands_free_enabled", False)),
            lambda v: self._set_cfg("hands_free_enabled", v),
        )
        self._add_toggle_row(
            c1,
            "Spreadsheet / Form Entry Mode (Excel & Sheets)",
            "Say 'next cell' (Tab), 'previous cell' (Shift+Tab), 'next row' (Enter), or 'পরের ঘর'",
            bool(self.cfg.get("spreadsheet_entry_mode", False)),
            lambda v: self._set_cfg("spreadsheet_entry_mode", v),
        )
        self._add_toggle_row(
            c1,
            "Require wake word in hands-free mode",
            "Say 'start typing', 'dictate', or 'টাইপ করো' before speaking",
            bool(self.cfg.get("hands_free_wake_word", False)),
            lambda v: self._set_cfg("hands_free_wake_word", v),
        )
        self._add_toggle_row(c1, self.t("lbl_sound_cue"), "", self.cfg.get("sound_cue", True), lambda v: self._set_cfg("sound_cue", v))

        rm = self.tk.Frame(c1, bg=p["card_bg"])
        rm.pack(fill="x", pady=(6, 2))
        self.tk.Label(rm, text=self.t("lbl_mic"), font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        mics = [self.t("mic_default")] + list_input_microphones()
        cur_mic = self.cfg.get("mic_device", "default")
        var = self.tk.StringVar(value=self.t("mic_default") if cur_mic == "default" else cur_mic)
        om = self.tk.OptionMenu(
            rm, var, *mics,
            command=lambda val: self._set_cfg("mic_device", "default" if val == self.t("mic_default") else val, False),
        )
        om.configure(bg=p["btn_bg"], fg=p["fg"], highlightthickness=0, bd=0, font=("Segoe UI", 8))
        om.pack(side="right")
        cal_row = self.tk.Frame(c1, bg=p["card_bg"])
        cal_row.pack(fill="x", pady=(6, 2))
        cal_status = self.tk.StringVar(value=f"Hands-free threshold: {self.cfg.get('hands_free_speech_rms', 0.022):.4f}")
        self.tk.Label(cal_row, textvariable=cal_status, font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(side="left")
        def _run_cal() -> None:
            cal_status.set("Stay quiet for 5s... measuring room noise")
            def _worker() -> None:
                try:
                    res = run_live_mic_calibration(duration_s=5.0, device=self.cfg.get("mic_device", "default"))
                    self.cfg["hands_free_speech_rms"] = res.recommended_threshold
                    self.cfg["noise_filter"] = res.recommended_noise_filter
                    self.hands_free.speech_rms_threshold = res.recommended_threshold
                    save_config(self.cfg, self.runtime_paths.config_path)
                    self.root.after(0, lambda s=res.summary: cal_status.set(s))
                except Exception as exc:
                    self.root.after(0, lambda e=str(exc): cal_status.set(f"Calibration failed: {e}"))
            threading.Thread(target=_worker, daemon=True).start()
        self.tk.Button(
            cal_row, text="Calibrate Mic (5s)", font=("Segoe UI Semibold", 8),
            bg=p["btn_bg"], fg=p["fg"], bd=0, padx=10, pady=3, cursor="hand2",
            command=_run_cal,
        ).pack(side="right")

        self._section_label(body, self.t("sec_shortcuts"))
        c2 = self._card(body)
        self.tk.Label(c2, text=self.t("hk_hint"), font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(fill="x", pady=(0, 8))
        for field, label in (("hotkey", self.t("lbl_hk_dictate")), ("switch_lang_hotkey", self.t("lbl_hk_switch"))):
            row = self.tk.Frame(c2, bg=p["card_bg"])
            row.pack(fill="x", pady=5)
            self.tk.Label(row, text=label, font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
            is_rec = self._recording_hk_field == field
            self.tk.Button(
                row, text=self.t("press_keys") if is_rec else self.cfg[field],
                font=("Segoe UI Semibold", 9), bg=p["accent"] if is_rec else p["btn_bg"],
                fg="#FFFFFF" if is_rec else p["fg"], bd=0, padx=14, pady=5, cursor="hand2",
                command=lambda f=field: self._begin_hotkey_record(f),
            ).pack(side="right")

    def _build_tab_automation(self, body: Any) -> None:
        p = self.palette
        self._section_label(body, "Custom Voice Macros & App Launcher (TinyASR-Only)")
        cm = self._card(body)
        self._add_toggle_row(
            cm,
            "Enable offline voice macros",
            "Say 'open calculator', 'open browser', 'lock screen', 'volume up/down', or custom phrases",
            bool(self.cfg.get("voice_macros_enabled", True)),
            lambda v: self._set_cfg("voice_macros_enabled", v),
        )
        for mc in self.macros.list_macros()[:8]:
            mrow = self.tk.Frame(cm, bg=p["card_bg"])
            mrow.pack(fill="x", pady=1)
            self.tk.Label(mrow, text=f"'{mc.trigger}' -> {mc.target}", font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(side="left")
            self.tk.Button(
                mrow, text="Remove", font=("Segoe UI", 7), bg=p["btn_bg"], fg=p["fg_muted"],
                bd=0, padx=6, pady=1, cursor="hand2",
                command=lambda tr=mc.trigger: (self.macros.remove_macro(tr), self._render_settings_body()),
            ).pack(side="right")
        add_m_row = self.tk.Frame(cm, bg=p["card_bg"])
        add_m_row.pack(fill="x", pady=(6, 2))
        m_trig_var = self.tk.StringVar()
        m_targ_var = self.tk.StringVar()
        self.tk.Entry(add_m_row, textvariable=m_trig_var, width=16, font=("Segoe UI", 8), bg=p["win_bg"], fg=p["fg"], insertbackground=p["fg"], relief="flat").pack(side="left", padx=(0, 4))
        self.tk.Entry(add_m_row, textvariable=m_targ_var, width=26, font=("Segoe UI", 8), bg=p["win_bg"], fg=p["fg"], insertbackground=p["fg"], relief="flat").pack(side="left", fill="x", expand=True, padx=(0, 4))
        def _do_add_macro() -> None:
            tr, tg = m_trig_var.get().strip(), m_targ_var.get().strip()
            if tr and tg:
                atype = "open_url" if tg.startswith(("http://", "https://")) else "open_app"
                try:
                    self.macros.add_macro(tr, atype, tg)
                    self._render_settings_body()
                except Exception:
                    pass
        self.tk.Button(
            add_m_row, text="+ Add Macro", font=("Segoe UI Semibold", 8),
            bg=p["accent"], fg="#FFFFFF", bd=0, padx=8, pady=3, cursor="hand2",
            command=_do_add_macro,
        ).pack(side="right")
        self._add_toggle_row(
            cm,
            "Smart numbers & currency formatting (EN + BN)",
            "'পাঁচ হাজার টাকা' -> '৫,০০০ টাকা', 'five hundred dollars' -> '$500'",
            bool(self.cfg.get("number_formatting", True)),
            lambda v: self._set_cfg("number_formatting", v),
        )
        self._add_toggle_row(
            cm,
            "Voice symbols & chat shortcuts",
            "'check mark' -> '✓', 'arrow right' -> '→', 'smile emoji' -> '😊'",
            bool(self.cfg.get("voice_symbols_enabled", False)),
            lambda v: self._set_cfg("voice_symbols_enabled", v),
        )
        self._add_toggle_row(
            cm,
            "Profanity / sensitive word masking (***)",
            "Automatically mask sensitive words during meetings or streams",
            bool(self.cfg.get("profanity_masking", False)),
            lambda v: self._set_cfg("profanity_masking", v),
        )
        self._section_label(body, self.t("sec_smart"))
        c1 = self._card(body)
        self._add_toggle_row(c1, self.t("lbl_voice_cmds"), "", self.cfg.get("voice_commands", True), lambda v: self._set_cfg("voice_commands", v))
        self._add_toggle_row(c1, self.t("lbl_auto_fmt"), "", self.cfg.get("smart_auto_format", True), lambda v: self._set_cfg("smart_auto_format", v))
        self._add_toggle_row(c1, self.t("lbl_ollama"), "", self.cfg.get("ollama_enabled", False), lambda v: self._set_cfg("ollama_enabled", v))

        if self.cfg.get("ollama_enabled", False):
            ro = self.tk.Frame(c1, bg=p["card_bg"])
            ro.pack(fill="x", pady=(4, 2))
            self.tk.Label(ro, text=self.t("lbl_ollama_model"), font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"]).pack(side="left")
            mod_var = self.tk.StringVar(value=self.cfg.get("ollama_model", "llama3.2:1b"))
            ent = self.tk.Entry(ro, textvariable=mod_var, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=20)
            ent.pack(side="right", padx=(6, 0), ipady=3)
            ent.bind("<FocusOut>", lambda e: self._set_cfg("ollama_model", mod_var.get().strip() or "llama3.2:1b", False))

        # Per-App Auto Language Switch
        self._section_label(body, self.t("sec_per_app"))
        c2 = self._card(body)
        self.tk.Label(c2, text=self.t("per_app_hint"), font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(fill="x", pady=(0, 6))
        add_r = self.tk.Frame(c2, bg=p["card_bg"])
        add_r.pack(fill="x", pady=(0, 6))
        app_ent = self.tk.Entry(add_r, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=22)
        app_ent.insert(0, "whatsapp.exe")
        app_ent.pack(side="left", ipady=3, padx=(0, 6))
        lang_ent = self.tk.Entry(add_r, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=8)
        lang_ent.insert(0, "bn")
        lang_ent.pack(side="left", ipady=3, padx=(0, 6))
        self.tk.Button(
            add_r, text=self.t("btn_add"), font=("Segoe UI Semibold", 8), bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=3, cursor="hand2",
            command=lambda: self._add_per_app_rule(app_ent.get(), lang_ent.get()),
        ).pack(side="left")

        for exe_name, code in list(self.cfg.get("per_app_languages", {}).items()):
            rr = self.tk.Frame(c2, bg=p["card_bg"])
            rr.pack(fill="x", pady=2)
            self.tk.Label(rr, text=f"{exe_name}  ->  {get_pack(code).name} ({code})", font=("Segoe UI", 8), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
            self.tk.Button(
                rr, text="x", font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["danger"], bd=0, padx=6, cursor="hand2",
                command=lambda k=exe_name: self._del_per_app_rule(k),
            ).pack(side="right")

        # Custom Snippets
        self._section_label(body, self.t("sec_snippets"))
        c3 = self._card(body)
        self.tk.Label(c3, text=self.t("snippets_hint"), font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(fill="x", pady=(0, 6))
        add_s = self.tk.Frame(c3, bg=p["card_bg"])
        add_s.pack(fill="x", pady=(0, 6))
        trig_ent = self.tk.Entry(add_s, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=18)
        trig_ent.insert(0, "next js")
        trig_ent.pack(side="left", ipady=3, padx=(0, 6))
        rep_ent = self.tk.Entry(add_s, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=20)
        rep_ent.insert(0, "Next.js")
        rep_ent.pack(side="left", ipady=3, padx=(0, 6))
        self.tk.Button(
            add_s, text=self.t("btn_add"), font=("Segoe UI Semibold", 8), bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=3, cursor="hand2",
            command=lambda: self._add_snippet(trig_ent.get(), rep_ent.get()),
        ).pack(side="left")

        for trig, rep in list(self.cfg.get("snippets", {}).items()):
            rs = self.tk.Frame(c3, bg=p["card_bg"])
            rs.pack(fill="x", pady=2)
            self.tk.Label(rs, text=f'"{trig}"  ->  "{rep}"', font=("Segoe UI", 8), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
            self.tk.Button(
                rs, text="x", font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["danger"], bd=0, padx=6, cursor="hand2",
                command=lambda k=trig: self._del_snippet(k),
            ).pack(side="right")

    def _add_per_app_rule(self, exe: str, code: str) -> None:
        exe_clean = exe.strip().lower()
        code_clean = code.strip()
        if exe_clean and code_clean in PACK_BY_CODE:
            self.cfg["per_app_languages"][exe_clean] = code_clean
            save_config(self.cfg, self.runtime_paths.config_path)
            self._render_settings_body()

    def _del_per_app_rule(self, exe: str) -> None:
        self.cfg["per_app_languages"].pop(exe, None)
        save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _add_snippet(self, trig: str, rep: str) -> None:
        t_clean, r_clean = trig.strip(), rep.strip()
        if t_clean and r_clean:
            self.cfg["snippets"][t_clean] = r_clean
            save_config(self.cfg, self.runtime_paths.config_path)
            self._render_settings_body()

    def _del_snippet(self, trig: str) -> None:
        self.cfg["snippets"].pop(trig, None)
        save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _begin_hotkey_record(self, field: str) -> None:
        self._recording_hk_field = field
        self._render_settings_body()
        if self.settings_win:
            self.settings_win.bind("<KeyPress>", self._on_hotkey_keypress)
            self.settings_win.focus_force()

    def _on_hotkey_keypress(self, event: Any) -> None:
        if not self._recording_hk_field:
            return
        if event.keysym == "Escape":
            self._recording_hk_field = None
            if self.settings_win:
                self.settings_win.unbind("<KeyPress>")
            self._render_settings_body()
            return
        formatted = format_tk_key_event(event.keysym, event.state)
        if not formatted:
            return
        field = self._recording_hk_field
        self._recording_hk_field = None
        if self.settings_win:
            self.settings_win.unbind("<KeyPress>")
        self.cfg[field] = formatted
        save_config(self.cfg, self.runtime_paths.config_path)
        self.hotkey_listener.update_hotkeys(self.cfg["hotkey"], self.cfg["switch_lang_hotkey"])
        self._redraw_capsule()
        self._render_settings_body()


    def _build_tab_memory(self, body: Any) -> None:
        p = self.palette
        stats = self.trainer.get_stats()

        # 1. Personal Lexicon (Name, Email, Brand — works in ALL languages)
        self._section_label(body, "Personal Lexicon (Works Across All Languages)")
        c1 = self._card(body)
        self.tk.Label(
            c1,
            text="Teach your name, email, or custom spellings once — kept 100% private & never shared.",
            font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w",
        ).pack(fill="x", pady=(0, 5))
        r1 = self.tk.Frame(c1, bg=p["card_bg"])
        r1.pack(fill="x", pady=(0, 5))
        e_alias = self.tk.Entry(r1, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=20)
        e_alias.insert(0, "my email")
        e_alias.pack(side="left", ipady=3, padx=(0, 6))
        e_val = self.tk.Entry(r1, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=24)
        e_val.insert(0, "you@example.com")
        e_val.pack(side="left", ipady=3, padx=(0, 6))
        self.tk.Button(
            r1, text="Teach", font=("Segoe UI Semibold", 8), bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=3, cursor="hand2",
            command=lambda: self._teach_personal(e_alias.get(), e_val.get()),
        ).pack(side="left")

        for alias, exact in list(self.memory.personal_lexicon.items())[:5]:
            rr = self.tk.Frame(c1, bg=p["card_bg"])
            rr.pack(fill="x", pady=1)
            self.tk.Label(rr, text=f"{alias}  ->  {exact}", font=("Segoe UI", 8), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
            self.tk.Button(
                rr, text="x", font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["danger"], bd=0, padx=6, cursor="hand2",
                command=lambda a=alias: self._remove_personal(a),
            ).pack(side="right")

        # 2. Spelling Memory, Dual-Model Bilingual Mode & Local Training
        self._section_label(body, f"Spelling Memory & Local Training ({stats['corrections']} rules · {stats['samples']} samples)")
        c2 = self._card(body)
        self._add_toggle_row(
            c2, "Experimental Dual-Model Bilingual Mode",
            f"Run {self.cfg['language'].upper()} + {str(self.cfg.get('secondary_language','bn')).upper()} in parallel (uses ~120 MB RAM)",
            bool(self.cfg.get("dual_model_enabled", False)),
            lambda v: self._set_cfg("dual_model_enabled", v),
        )
        self._add_toggle_row(
            c2, "Save local WAV clips for TinyASR fine-tuning",
            "Stored only in user_data/training/ on your PC (never uploaded)",
            bool(self.cfg.get("save_training_audio", False)),
            lambda v: self._set_cfg("save_training_audio", v),
        )
        rc = self.tk.Frame(c2, bg=p["card_bg"])
        rc.pack(fill="x", pady=(4, 4))
        e_wrong = self.tk.Entry(rc, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=20)
        e_wrong.insert(0, "wrong word")
        e_wrong.pack(side="left", ipady=3, padx=(0, 6))
        e_right = self.tk.Entry(rc, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0, font=("Segoe UI", 9), width=22)
        e_right.insert(0, "Correct Spelling")
        e_right.pack(side="left", ipady=3, padx=(0, 6))
        self.tk.Button(
            rc, text="Fix & Learn", font=("Segoe UI Semibold", 8), bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=3, cursor="hand2",
            command=lambda: self._teach_spelling(e_wrong.get(), e_right.get()),
        ).pack(side="left")

        # 3. Opt-In Community Consent Form
        self._section_label(body, "Optional GitHub Community Contribution (Opt-In Consent)")
        c3 = self._card(body)
        self._add_toggle_row(
            c3, "I consent to share anonymized spelling/bilingual pairs on GitHub",
            "Emails, phones & Personal Lexicon are automatically stripped before sharing",
            bool(self.cfg.get("community_consent_given", False)),
            lambda v: self._set_cfg("community_consent_given", v),
        )
        self.tk.Button(
            c3,
            text="Review & Contribute Anonymized Data to GitHub",
            font=("Segoe UI Semibold", 8),
            bg=p["accent"] if self.cfg.get("community_consent_given", False) else p["btn_bg"],
            fg="#FFFFFF" if self.cfg.get("community_consent_given", False) else p["fg_muted"],
            bd=0, padx=12, pady=5, cursor="hand2",
            command=self._contribute_to_github,
        ).pack(anchor="w", pady=(4, 2))

        # 4. 1-Click Auto-Update (GitHub Releases)
        self._section_label(body, f"1-Click Auto-Update (Current: v{APP_VERSION})")
        c4 = self._card(body)
        ru = self.tk.Frame(c4, bg=p["card_bg"])
        ru.pack(fill="x", pady=2)
        status_txt = self._update_status or f"Repo: {self.cfg.get('github_repo', GITHUB_REPO)}"
        self.tk.Label(ru, text=status_txt, font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"]).pack(side="left")
        if self._update_info and self._update_info.update_available and self._update_info.download_url:
            self.tk.Button(
                ru, text=f"Install v{self._update_info.latest_version}", font=("Segoe UI Semibold", 8),
                bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=4, cursor="hand2",
                command=self._install_update_now,
            ).pack(side="right", padx=(6, 0))
        self.tk.Button(
            ru, text="Check Updates", font=("Segoe UI Semibold", 8),
            bg=p["btn_bg"], fg=p["fg"], bd=0, padx=10, pady=4, cursor="hand2",
            command=lambda: threading.Thread(target=self._check_updates_bg, args=(False,), daemon=True).start(),
        ).pack(side="right")

    def _teach_personal(self, alias: str, val: str) -> None:
        self.memory.teach_personal_term(alias, val)
        self._show_toast(f"Learned personal term: {val}")
        self._render_settings_body()

    def _remove_personal(self, alias: str) -> None:
        self.memory.remove_personal_term(alias)
        self._render_settings_body()

    def _teach_spelling(self, wrong: str, right: str) -> None:
        if wrong.strip() and right.strip():
            self.trainer.record_training_sample(
                raw_asr=wrong,
                corrected_text=right,
                primary_lang=self.cfg["language"],
                secondary_lang=self.cfg.get("secondary_language") if self.cfg.get("dual_model_enabled") else None,
                pcm16_bytes=bytes(self._session_pcm_buf) if self.cfg.get("save_training_audio") else None,
                save_audio=bool(self.cfg.get("save_training_audio", False)),
            )
            self._show_toast(f"Learned spelling: {wrong} -> {right}")
            self._render_settings_body()

    def _contribute_to_github(self) -> None:
        if not self.cfg.get("community_consent_given", False):
            self._show_toast("Please enable the Consent toggle first.", warn=True)
            return
        try:
            self.trainer.open_github_contribution(
                consent_given=True,
                repo=str(self.cfg.get("github_repo", GITHUB_REPO)),
            )
            self._show_toast("Opened GitHub contribution preview in browser")
        except Exception as exc:
            self._show_toast(str(exc), warn=True)

    def _check_updates_bg(self, silent: bool = False) -> None:
        try:
            info = check_for_updates(repo=str(self.cfg.get("github_repo", GITHUB_REPO)), current_version=APP_VERSION)
            self._update_info = info
            if info.update_available:
                self._update_status = f"Update available: v{info.latest_version}"
                self._ui_queue.put(("toast", f"TinyASR v{info.latest_version} available — open Settings to update", False))
            elif not silent:
                self._update_status = f"You are up to date (v{APP_VERSION})"
        except Exception as exc:
            if not silent:
                self._update_status = f"Update check failed: {exc}"
        if not silent:
            self.root.after(0, self._render_settings_body)

    def _install_update_now(self) -> None:
        info = self._update_info
        if not info or not info.download_url:
            return

        def _worker() -> None:
            try:
                extracted = download_and_stage_update(info.download_url)
                if apply_windows_update_and_restart(extracted, BASE_DIR):
                    self.root.after(0, self.quit_app)
                else:
                    self._ui_queue.put(("toast", f"Update staged at {extracted}", False))
            except Exception as exc:
                self._ui_queue.put(("toast", f"Update failed: {exc}", True))

        threading.Thread(target=_worker, daemon=True).start()

    def _build_tab_languages(self, body: Any) -> None:
        p = self.palette
        self._section_label(body, self.t("sec_lang_mgr"))
        self.tk.Label(
            body, text=self.t("lang_mgr_desc"), font=("Segoe UI", 9),
            fg=p["fg_muted"], bg=p["win_bg"], anchor="w",
        ).pack(fill="x", pady=(0, 10))

        # Persistent Live Search Bar (never destroyed while typing!)
        search_box = self.tk.Frame(body, bg=p["input_bg"], highlightbackground=p["card_border"], highlightthickness=1)
        search_box.pack(fill="x", pady=(0, 12))
        self.tk.Label(
            search_box, text="Search:", font=("Segoe UI", 9),
            fg=p["fg_muted"], bg=p["input_bg"], padx=10,
        ).pack(side="left")
        search_var = self.tk.StringVar(value=self._lang_search_query)
        s_ent = self.tk.Entry(
            search_box, textvariable=search_var, bg=p["input_bg"], fg=p["fg"],
            insertbackground=p["fg"], bd=0, font=("Segoe UI", 9),
        )
        s_ent.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 10))
        s_ent.bind("<KeyRelease>", lambda e: self._on_lang_search(search_var.get()))

        # Responsive full-width container (uses the main Settings scroll canvas, zero clipping!)
        outer = self.tk.Frame(body, bg=p["card_bg"], highlightbackground=p["card_border"], highlightthickness=1)
        outer.pack(fill="both", expand=True)
        self._lang_list_frame = outer
        self._populate_lang_rows()

    def _populate_lang_rows(self) -> None:
        outer = self._lang_list_frame
        if not outer or not outer.winfo_exists():
            return
        for child in outer.winfo_children():
            child.destroy()

        p = self.palette
        active_code = self.cfg["language"]
        pinned = set(self.cfg.get("pinned_languages", ["en"]))
        packs = search_packs(self._lang_search_query)
        packs.sort(key=lambda pk: (pk.code != active_code, not is_pack_installed(pk.code, self.models_dir), pk.name))

        if not packs:
            self.tk.Label(
                outer, text="No matching languages found.", font=("Segoe UI", 9),
                fg=p["fg_muted"], bg=p["card_bg"], pady=24,
            ).pack(fill="x")
            return

        for pack in packs:
            installed = is_pack_installed(pack.code, self.models_dir)
            downloading = pack.code in self._downloading_codes
            is_active = pack.code == active_code
            is_pinned = pack.code in pinned

            row = self.tk.Frame(outer, bg=p["card_bg"], padx=14, pady=9)
            row.pack(fill="x")
            self.tk.Frame(outer, bg=p["card_border"], height=1).pack(fill="x", padx=14)

            left = self.tk.Frame(row, bg=p["card_bg"])
            left.pack(side="left", fill="x", expand=True)
            title = f"{pack.name}  ({pack.native_name})" if pack.native_name != pack.name else pack.name
            self.tk.Label(left, text=title, font=("Segoe UI Semibold", 9), fg=p["fg"], bg=p["card_bg"], anchor="w").pack(anchor="w")
            sub = f"{pack.code} · ~{pack.size_mb:.1f} MB · {self.t('status_active') if is_active else (self.t('status_installed') if installed else 'Offline pack')}"
            self.tk.Label(left, text=sub, font=("Segoe UI", 8), fg=p["accent"] if is_active else p["fg_muted"], bg=p["card_bg"], anchor="w").pack(anchor="w")

            right = self.tk.Frame(row, bg=p["card_bg"])
            right.pack(side="right", padx=(12, 0))

            if downloading:
                self.tk.Label(right, text=self.t("btn_downloading"), font=("Segoe UI", 8), fg=p["accent"], bg=p["card_bg"]).pack(side="right")
            elif installed:
                if not is_active:
                    self.tk.Button(
                        right, text=self.t("btn_delete"), font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["danger"],
                        bd=0, padx=10, pady=4, cursor="hand2", command=lambda c=pack.code: self._delete_pack(c),
                    ).pack(side="right", padx=(6, 0))
                    self.tk.Button(
                        right, text=self.t("btn_activate"), font=("Segoe UI Semibold", 8), bg=p["accent"], fg="#FFFFFF",
                        bd=0, padx=12, pady=4, cursor="hand2", command=lambda c=pack.code: self._activate_from_settings(c),
                    ).pack(side="right", padx=(6, 0))
                self.tk.Button(
                    right, text=self.t("btn_pinned") if is_pinned else self.t("btn_pin"), font=("Segoe UI", 8),
                    bg=p["accent_soft"] if is_pinned else p["btn_bg"], fg=p["accent"] if is_pinned else p["fg_muted"],
                    bd=0, padx=10, pady=4, cursor="hand2", command=lambda c=pack.code: self._toggle_pin(c),
                ).pack(side="right", padx=(6, 0))
            else:
                self.tk.Button(
                    right, text=self.t("btn_download"), font=("Segoe UI Semibold", 8), bg=p["btn_bg"], fg=p["fg"],
                    bd=0, padx=12, pady=4, cursor="hand2", command=lambda c=pack.code: self._download_pack(c),
                ).pack(side="right")

    def _on_lang_search(self, query: str) -> None:
        self._lang_search_query = query
        self._populate_lang_rows()

    def _download_pack(self, code: str) -> None:
        if code in self._downloading_codes:
            return
        self._downloading_codes.add(code)
        self._render_settings_body()

        def _worker() -> None:
            try:
                ensure_pack_downloaded(code, self.models_dir)
                self._ui_queue.put(("download_done", code, True, ""))
            except Exception as exc:
                self._ui_queue.put(("download_done", code, False, str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _delete_pack(self, code: str) -> None:
        protected = set(self.cfg.get("pinned_languages", [])) | {self.cfg["language"]}
        protected.discard(code)
        delete_pack_files(code, self.models_dir, protected_codes=protected)
        if code in self.cfg["pinned_languages"] and len(self.cfg["pinned_languages"]) > 1:
            self.cfg["pinned_languages"].remove(code)
            save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _toggle_pin(self, code: str) -> None:
        pinned = list(self.cfg.get("pinned_languages", ["en"]))
        if code in pinned:
            if len(pinned) > 1 and code != self.cfg["language"]:
                pinned.remove(code)
        else:
            pinned.append(code)
        self.cfg["pinned_languages"] = pinned
        save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _activate_from_settings(self, code: str) -> None:
        self.set_active_language(code)
        self._render_settings_body()

    def _build_tab_history(self, body: Any) -> None:
        p = self.palette
        hdr = self.tk.Frame(body, bg=p["win_bg"])
        hdr.pack(fill="x", pady=(6, 6))
        self.tk.Label(hdr, text=self.t("sec_history").upper(), font=("Segoe UI Semibold", 8), fg=p["fg_subtle"], bg=p["win_bg"]).pack(side="left")
        if self._history:
            self.tk.Button(
                hdr, text=self.t("btn_clear"), font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["fg_muted"],
                bd=0, padx=8, pady=2, cursor="hand2", command=self._clear_history,
            ).pack(side="right")

        self.tk.Label(body, text=self.t("history_desc"), font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["win_bg"], anchor="w").pack(fill="x", pady=(0, 8))

        if not self._history:
            card = self._card(body)
            self.tk.Label(card, text=self.t("history_empty"), font=("Segoe UI", 9), fg=p["fg_muted"], bg=p["card_bg"], pady=24).pack()
            return

        for item in list(self._history):
            card = self._card(body)
            top = self.tk.Frame(card, bg=p["card_bg"])
            top.pack(fill="x")
            self.tk.Label(top, text=f"{item['lang']} · {item['time']}", font=("Segoe UI Semibold", 8), fg=p["accent"], bg=p["card_bg"]).pack(side="left")
            self.tk.Button(
                top, text=self.t("btn_copy"), font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["fg"],
                bd=0, padx=8, pady=2, cursor="hand2", command=lambda txt=item["text"]: self._copy_history_item(txt),
            ).pack(side="right")
            self.tk.Label(card, text=item["text"], font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"], anchor="w", justify="left", wraplength=510).pack(fill="x", pady=(4, 0))

    def _copy_history_item(self, text: str) -> None:
        self.typer.copy_only(text)
        self._show_toast(self.t("toast_copied"))

    def _clear_history(self) -> None:
        self._history.clear()
        self._render_settings_body()

    # ── Settings Helpers ────────────────────────────────────────────────────

    def _add_toggle_row(self, parent: Any, title: str, desc: str, value: bool, on_change: Callable[[bool], None]) -> None:
        p = self.palette
        row = self.tk.Frame(parent, bg=p["card_bg"])
        row.pack(fill="x", pady=4)
        left = self.tk.Frame(row, bg=p["card_bg"])
        left.pack(side="left", fill="x", expand=True)
        self.tk.Label(left, text=title, font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"], anchor="w").pack(anchor="w")
        if desc:
            self.tk.Label(left, text=desc, font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(anchor="w")
        self.tk.Button(
            row, text="ON" if value else "OFF", font=("Segoe UI Semibold", 8),
            bg=p["accent"] if value else p["btn_bg"], fg="#FFFFFF" if value else p["fg_muted"],
            bd=0, width=5, pady=3, cursor="hand2", command=lambda: on_change(not value),
        ).pack(side="right")

    def _set_cfg(self, key: str, value: Any, redraw_settings: bool = True) -> None:
        self.cfg[key] = value
        save_config(self.cfg, self.runtime_paths.config_path)
        if redraw_settings:
            self._render_settings_body()

    def _set_ui_lang(self, code: str) -> None:
        self.cfg["ui_language"] = code
        save_config(self.cfg, self.runtime_paths.config_path)
        self._redraw_capsule()
        self._render_settings_window()

    def _toggle_auto_sync_theme(self, enabled: bool) -> None:
        self.cfg["auto_sync_system_theme"] = bool(enabled)
        if enabled:
            synced = resolve_synced_theme(self.cfg.get("theme", "graphite"), True)
            self.cfg["theme"] = synced
            self.palette = THEMES.get(synced, THEMES["graphite"])
            self._apply_theme_colors()
        save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _set_theme(self, theme: str) -> None:
        self.cfg["theme"] = theme
        save_config(self.cfg, self.runtime_paths.config_path)
        self._apply_theme_colors()
        self._redraw_capsule()
        self._render_settings_window()

    def _toggle_startup(self, enabled: bool) -> None:
        if set_startup_enabled(enabled, BASE_DIR):
            self.cfg["launch_at_startup"] = enabled
            save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _set_typing_mode(self, mode: str) -> None:
        self.cfg["typing_mode"] = mode
        self.typer.mode = mode
        save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _set_auto_space(self, enabled: bool) -> None:
        self.cfg["auto_space"] = enabled
        self.typer.auto_space = enabled
        save_config(self.cfg, self.runtime_paths.config_path)
        self._render_settings_body()

    def _build_tab_home(self, parent: Any) -> None:
        p = self.palette
        self.tk.Label(
            parent, text="Welcome — What You Can Do Here",
            font=("Segoe UI Semibold", 12), fg=p["fg"], bg=p["win_bg"], anchor="w",
        ).pack(fill="x", pady=(0, 4))
        self.tk.Label(
            parent,
            text="Everything runs 100% offline on your CPU. Pick any feature below — no manual needed.",
            font=("Segoe UI", 9), fg=p["fg_muted"], bg=p["win_bg"], anchor="w",
        ).pack(fill="x", pady=(0, 12))

        cards = [
            (
                f"1. Dictate Anywhere ({self.cfg.get('hotkey', 'Alt+V')})",
                "Click any chat, browser, or editor and speak. Never steals cursor focus.",
                "Voice & Shortcuts",
                "settings",
            ),
            (
                "2. Voice Notes & .SRT Subtitles",
                "Drop WhatsApp .ogg, .mp3, or .wav files to transcribe offline or export .SRT/.VTT.",
                "Open Drop-Zone",
                "tools",
            ),
            (
                "3. Live Meeting Captions (.md / .srt)",
                "Capture Zoom, Meet, or YouTube audio locally via Loopback and save notes.",
                "Toggle Captions",
                "__meeting__",
            ),
            (
                "4. Languages, Spelling & Smart Rules",
                "Switch across 74 languages, auto-detect with TinyLID, or teach custom names & snippets.",
                "Manage Languages",
                "languages",
            ),
        ]

        for title, desc, btn_text, target in cards:
            card = self.tk.Frame(parent, bg=p["card_bg"], padx=14, pady=10, highlightbackground=p["card_border"], highlightthickness=1)
            card.pack(fill="x", pady=(0, 8))
            left = self.tk.Frame(card, bg=p["card_bg"])
            left.pack(side="left", fill="x", expand=True)
            self.tk.Label(left, text=title, font=("Segoe UI Semibold", 9), fg=p["fg"], bg=p["card_bg"], anchor="w").pack(fill="x")
            self.tk.Label(left, text=desc, font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w", wraplength=340, justify="left").pack(fill="x", pady=(2, 0))
            cmd = self.toggle_meeting_captions if target == "__meeting__" else (lambda t=target: self._switch_settings_tab(t))
            self.tk.Button(
                card, text=btn_text, font=("Segoe UI Semibold", 8), fg=p["fg"], bg=p["accent_soft"],
                bd=0, padx=10, pady=6, cursor="hand2", command=cmd,
            ).pack(side="right", padx=(10, 0))

        # 100% Local Speed & Time-Saved Stats Strip
        if getattr(self, "_update_info", None) and getattr(self._update_info, "update_available", False):
            ub = self.tk.Frame(parent, bg=p["btn_bg"], padx=10, pady=8)
            ub.pack(fill="x", pady=(0, 8))
            ver_tag = getattr(self._update_info, "latest_version", "New version")
            rel_url = getattr(self._update_info, "release_url", "")
            self.tk.Label(
                ub, text=f"Update available: {ver_tag}", font=("Segoe UI Semibold", 9),
                fg=p["accent"], bg=p["btn_bg"], anchor="w",
            ).pack(side="left")
            if rel_url:
                import webbrowser as _wb
                self.tk.Button(
                    ub, text="Download", font=("Segoe UI Semibold", 8),
                    bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=3, cursor="hand2",
                    command=lambda u=rel_url: _wb.open(u),
                ).pack(side="right")

        tour_row = self.tk.Frame(parent, bg=p["win_bg"])
        tour_row.pack(fill="x", pady=(0, 8))
        self.tk.Button(
            tour_row, text="Quick Feature Tour (5 Sections)", font=("Segoe UI Semibold", 8),
            bg=p["btn_bg"], fg=p["fg"], bd=0, padx=10, pady=4, cursor="hand2",
            command=self.open_quick_tour,
        ).pack(side="right")
        cur_ws = self.workspace_profiles.active_profile().name
        for wp in self.workspace_profiles.list_profiles()[:3]:
            act_wp = wp.name == cur_ws
            self.tk.Button(
                tour_row, text=f"Profile: {wp.name}", font=("Segoe UI Semibold" if act_wp else "Segoe UI", 8),
                bg=p["accent"] if act_wp else p["btn_bg"], fg="#FFFFFF" if act_wp else p["fg"],
                bd=0, padx=8, pady=4, cursor="hand2",
                command=lambda n_=wp.name: (self.workspace_profiles.switch_profile(n_), self._set_cfg("workspace_profile", n_)),
            ).pack(side="left", padx=(0, 6))

        sup_card = self._card(parent)
        self.tk.Label(
            sup_card, text="Support Free Open-Source Development (Optional)",
            font=("Segoe UI Semibold", 9), fg=p["fg"], bg=p["card_bg"], anchor="w",
        ).pack(fill="x", pady=(0, 4))
        self.tk.Label(
            sup_card, text="TinyASR Voice Typer is 100% free & offline. If it saves you time, you can support the developer:",
            font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w", wraplength=450, justify="left",
        ).pack(fill="x", pady=(0, 6))
        sup_btns = self.tk.Frame(sup_card, bg=p["card_bg"])
        sup_btns.pack(fill="x")
        import webbrowser as _wb_sup
        patreon_url = str(self.cfg.get("donate_patreon_url", "")).strip()
        sol_addr = str(self.cfg.get("donate_solana_usdt_usdc", "")).strip()
        if patreon_url and "YOUR_PATREON" not in patreon_url:
            self.tk.Button(
                sup_btns, text="Support on Patreon", font=("Segoe UI Semibold", 8),
                bg=p["accent"], fg="#FFFFFF", bd=0, padx=10, pady=4, cursor="hand2",
                command=lambda u=patreon_url: _wb_sup.open(u),
            ).pack(side="left", padx=(0, 6))
        if sol_addr:
            _copy_btn_ref = [None]
            def _copy_sol(a=sol_addr):
                try:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(a)
                    self.root.update()
                    if _copy_btn_ref[0] is not None:
                        _copy_btn_ref[0].config(text="Copied Solana Address!")
                        self.root.after(2200, lambda: _copy_btn_ref[0].config(text="Copy USDT / USDC (Solana)"))
                except Exception:
                    pass
            _copy_btn_ref[0] = self.tk.Button(
                sup_btns, text="Copy USDT / USDC (Solana)", font=("Segoe UI Semibold", 8),
                bg=p["accent"] if not (patreon_url and "YOUR_PATREON" not in patreon_url) else p["btn_bg"],
                fg="#FFFFFF" if not (patreon_url and "YOUR_PATREON" not in patreon_url) else p["fg"],
                bd=0, padx=10, pady=4, cursor="hand2",
                command=_copy_sol,
            )
            _copy_btn_ref[0].pack(side="left", padx=(0, 6))
            self.tk.Label(
                sup_card,
                text=f"Solana USDT/USDC: {sol_addr} · Solana network only (Min $1.00)",
                font=("Consolas", 7), fg=p["fg_subtle"], bg=p["card_bg"], anchor="w", wraplength=450, justify="left",
            ).pack(fill="x", pady=(5, 0))

        snap = self.stats.snapshot()
        stats_card = self.tk.Frame(parent, bg=p["card_bg"], padx=14, pady=9, highlightbackground=p["card_border"], highlightthickness=1)
        stats_card.pack(fill="x", pady=(2, 6))
        stats_line = f"Local Stats (100% Offline) · {snap.total_words:,} words dictated · {snap.minutes_saved:.1f} min saved vs keyboard"
        if snap.avg_wpm > 0:
            stats_line += f" · ~{snap.avg_wpm} WPM"
        self.tk.Label(stats_card, text=stats_line, font=("Segoe UI Semibold", 8), fg=p["fg"], bg=p["card_bg"], anchor="w").pack(fill="x")

        # Compact live status strip
        status_txt = (
            f"Active: {self.cfg.get('language', 'en').upper()}  ·  "
            f"Profile: {str(self.cfg.get('dictation_profile', 'chat')).capitalize()}  ·  "
            f"Noise Filter: {str(self.cfg.get('noise_filter', 'balanced')).capitalize()}  ·  100% Offline"
        )
        self.tk.Label(parent, text=status_txt, font=("Segoe UI", 8), fg=p["fg_subtle"], bg=p["win_bg"], anchor="w").pack(fill="x", pady=(6, 0))

    def _build_tab_dropzone(self, parent: Any) -> None:
        from tkinter import filedialog

        p = self.palette
        self._section_label(parent, "Clipboard Ring & Pinned Templates (1-Click Paste)")
        cc = self._card(parent)
        pinned = self.clipboard_ring.pinned_templates()
        recent = self.clipboard_ring.recent_items()[:5]
        info_txt = (
            f"Pinned templates: {len(pinned)}  |  Recent dictations: {len(recent)} "
            "(Say 'paste template <name>' to insert by voice)"
        )
        self.tk.Label(cc, text=info_txt, font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["card_bg"], anchor="w").pack(fill="x", pady=(0, 6))
        for tpl in pinned[:6]:
            row = self.tk.Frame(cc, bg=p["card_bg"])
            row.pack(fill="x", pady=2)
            self.tk.Label(row, text=f"[{tpl.name}] {tpl.text[:44]}", font=("Segoe UI", 8), fg=p["fg"], bg=p["card_bg"], anchor="w").pack(side="left")
            self.tk.Button(
                row, text="Delete", font=("Segoe UI", 8), bg=p["btn_bg"], fg=p["fg_muted"],
                bd=0, padx=6, pady=2, cursor="hand2",
                command=lambda n_=tpl.name: (self.clipboard_ring.unpin_template(n_), self._render_settings_body()),
            ).pack(side="right", padx=(4, 0))
            self.tk.Button(
                row, text="Paste", font=("Segoe UI Semibold", 8), bg=p["btn_bg"], fg=p["fg"],
                bd=0, padx=8, pady=2, cursor="hand2",
                command=lambda t_=tpl.text: self.typer.type_text(t_),
            ).pack(side="right")
        add_t_row = self.tk.Frame(cc, bg=p["card_bg"])
        add_t_row.pack(fill="x", pady=(6, 2))
        t_name_var = self.tk.StringVar()
        t_text_var = self.tk.StringVar()
        self.tk.Entry(add_t_row, textvariable=t_name_var, width=12, font=("Segoe UI", 8), bg=p["win_bg"], fg=p["fg"], insertbackground=p["fg"], relief="flat").pack(side="left", padx=(0, 4))
        self.tk.Entry(add_t_row, textvariable=t_text_var, width=28, font=("Segoe UI", 8), bg=p["win_bg"], fg=p["fg"], insertbackground=p["fg"], relief="flat").pack(side="left", fill="x", expand=True, padx=(0, 4))
        def _do_pin_tpl() -> None:
            nm, tx = t_name_var.get().strip(), t_text_var.get().strip()
            if nm and tx:
                self.clipboard_ring.pin_template(nm, tx)
                self._render_settings_body()
        self.tk.Button(
            add_t_row, text="+ Pin Template", font=("Segoe UI Semibold", 8),
            bg=p["accent"], fg="#FFFFFF", bd=0, padx=8, pady=3, cursor="hand2",
            command=_do_pin_tpl,
        ).pack(side="right")
        self.tk.Label(
            parent, text="Voice Note & Audio Drop-Zone (100% Offline)",
            font=("Segoe UI Semibold", 11), fg=p["fg"], bg=p["win_bg"], anchor="w",
        ).pack(fill="x", pady=(0, 6))
        self.tk.Label(
            parent,
            text="Transcribe WhatsApp .ogg/.opus voice notes, .mp3, .wav, .m4a, or .flac files locally.",
            font=("Segoe UI", 9), fg=p["fg_muted"], bg=p["win_bg"], anchor="w", wraplength=480,
        ).pack(fill="x", pady=(0, 12))

        status_var = self.tk.StringVar(value="Ready — choose an audio file to transcribe offline.")
        out_box = self.tk.Text(
            parent, height=9, font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"],
            insertbackground=p["fg"], relief="flat", bd=1, wrap="word", padx=10, pady=8,
        )
        def _export_action_summary() -> None:
            txt = out_box.get("1.0", "end").strip()
            if not txt:
                status_var.set("Transcribe an audio file first to generate a Markdown action-item summary.")
                return
            summary = summarize_transcript(txt, title="Voice Note Action Summary")
            save_p = filedialog.asksaveasfilename(defaultextension=".md", filetypes=[("Markdown", "*.md")], initialfile="meeting_summary.md")
            if save_p:
                Path(save_p).write_text(summary.markdown, encoding="utf-8")
                status_var.set(f"Saved summary ({len(summary.action_items)} action items) to {Path(save_p).name}")
        sum_row = self.tk.Frame(parent, bg=p["win_bg"])
        sum_row.pack(fill="x", pady=(0, 6))
        self.tk.Button(
            sum_row, text="Export Action-Item Summary (.md)", font=("Segoe UI Semibold", 8),
            bg=p["btn_bg"], fg=p["fg"], bd=0, padx=10, pady=4, cursor="hand2",
            command=_export_action_summary,
        ).pack(side="right")

        def _pick_and_transcribe() -> None:
            exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_AUDIO_EXTENSIONS))
            fp = filedialog.askopenfilename(
                title="Select Audio / Voice Note",
                filetypes=[("Audio Files", exts), ("All Files", "*.*")],
            )
            if not fp:
                return
            status_var.set(f"Transcribing {Path(fp).name}...")

            def _worker() -> None:
                try:
                    res = transcribe_audio_file(
                        audio_path=Path(fp),
                        models_dir=self.models_dir,
                        language=self.cfg.get("language", "en"),
                        auto_detect_lid=bool(self.cfg.get("auto_detect_language_lid", False)),
                        allowed_languages=self.cfg.get("pinned_languages", ["en"]),
                        snippets=self.cfg.get("snippets", {}),
                        smart_auto_format=bool(self.cfg.get("smart_auto_format", True)),
                        memory=self.memory,
                        progress_cb=lambda m: self.root.after(0, lambda msg=m: status_var.set(msg)),
                    )
                    def _done() -> None:
                        out_box.delete("1.0", "end")
                        out_box.insert("1.0", res.final_text or "(No speech detected)")
                        status_var.set(f"Done — {res.detected_language.upper()} · {res.duration_seconds}s")
                    self.root.after(0, _done)
                except Exception as exc:
                    self.root.after(0, lambda e=str(exc): status_var.set(f"Error: {e}"))

            threading.Thread(target=_worker, daemon=True).start()

        btn_row = self.tk.Frame(parent, bg=p["win_bg"])
        btn_row.pack(fill="x", pady=(0, 10))
        self.tk.Button(
            btn_row, text="Choose Audio File...", font=("Segoe UI Semibold", 9),
            fg=p["fg"], bg=p["accent_soft"], bd=0, padx=14, pady=7, cursor="hand2",
            command=_pick_and_transcribe,
        ).pack(side="left")
        self.tk.Button(
            btn_row, text="Copy Transcript", font=("Segoe UI", 9),
            fg=p["fg_muted"], bg=p["card_bg"], bd=0, padx=12, pady=7, cursor="hand2",
            command=lambda: self.typer.copy_only(out_box.get("1.0", "end").strip()),
        ).pack(side="left", padx=(8, 0))

        # TinyLID quick toggle & download
        lid_row = self.tk.Frame(parent, bg=p["card_bg"], padx=10, pady=8)
        lid_row.pack(fill="x", pady=(0, 10))
        lid_ready = is_tinylid_installed(self.models_dir)
        lid_lbl = "TinyLID Auto Language Detect: Ready" if lid_ready else "TinyLID (~3.9 MB): Not downloaded"
        self.tk.Label(lid_row, text=lid_lbl, font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"]).pack(side="left")
        if not lid_ready:
            def _dl_lid() -> None:
                status_var.set("Downloading TinyLID (tinylid.bin.gz ~3.9 MB)...")
                def _w() -> None:
                    try:
                        ensure_tinylid_downloaded(
                            self.models_dir,
                            progress_cb=lambda m: self.root.after(0, lambda msg=m: status_var.set(msg)),
                        )
                        self.cfg["auto_detect_language_lid"] = True
                        save_config(self.cfg, self.runtime_paths.config_path)
                        self.root.after(0, self._render_settings_body)
                    except Exception as exc:
                        self.root.after(0, lambda e=str(exc): status_var.set(f"Error: {e}"))
                threading.Thread(target=_w, daemon=True).start()
            self.tk.Button(
                lid_row, text="Download TinyLID", font=("Segoe UI Semibold", 8),
                fg=p["fg"], bg=p["accent_soft"], bd=0, padx=10, pady=4, cursor="hand2",
                command=_dl_lid,
            ).pack(side="right")

        self.tk.Label(parent, textvariable=status_var, font=("Segoe UI", 8), fg=p["fg_subtle"], bg=p["win_bg"], anchor="w").pack(fill="x", pady=(0, 6))
        out_box.pack(fill="both", expand=True)

    def _run_live_lid_switch(self, preroll_pcm: bytes) -> None:
        """Detect spoken language from the opening 1.2s pre-roll buffer and auto-switch cleanly."""
        try:
            pinned = self.cfg.get("pinned_languages", ["en"])
            cur_lang = self.cfg.get("language", "en")
            detected, conf = self.lid_detector.detect_from_pcm(
                preroll_pcm, allowed_languages=pinned, fallback_language=cur_lang
            )
            if detected and detected != cur_lang and conf >= 0.60 and self._recording:
                self.cfg["language"] = detected
                save_config(self.cfg, self.runtime_paths.config_path)
                self.root.after(0, lambda d=detected: self._show_toast(f"TinyLID → {d.upper()}", duration_ms=1600))
                if self.warm_daemon is not None:
                    self.warm_daemon.stop_session(flush=False)
                    self.warm_daemon.start_session(
                        lang_code=detected,
                        on_ready=lambda: None,
                        on_partial=lambda txt: self._ui_queue.put(("partial", txt)),
                        on_commit=lambda txt: self._ui_queue.put(("commit", txt, detected)),
                        on_error=lambda msg: self._ui_queue.put(("error", msg)),
                    )
                    # Replay the opening 1.2s pre-roll audio so zero opening words are lost
                    self.warm_daemon.feed_pcm16(preroll_pcm)
        except Exception:
            pass

    def open_quick_tour(self) -> None:
        """Show skippable 5-section Quick Feature Tour modal."""
        p = self.palette
        steps = get_tour_steps(self.cfg.get("ui_language", "en"))
        idx = [0]
        win = self.tk.Toplevel(self.root)
        win.title("TinyASR Quick Feature Tour")
        win.geometry("480x320")
        win.configure(bg=p["win_bg"])
        win.attributes("-topmost", True)

        hdr = self.tk.Label(win, text="", font=("Segoe UI Semibold", 11), fg=p["fg"], bg=p["win_bg"], anchor="w")
        hdr.pack(fill="x", padx=20, pady=(18, 6))
        body = self.tk.Label(win, text="", font=("Segoe UI", 9), fg=p["fg_muted"], bg=p["win_bg"], anchor="w", justify="left", wraplength=440)
        body.pack(fill="x", padx=20, pady=(0, 10))
        bullets = self.tk.Label(win, text="", font=("Segoe UI", 9), fg=p["fg"], bg=p["card_bg"], anchor="w", justify="left", wraplength=420, padx=12, pady=10)
        bullets.pack(fill="x", padx=20, pady=(0, 14))

        nav = self.tk.Frame(win, bg=p["win_bg"])
        nav.pack(fill="x", padx=20, pady=(0, 16))
        prog = self.tk.Label(nav, text="", font=("Segoe UI", 8), fg=p["fg_muted"], bg=p["win_bg"])
        prog.pack(side="left")

        def _finish() -> None:
            self.cfg["tour_completed"] = True
            save_config(self.cfg, self.runtime_paths.config_path)
            win.destroy()

        btn_next = self.tk.Button(nav, text="Next", font=("Segoe UI Semibold", 9), bg=p["accent"], fg="#FFFFFF", bd=0, padx=14, pady=5, cursor="hand2")
        btn_next.pack(side="right", padx=(6, 0))
        btn_back = self.tk.Button(nav, text="Back", font=("Segoe UI", 9), bg=p["btn_bg"], fg=p["fg"], bd=0, padx=12, pady=5, cursor="hand2")
        btn_back.pack(side="right", padx=(6, 0))
        self.tk.Button(nav, text="Skip Tour", font=("Segoe UI", 8), bg=p["win_bg"], fg=p["fg_muted"], bd=0, padx=8, pady=5, cursor="hand2", command=_finish).pack(side="right")

        def _render() -> None:
            st = steps[idx[0]]
            hdr.configure(text=st["title"])
            body.configure(text=st["body"])
            bullets.configure(text="\n".join(f"- {h}" for h in st["highlights"]))
            prog.configure(text=f"Step {idx[0] + 1} of {len(steps)}")
            btn_back.configure(state="normal" if idx[0] > 0 else "disabled")
            btn_next.configure(text="Finish" if idx[0] == len(steps) - 1 else "Next")

        def _go_next() -> None:
            if idx[0] >= len(steps) - 1:
                _finish()
            else:
                idx[0] += 1
                _render()

        def _go_back() -> None:
            if idx[0] > 0:
                idx[0] -= 1
                _render()

        btn_next.configure(command=_go_next)
        btn_back.configure(command=_go_back)
        _render()

    def export_settings_backup(self) -> Optional[Path]:
        from tkinter import filedialog

        dst = filedialog.asksaveasfilename(
            title="Export TinyASR Settings & Memory Backup",
            defaultextension=".tinyasr-backup",
            filetypes=[("TinyASR Backup", "*.tinyasr-backup"), ("All Files", "*.*")],
        )
        if not dst:
            return None
        summary = create_backup(self.runtime_paths.config_path, self.runtime_paths.user_data_dir, Path(dst))
        self._show_toast(f"Backup saved ({len(summary.files_included)} files)")
        return summary.archive_path

    def import_settings_backup(self) -> list[str]:
        from tkinter import filedialog

        src_file = filedialog.askopenfilename(
            title="Restore TinyASR Settings & Memory Backup",
            filetypes=[("TinyASR Backup", "*.tinyasr-backup"), ("All Files", "*.*")],
        )
        if not src_file:
            return []
        restored = restore_backup(Path(src_file), self.runtime_paths.config_path, self.runtime_paths.user_data_dir)
        self.cfg = load_config(self.runtime_paths.config_path)
        self.memory.reload() if hasattr(self.memory, "reload") else None
        self._apply_theme_colors()
        self._redraw_capsule()
        self._show_toast(f"Restored {len(restored)} files from backup")
        return restored

    def copy_diagnostics(self) -> str:
        report = build_diagnostics_report(self.models_dir, self.cfg, self._recent_errors)
        self.typer.copy_only(report)
        self._show_toast("Privacy-safe diagnostics copied to clipboard.")
        return report

    def open_onboarding_wizard(self) -> None:
        p = self.palette
        win = self.tk.Toplevel(self.root)
        win.title("Welcome to TinyASR Voice Typer")
        win.geometry("460x320")
        win.configure(bg=p["win_bg"])
        win.resizable(False, False)
        step = [0]
        body = self.tk.Frame(win, bg=p["win_bg"], padx=22, pady=18)
        body.pack(fill="both", expand=True)

        def _render() -> None:
            for c in body.winfo_children():
                c.destroy()
            steps = [
                ("1 / 3 · Balanced Audio Ready", "75 Hz high-pass + soft-knee noise filter is active so fan hum is reduced without cutting off quiet speech."),
                ("2 / 3 · Offline Language Packs", f"Default language is {self.cfg.get('language', 'en').upper()} (~35 MB). You can pin any of 74 languages or enable TinyLID auto-detect in Settings."),
                ("3 / 3 · Ready to Dictate Anywhere", f"Click into any chat, browser, or editor and press {self.cfg.get('hotkey', 'Alt+V')} (or click the capsule)."),
            ]
            title, desc = steps[step[0]]
            self.tk.Label(body, text=title, font=("Segoe UI Semibold", 12), fg=p["fg"], bg=p["win_bg"], anchor="w").pack(fill="x", pady=(0, 10))
            self.tk.Label(body, text=desc, font=("Segoe UI", 9), fg=p["fg_muted"], bg=p["win_bg"], anchor="w", wraplength=410, justify="left").pack(fill="x", pady=(0, 24))
            nav = self.tk.Frame(body, bg=p["win_bg"])
            nav.pack(side="bottom", fill="x")
            if step[0] < 2:
                self.tk.Button(
                    nav, text="Next", font=("Segoe UI Semibold", 9), fg=p["fg"], bg=p["accent_soft"],
                    bd=0, padx=16, pady=7, cursor="hand2",
                    command=lambda: (step.__setitem__(0, step[0] + 1), _render()),
                ).pack(side="right")
            else:
                def _finish() -> None:
                    self.cfg["onboarding_completed"] = True
                    save_config(self.cfg, self.runtime_paths.config_path)
                    win.destroy()
                self.tk.Button(
                    nav, text="Start Dictating", font=("Segoe UI Semibold", 9), fg=p["fg"], bg=p["accent_soft"],
                    bd=0, padx=16, pady=7, cursor="hand2", command=_finish,
                ).pack(side="right")

        _render()

    def toggle_meeting_captions(self) -> None:
        """Toggle Live Meeting Captions (WASAPI / PulseAudio Loopback) and export .md on stop."""
        if self._meeting_mode:
            self._meeting_mode = False
            self.stop_recording(flush=True)
            if self._meeting_session is not None:
                out_md = self._meeting_session.export_markdown()
                self._meeting_session = None
                self._show_toast(f"Meeting notes saved: {out_md.name}", duration_ms=3200)
            return

        dev = find_system_loopback_device()
        self._meeting_session = MeetingCaptionSession(
            meetings_dir=self.runtime_paths.meetings_dir,
            title="Live Meeting Notes",
            language=self.cfg.get("language", "en"),
        )
        self._meeting_mode = True
        src_label = dev.name[:24] if dev else "Default Mic"
        self._show_toast(f"Meeting Captions ON ({src_label})", duration_ms=2200)
        self.start_recording()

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
