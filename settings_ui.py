"""Settings window: five sections, each split into short pages.

Everything here is a mixin for `TinyASRCapsuleApp`; it reads `self.cfg` and the stores the
app owns, and draws with `ui_kit`. Changing a switch never rebuilds the page, so the scroll
position and the field being typed in are kept.
"""

from __future__ import annotations

import re
import os
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable, Optional

from audio_dropzone import SUPPORTED_AUDIO_EXTENSIONS, transcribe_audio_file
from backup_restore import create_backup, restore_backup
from diagnostics import build_diagnostics_report
from voice_macros import QUICK_ACTIONS
from download_models import ensure_pack_downloaded, ensure_tinylid_downloaded, is_tinylid_installed
from meeting_summary import summarize_transcript
from mic_calibration import run_live_mic_calibration
from models_catalog import PACK_BY_CODE, delete_pack_files, get_pack, is_pack_installed, search_packs
from quick_tour import get_tour_steps
from startup_win import set_startup_enabled
from PIL import ImageTk

from ui_kit import Kit, render_logo
from updater import apply_windows_update_and_restart, check_for_updates, download_and_stage_update
from version import APP_VERSION, GITHUB_REPO

SECTIONS: tuple[tuple[str, str, str, tuple[tuple[str, str, str], ...]], ...] = (
    ("home", "Home", "হোম", ()),
    ("languages", "Languages", "ভাষা", ()),
    ("tools", "Tools", "টুলস", (
        ("transcribe", "Audio to text", "অডিও থেকে লেখা"),
        ("templates", "Templates", "টেমপ্লেট"),
        ("history", "History", "হিস্ট্রি"),
        ("training", "Training data", "ট্রেনিং ডেটা"),
    )),
    ("rules", "Smart Rules", "স্মার্ট রুলস", (
        ("words", "Words", "শব্দ ও বানান"),
        ("commands", "Voice commands", "ভয়েস কমান্ড"),
        ("format", "Formatting & apps", "ফরম্যাট ও অ্যাপ"),
    )),
    ("settings", "Settings", "সেটিংস", (
        ("general", "General", "সাধারণ"),
        ("voice", "Voice & shortcuts", "ভয়েস ও শর্টকাট"),
        ("privacy", "Privacy & backup", "প্রাইভেসি ও ব্যাকআপ"),
        ("about", "About", "পরিচিতি"),
    )),
)

_INTRO = {
    "home": ("Speak in any app. Everything stays on this computer.", "যেকোনো অ্যাপে বলুন। সবকিছু এই কম্পিউটারেই থাকে।"),
    "languages": ("Download a language once and use it without internet.", "একবার ডাউনলোড করুন, এরপর ইন্টারনেট ছাড়াই চলবে।"),
    "tools": ("Turn recordings into text and find what you said before.", "রেকর্ডিং থেকে লেখা নিন, আগের লেখা খুঁজুন।"),
    "rules": ("Teach it your words, commands and writing style.", "আপনার শব্দ, কমান্ড আর লেখার ধরন শিখিয়ে দিন।"),
    "settings": ("Look, shortcuts, microphone and privacy.", "চেহারা, শর্টকাট, মাইক আর প্রাইভেসি।"),
}

# Older names other parts of the app (tray, tour, tests) still use.
_ALIASES = {
    "history": ("tools", "history"), "dropzone": ("tools", "transcribe"),
    "voice": ("settings", "voice"), "general": ("settings", "general"),
    "auto": ("rules", "commands"), "memory": ("rules", "words"), "about": ("settings", "about"),
}


class SettingsUI:
    """Settings window, quick tour and page actions."""

    # ── Helpers ─────────────────────────────────────────────────────────────

    def L(self, en: str, bn: str) -> str:
        return bn if self.cfg.get("ui_language") == "bn" else en

    def _post(self, fn: Callable[[], Any]) -> None:
        """Run `fn` on the UI thread. Safe to call from any thread."""
        self._ui_queue.put(("call", fn))

    def _bg(self, fn: Callable[[], Any]) -> None:
        threading.Thread(target=fn, daemon=True).start()

    def _make_kit(self) -> Kit:
        return Kit(self.tk, self.palette, self.ui_scale, self.cfg.get("ui_language") == "bn")

    def _save(self) -> None:
        self._save_config()

    def _settings_open(self) -> bool:
        return self.settings_win is not None and bool(self.settings_win.winfo_exists())

    # ── Window ──────────────────────────────────────────────────────────────

    def open_settings(self, tab: Optional[str] = None) -> None:
        if tab:
            self._select(tab)
        if self._settings_open():
            self._render_page()
            self.settings_win.deiconify()
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        win = self.tk.Toplevel(self.root)
        win.withdraw()
        k = self._make_kit()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        w, h = min(k.s(980), sw - 40), min(k.s(700), sh - 100)
        win.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 20)}")
        win.minsize(min(k.s(860), w), min(k.s(540), h))
        win.protocol("WM_DELETE_WINDOW", self._close_settings)
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            win.bind(ev, self._on_settings_mousewheel)
        win.bind("<Escape>", lambda e: None if self._recording_hk_field else self._close_settings())
        self.settings_win = win
        self._render_settings_window()
        win.deiconify()
        self._apply_win11_titlebar(win)
        win.lift()
        win.focus_force()

    def _select(self, tab: str) -> None:
        if tab in _ALIASES:
            sec, sub = _ALIASES[tab]
            self._settings_tab, self._subtab[sec] = sec, sub
        elif any(s[0] == tab for s in SECTIONS):
            self._settings_tab = tab

    def _close_settings(self) -> None:
        self._stop_hotkey_record()
        win, self.settings_win = self.settings_win, None
        self._scroll = self._page = self._toast_lbl = None
        if win is not None:
            win.destroy()

    def _on_settings_mousewheel(self, event: Any) -> None:
        if not self._scroll or event.widget.winfo_class() == "Text":
            return
        step = self.kit.s(60)
        if event.num == 4:
            d = -step
        elif event.num == 5:
            d = step
        elif sys.platform == "darwin":
            d = -int(event.delta) * self.kit.s(6)
        else:
            d = -int(event.delta / 120 * step)
        self._scroll.wheel(d)

    def _render_settings_window(self) -> None:
        """Draw the shell (sidebar + page area). Only needed on open, theme or language change."""
        win = self.settings_win
        if not self._settings_open():
            return
        for child in win.winfo_children():
            child.destroy()
        p = self.palette
        k = self.kit = self._make_kit()
        win.title(self.L("TinyASR Settings", "TinyASR সেটিংস"))
        win.configure(bg=p["win_bg"])
        self._apply_win11_titlebar(win)

        side = self.tk.Frame(win, bg=p["sidebar_bg"], width=k.s(204))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = k.frame(side)
        brand.pack(fill="x", padx=k.s(18), pady=(k.s(20), k.s(20)))
        self._logo_img = ImageTk.PhotoImage(render_logo(k.s(36)), master=win)
        self.tk.Label(brand, image=self._logo_img, bg=p["sidebar_bg"], bd=0).pack(side="left", padx=(0, k.s(10)))
        words = k.frame(brand)
        words.pack(side="left")
        k.label(words, "TinyASR", 13, True).pack(anchor="w")
        k.label(words, self.L("Offline voice typing", "অফলাইন ভয়েস টাইপিং"), 8, fg=p["fg_muted"]).pack(anchor="w")
        self._nav = {}
        for key, en, bn, _subs in SECTIONS:
            b = k.button(side, self.L(en, bn), lambda key=key: self._go(key), "ghost", min_width=180, align="left", icon=key)
            b.pack(padx=k.s(12), pady=k.s(2), anchor="w")
            self._nav[key] = b
        k.label(side, f"v{APP_VERSION}", 9, fg=p["fg_muted"]).pack(side="bottom", fill="x", padx=k.s(22), pady=k.s(16))
        self.tk.Frame(win, bg=p["card_border"], width=1).pack(side="left", fill="y")

        self._main = self.tk.Frame(win, bg=p["win_bg"])
        self._main.pack(side="left", fill="both", expand=True)
        self._toast_lbl = None
        self._page = None
        self._render_page()

    def _go(self, section: str, sub: Optional[str] = None) -> None:
        self._stop_hotkey_record()
        if sub:
            self._subtab[section] = sub
        self._settings_tab = section
        self._render_page()

    def _render_page(self, keep_scroll: bool = False) -> None:
        """Rebuild the current page off-screen, then swap it in so nothing flashes."""
        if not self._settings_open():
            return
        offset = self._scroll.offset if (keep_scroll and self._scroll) else 0
        k, p = self.kit, self.palette
        old = self._page
        page = self.tk.Frame(self._main, bg=p["win_bg"])
        sec = next(s for s in SECTIONS if s[0] == self._settings_tab)
        for key, b in self._nav.items():
            b.set_kind("selected" if key == sec[0] else "ghost")

        head = self.tk.Frame(page, bg=p["win_bg"])
        head.pack(fill="x")
        hin = self.tk.Frame(head, bg=p["win_bg"])
        hin.pack(fill="x", padx=k.s(28), pady=(k.s(22), k.s(14)))
        k.label(hin, self.L(sec[1], sec[2]), 20, True).pack(fill="x")
        k.label(hin, self.L(*_INTRO[sec[0]]), 10, fg=p["fg_muted"]).pack(fill="x", pady=(k.s(2), 0))
        subs = sec[3]
        if subs:
            cur = self._subtab.setdefault(sec[0], subs[0][0])
            if cur not in [s[0] for s in subs]:
                cur = self._subtab[sec[0]] = subs[0][0]
            bar = self.tk.Frame(head, bg=p["win_bg"])
            bar.pack(fill="x", padx=k.s(28), pady=(0, k.s(14)))
            k.segmented(bar, [(c, self.L(en, bn)) for c, en, bn in subs], cur,
                        lambda v: self._go(sec[0], v)).pack(side="left")
            builder = getattr(self, f"_page_{sec[0]}_{cur}")
        else:
            builder = getattr(self, f"_page_{sec[0]}")

        area = k.scroll_area(page)
        area.outer.pack(fill="both", expand=True)
        body = self.tk.Frame(area.body, bg=p["win_bg"])
        body.pack(fill="x", padx=k.s(28), pady=(0, k.s(20)))

        def fit(e: Any) -> None:
            side = max(k.s(28), (e.width - k.s(900)) // 2)
            body.pack_configure(padx=(side, max(k.s(15), side - k.s(13))))
            hin.pack_configure(padx=side)
            if subs:
                bar.pack_configure(padx=side)

        area.canvas.bind("<Configure>", fit, add="+")
        builder(body)
        self._scroll, self._page = area, page
        page.place(x=0, y=0, relwidth=1, relheight=1)
        page.update_idletasks()
        if old is not None and old.winfo_exists():
            old.destroy()
        if keep_scroll:
            area.restore(offset)
        if self._toast_lbl is not None and self._toast_lbl.winfo_exists():
            self._toast_lbl.lift()

    def _refresh(self, *sections: str) -> None:
        """Redraw the open page if it is one of `sections` (e.g. 'tools.history')."""
        cur = f"{self._settings_tab}.{self._subtab.get(self._settings_tab, '')}"
        if self._settings_open() and (not sections or cur in sections or self._settings_tab in sections):
            self._render_page(keep_scroll=True)

    def _settings_toast(self, text: str, warn: bool, ms: int) -> None:
        k, p = self.kit, self.palette
        if self._toast_lbl is not None and self._toast_lbl.winfo_exists():
            self._toast_lbl.destroy()
        box = self.tk.Frame(self._main, bg=p["warn_fg"] if warn else p["card_border"])
        bg = p["warn_bg"] if warn else p["accent_soft"]
        lbl = self.tk.Label(
            box, text=text, font=k.font(10), bg=bg, fg=p["warn_fg"] if warn else p["fg"],
            padx=k.s(16), pady=k.s(9), wraplength=k.s(520), justify="left",
        )
        lbl.pack(padx=1, pady=1)
        k.round_corners(box, k.s(9), bg, box["bg"], p["win_bg"])
        box.place(relx=0.5, rely=1.0, y=-k.s(18), anchor="s")
        box.lift()
        self._toast_lbl = box
        self.root.after(ms, lambda: box.winfo_exists() and box.destroy())

    def _heading(self, parent: Any, text: str, desc: str = "") -> None:
        k = self.kit
        k.label(parent, text, 12, True).pack(fill="x", pady=(k.s(14), k.s(2) if desc else k.s(10)))
        if desc:
            k.label(parent, desc, 9, fg=self.palette["fg_muted"], wrap=True).pack(fill="x", pady=(0, k.s(8)))

    def _cfg_toggle(self, card: Any, key: str, title: str, desc: str = "", default: bool = False,
                    after: Optional[Callable[[bool], Any]] = None) -> None:
        def change(v: bool) -> None:
            self.cfg[key] = v
            self._save()
            if after:
                after(v)

        self.kit.toggle(card, title, desc, bool(self.cfg.get(key, default)), change)

    def _set_cfg(self, key: str, value: Any) -> None:
        self.cfg[key] = value
        self._save()

    def _pair_form(self, card: Any, hint_a: str, hint_b: str, btn: str, on_add: Callable[[str, str], Any]) -> None:
        """Two fields and an Add button; empty fields are pointed out instead of ignored."""
        k = self.kit
        line = k.frame(card)
        line.pack(fill="x", pady=(k.s(4), k.s(6)))
        b = self.tk.Frame(line, bg=line["bg"])
        b.pack(side="right", padx=(k.s(8), 0))
        line.columnconfigure(0, weight=2)
        fields = self.tk.Frame(line, bg=line["bg"])
        fields.pack(side="left", fill="x", expand=True)
        fields.columnconfigure(0, weight=2, uniform="f")
        fields.columnconfigure(1, weight=3, uniform="f")
        e1, e2 = k.entry(fields, hint_a, width=8), k.entry(fields, hint_b, width=8)
        e1.grid(row=0, column=0, sticky="ew", padx=(0, k.s(8)))
        e2.grid(row=0, column=1, sticky="ew")

        def add(_e: Any = None) -> None:
            a, v = e1.get(), e2.get()
            if not a or not v:
                (e1 if not a else e2).entry.focus_set()
                self._show_toast(self.L("Fill in both fields first.", "আগে দুটো ঘরই পূরণ করুন।"), warn=True)
                return
            on_add(a, v)

        k.button(b, btn, add, "primary").pack()
        e1.entry.bind("<Return>", lambda e: e2.entry.focus_set())
        e2.entry.bind("<Return>", add)

    def _item(self, card: Any, left: str, right: str, buttons: list[tuple[str, Callable[[], Any], str]]) -> None:
        """One saved item: 'left → right' with small actions."""
        k, p = self.kit, self.palette
        line = k.frame(card)
        line.pack(fill="x", pady=k.s(3))
        for text, cmd, kind in reversed(buttons):
            k.button(line, text, cmd, kind, small=True).pack(side="right", padx=(k.s(6), 0))
        k.label(line, left, 10, True).pack(side="left")
        if right:
            one = " ".join(right.split())
            k.label(line, "→", 10, fg=p["fg_subtle"]).pack(side="left", padx=k.s(8))
            k.label(line, one[:58] + ("…" if len(one) > 58 else ""), 10, fg=p["fg_muted"]).pack(side="left")

    # ── Home ────────────────────────────────────────────────────────────────

    def _page_home(self, body: Any) -> None:
        k, p, L = self.kit, self.palette, self.L
        code = self.cfg["language"]
        pack = get_pack(code)
        ready = is_pack_installed(code, self.models_dir)

        info = self._update_info
        if info is not None and info.update_available:
            c = k.card(body)
            right = k.row(c, L(f"Update available: v{info.latest_version}", f"নতুন ভার্সন এসেছে: v{info.latest_version}"),
                          L("Your settings, words and language packs are kept.", "আপনার সেটিংস, শব্দ আর ভাষার প্যাক ঠিক থাকবে।"))
            k.button(right, L("See update", "আপডেট দেখুন"), lambda: self._go("settings", "about"), "primary").pack()

        c = k.card(body, pad=24, tint=True)
        if ready:
            right = k.frame(c)
            right.pack(side="right", padx=(k.s(16), 0))
            self._home_mic = k.button(right, self._mic_label(), self.toggle_recording, "primary", min_width=120)
            self._home_mic.pack()
            k.label(c, L(f"Press {self.cfg['hotkey']} and speak", f"{self.cfg['hotkey']} চেপে কথা বলুন"), 17, True).pack(fill="x")
            k.label(c, L("The text appears where your cursor is, in any app. Press it again to stop.",
                         "যেখানে কার্সর আছে সেখানেই লেখা উঠবে, যেকোনো অ্যাপে। থামাতে আবার চাপুন।"),
                    10, fg=p["fg_muted"], wrap=True).pack(fill="x", pady=(k.s(4), 0))
        else:
            right = k.frame(c)
            right.pack(side="right", padx=(k.s(16), 0))
            busy = code in self._downloading_codes
            self._dl_labels[code] = b = k.button(
                right, self._dl_text(code) if busy else L(f"Download ({pack.size_mb:.0f} MB)", f"ডাউনলোড ({pack.size_mb:.0f} MB)"),
                lambda: self._download_pack(code), "primary", min_width=130)
            b.pack()
            b.set_enabled(not busy)
            k.label(c, L(f"Download {pack.name} to start", f"শুরু করতে {pack.native_name} ডাউনলোড করুন"), 17, True).pack(fill="x")
            k.label(c, L("One download. After that it works without internet.", "একবারই ডাউনলোড। এরপর ইন্টারনেট ছাড়াই চলবে।"),
                    10, fg=p["fg_muted"], wrap=True).pack(fill="x", pady=(k.s(4), 0))

        c = k.card(body)
        installed = [x for x in self.cfg["pinned_languages"] if is_pack_installed(x, self.models_dir)]
        opts = [(x, get_pack(x).name) for x in dict.fromkeys([code] + installed)]
        right = k.row(c, L("Speaking language", "কোন ভাষায় বলবেন"),
                      L(f"Switch anywhere with {self.cfg['switch_lang_hotkey']}.", f"যেকোনো জায়গা থেকে {self.cfg['switch_lang_hotkey']} চেপে বদলানো যায়।"))
        if len(opts) > 1:
            k.dropdown(right, opts, code, self._activate_from_settings).pack(side="left", padx=(0, k.s(8)))
        k.button(right, L("Add language", "ভাষা যোগ করুন"), lambda: self._go("languages")).pack(side="left")
        k.separator(c, 4)
        k.label(c, L("Try it here", "এখানে বলে দেখুন"), 10).pack(fill="x", pady=(k.s(6), k.s(6)))
        self._textbox(c, 3).pack(fill="x", pady=(0, k.s(4)))

        snap = self.stats.snapshot()
        row = self.tk.Frame(body, bg=p["win_bg"])
        row.pack(fill="x")
        tiles = (
            (f"{snap.total_words:,}", L("words dictated", "শব্দ বলে লিখেছেন")),
            (f"{snap.minutes_saved:.0f}" + L(" min", " মিনিট"), L("saved vs typing", "টাইপিংয়ের সময় বেঁচেছে")),
            (f"{snap.total_sessions:,}", L("dictations", "বার ব্যবহার")),
        )
        for i, (num, cap) in enumerate(tiles):
            row.columnconfigure(i, weight=1, uniform="t")
            cell = self.tk.Frame(row, bg=p["win_bg"])
            cell.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else k.s(6), 0 if i == 2 else k.s(6)))
            t = k.card(cell)
            k.label(t, num, 20, True).pack(fill="x")
            k.label(t, cap, 9, fg=p["fg_muted"]).pack(fill="x")

        c = k.card(body)
        right = k.row(c, L("Audio file to text", "অডিও ফাইল থেকে লেখা"),
                      L("Voice notes and recordings, with .srt subtitles.", "ভয়েস নোট বা রেকর্ডিং থেকে লেখা, সাথে .srt সাবটাইটেল।"))
        k.button(right, L("Open", "খুলুন"), lambda: self._go("tools", "transcribe")).pack()
        k.separator(c, 4)
        right = k.row(c, L("Live meeting captions", "লাইভ মিটিং ক্যাপশন"),
                      L("Shows what is said on screen and saves the notes when you stop.", "যা বলা হচ্ছে স্ক্রিনে দেখায়, থামালে নোট সেভ করে।"))
        b = k.button(right, L("Stop", "থামান") if self._meeting_mode else L("Start", "শুরু"),
                     lambda: (self.toggle_meeting_captions(), self._refresh("home")))
        b.pack()
        k.separator(c, 4)
        right = k.row(c, L("Quick tour", "কুইক ট্যুর"), L("Five short steps through the app.", "ছোট পাঁচ ধাপে পুরো অ্যাপ।"))
        k.button(right, L("Show", "দেখুন"), self.open_quick_tour).pack()

    def _mic_label(self) -> str:
        return self.L("Stop", "থামান") if self._recording else self.L("Start", "শুরু করুন")

    def _sync_mic_button(self) -> None:
        b = getattr(self, "_home_mic", None)
        try:
            if b is not None and b.winfo_exists():
                b.set_text(self._mic_label())
        except Exception:
            self._home_mic = None

    def _textbox(self, parent: Any, height: int, text: str = "") -> Any:
        k, p = self.kit, self.palette
        box = self.tk.Frame(parent, bg=p["card_border"])
        t = self.tk.Text(
            box, height=height, font=k.font(10), fg=p["fg"], bg=p["input_bg"], insertbackground=p["fg"],
            relief="flat", bd=0, highlightthickness=0, wrap="word", padx=k.s(12), pady=k.s(9),
            selectbackground=p["accent"], selectforeground=p["accent_fg"], undo=True, spacing1=k.s(1), spacing3=k.s(1),
        )
        t.insert("1.0", text)
        t.pack(fill="both", expand=True, padx=1, pady=1)
        k.round_corners(box, k.s(8), p["input_bg"], p["card_border"], parent["bg"])
        box.text = t
        return box

    # ── Languages ───────────────────────────────────────────────────────────

    def _page_languages(self, body: Any) -> None:
        k, p, L = self.kit, self.palette, self.L
        self._heading(body, L("Language packs", "ভাষার প্যাক"),
                      L("Each pack downloads once and then works offline. Pinned languages are the ones your switch shortcut goes through.",
                        "প্রতিটা প্যাক একবার ডাউনলোড হলেই অফলাইনে চলে। পিন করা ভাষাগুলোই শর্টকাট দিয়ে ঘুরে ঘুরে আসে।"))
        c = k.card(body)
        lid_ready = is_tinylid_installed(self.models_dir)
        desc = L("Listens to your first two seconds and picks between your pinned languages.",
                 "প্রথম দুই সেকেন্ড শুনে পিন করা ভাষাগুলোর মধ্যে ঠিকটা বেছে নেয়।")
        if lid_ready:
            self._cfg_toggle(c, "auto_detect_language_lid", L("Detect language automatically", "নিজে থেকে ভাষা চিনবে"), desc)
        else:
            right = k.row(c, L("Detect language automatically", "নিজে থেকে ভাষা চিনবে"), desc)
            self._lid_btn = k.button(right, L("Download (4 MB)", "ডাউনলোড (4 MB)"), self._download_lid)
            self._lid_btn.pack()

        top = self.tk.Frame(body, bg=p["win_bg"])
        top.pack(fill="x", pady=(k.s(4), k.s(10)))
        seg = k.segmented(top, [("all", L("All", "সব")), ("installed", L("Installed", "ইনস্টল করা"))], self._lang_filter,
                          lambda v: (setattr(self, "_lang_filter", v), self._populate_lang_rows()))
        seg.pack(side="right", padx=(k.s(10), 0))
        ent = k.entry(top, L("Search 74 languages", "৭৪টি ভাষায় খুঁজুন"), self._lang_search_query)
        ent.pack(side="left", fill="x", expand=True)
        ent.entry.bind("<KeyRelease>", lambda e: self._on_lang_search(ent.get()), add="+")
        self._lang_holder = self.tk.Frame(body, bg=p["win_bg"])
        self._lang_holder.pack(fill="x")
        self._populate_lang_rows()

    def _on_lang_search(self, query: str) -> None:
        if query == self._lang_search_query:
            return
        self._lang_search_query = query
        if self._lang_after:
            self.root.after_cancel(self._lang_after)
        self._lang_after = self.root.after(140, self._populate_lang_rows)

    def _populate_lang_rows(self) -> None:
        self._lang_after = None
        holder = self._lang_holder
        if holder is None or not holder.winfo_exists():
            return
        for ch in holder.winfo_children():
            ch.destroy()
        k, p, L = self.kit, self.palette, self.L
        active = self.cfg["language"]
        pinned = set(self.cfg.get("pinned_languages", []))
        have = {pk.code: is_pack_installed(pk.code, self.models_dir) for pk in PACK_BY_CODE.values()}
        packs = search_packs(self._lang_search_query)
        if self._lang_filter == "installed":
            packs = [x for x in packs if have[x.code]]
        packs.sort(key=lambda x: (x.code != active, not have[x.code], x.code not in pinned, x.name))
        c = k.card(holder, pad=14)
        if not packs:
            msg = (L("No language packs installed yet.", "এখনো কোনো ভাষা ইনস্টল করা নেই।") if self._lang_filter == "installed" and not self._lang_search_query
                   else L(f"No language matches “{self._lang_search_query}”.", f"“{self._lang_search_query}” নামে কোনো ভাষা নেই।"))
            k.label(c, msg, 10, fg=p["fg_muted"]).pack(pady=k.s(20))
            return
        self._lang_gen += 1
        self._add_lang_rows(c, packs, 0, self._lang_gen, active, pinned, have)

    def _add_lang_rows(self, c: Any, packs: list, start: int, gen: int, active: str, pinned: set, have: dict) -> None:
        """Draw the visible rows at once and the rest in small batches, so typing stays smooth."""
        if gen != self._lang_gen or not c.winfo_exists():
            return
        k, p, L = self.kit, self.palette, self.L
        end = start + 14
        for i, x in enumerate(packs[start:end], start):
            if i:
                self.tk.Frame(c, bg=p["card_border"], height=1).pack(fill="x", pady=k.s(3))
            line = k.frame(c)
            line.pack(fill="x", pady=k.s(4))
            btns = k.frame(line)
            btns.pack(side="right")
            if x.code in self._downloading_codes:
                b = k.button(btns, self._dl_text(x.code), lambda: None, small=True)
                b.pack(side="right")
                b.set_enabled(False)
                self._dl_labels[x.code] = b
            elif have[x.code]:
                if x.code != active:
                    k.button(btns, L("Use", "ব্যবহার"), lambda c_=x.code: self._activate_from_settings(c_), small=True).pack(side="right", padx=(k.s(6), 0))
                    k.button(btns, L("Remove", "মুছুন"), lambda c_=x.code: self._delete_pack(c_), "danger", small=True).pack(side="right", padx=(k.s(6), 0))
                    k.button(btns, L("Unpin", "আনপিন") if x.code in pinned else L("Pin", "পিন"),
                             lambda c_=x.code: self._toggle_pin(c_), small=True).pack(side="right")
            else:
                k.button(btns, L("Download", "ডাউনলোড"), lambda c_=x.code: self._download_pack(c_), small=True).pack(side="right")
            title = x.name if x.native_name == x.name else f"{x.name}  ·  {x.native_name}"
            k.label(line, title, 10, x.code == active).pack(fill="x")
            bits = []
            if x.code == active:
                bits.append(L("In use", "ব্যবহার হচ্ছে") if have[x.code] else L("Selected, not downloaded yet", "বাছাই করা, এখনো ডাউনলোড হয়নি"))
            elif have[x.code]:
                bits.append(L("Installed", "ইনস্টল করা"))
            if x.code in pinned and have[x.code]:
                bits.append(L("Pinned", "পিন করা"))
            bits.append(f"{x.size_mb:.0f} MB")
            k.label(line, "  ·  ".join(bits), 9, fg=p["fg_muted"]).pack(fill="x", pady=(k.s(1), 0))
        if end < len(packs):
            self.root.after(15, lambda: self._add_lang_rows(c, packs, end, gen, active, pinned, have))

    def _dl_text(self, code: str) -> str:
        pct = self._dl_percent.get(code)
        base = self.L("Downloading", "ডাউনলোড হচ্ছে")
        return f"{base} {pct}%" if pct is not None else f"{base}…"

    def _download_pack(self, code: str) -> None:
        if code in self._downloading_codes:
            return
        self._downloading_codes.add(code)
        self._dl_percent.pop(code, None)
        self._refresh("languages", "home")

        def progress(msg: str) -> None:
            import re
            m = re.search(r"(\d+)(?:\.\d+)?\s*%", str(msg))
            if m:
                self._post(lambda v=int(m.group(1)): self._dl_progress(code, v))

        def work() -> None:
            try:
                ensure_pack_downloaded(code, self.models_dir, progress_cb=progress)
                self._ui_queue.put(("download_done", code, True, ""))
            except Exception as exc:
                self._ui_queue.put(("download_done", code, False, str(exc)))

        self._bg(work)

    def _dl_progress(self, code: str, pct: int) -> None:
        self._dl_percent[code] = pct
        b = self._dl_labels.get(code)
        try:
            if b is not None and b.winfo_exists():
                b.set_text(self._dl_text(code))
        except Exception:
            self._dl_labels.pop(code, None)

    def _download_lid(self) -> None:
        self._lid_btn.set_enabled(False)
        self._lid_btn.set_text(self._dl_text(""))

        def work() -> None:
            try:
                ensure_tinylid_downloaded(self.models_dir)
                self._set_cfg("auto_detect_language_lid", True)
                self._post(lambda: self._show_toast(self.L("Automatic language detection is on.", "নিজে থেকে ভাষা চেনা চালু হয়েছে।")))
            except Exception as exc:
                self._post(lambda e=exc: self._show_toast(self.L(f"Download failed: {e}", f"ডাউনলোড হয়নি: {e}"), warn=True, duration_ms=5000))
            self._post(lambda: self._refresh("languages"))

        self._bg(work)

    def _delete_pack(self, code: str) -> None:
        from tkinter import messagebox

        name = get_pack(code).name
        if not messagebox.askyesno(
            self.L("Remove language", "ভাষা মুছুন"),
            self.L(f"Remove {name}? You can download it again later.", f"{name} মুছবেন? পরে আবার ডাউনলোড করা যাবে।"),
            parent=self.settings_win,
        ):
            return
        protected = {c for c in self.cfg.get("pinned_languages", []) if c != code} | {self.cfg["language"]}
        removed = delete_pack_files(code, self.models_dir, protected_codes=protected)
        if code in self.cfg["pinned_languages"] and len(self.cfg["pinned_languages"]) > 1:
            self.cfg["pinned_languages"].remove(code)
        self._save()
        if not removed:
            self._show_toast(self.L(f"{name} shares its file with another pinned language, so the file was kept.",
                                    f"{name} আর পিন করা অন্য ভাষা একই ফাইল ব্যবহার করে, তাই ফাইলটা রাখা হয়েছে।"), duration_ms=4500)
        self._refresh("languages")

    def _toggle_pin(self, code: str) -> None:
        pins = list(self.cfg.get("pinned_languages", []))
        if code in pins:
            if code != self.cfg["language"]:
                pins.remove(code)
        else:
            pins.append(code)
        self._set_cfg("pinned_languages", pins)
        self._refresh("languages")

    def _activate_from_settings(self, code: str) -> None:
        self.set_active_language(code)
        self._refresh("languages", "home")

    # ── Tools ───────────────────────────────────────────────────────────────

    def _page_tools_transcribe(self, body: Any) -> None:
        k, p, L, tx = self.kit, self.palette, self.L, self._tx
        c = k.card(body)
        right = k.row(c, L("Choose a recording", "রেকর্ডিং বাছাই করুন"),
                      L("WhatsApp voice notes, .mp3, .wav, .m4a, .ogg, .opus, .flac or .webm. It never leaves this computer.",
                        "WhatsApp ভয়েস নোট, .mp3, .wav, .m4a, .ogg, .opus, .flac বা .webm। ফাইল এই কম্পিউটারেই থাকে।"))
        b = k.button(right, L("Choose file", "ফাইল বাছুন"), self._pick_audio, "primary")
        b.pack()
        b.set_enabled(not tx["busy"])
        self._tx_status = k.label(c, tx["status"] or L(f"Language: {get_pack(self.cfg['language']).name}", f"ভাষা: {get_pack(self.cfg['language']).name}"),
                                  9, fg=p["danger"] if tx["error"] else p["fg_muted"], wrap=True)
        self._tx_status.pack(fill="x", pady=(k.s(4), 0))

        c = k.card(body)
        box = self._textbox(c, 13, tx["text"])
        box.pack(fill="x")
        self._tx_box = box.text
        box.text.bind("<KeyRelease>", lambda e: tx.__setitem__("text", box.text.get("1.0", "end").strip()))
        line = k.frame(c)
        line.pack(fill="x", pady=(k.s(12), 0))
        acts = (
            (L("Copy text", "কপি"), self._tx_copy, bool(tx["text"])),
            (L("Save subtitles (.srt)", "সাবটাইটেল (.srt)"), lambda: self._tx_subs("srt"), tx["result"] is not None),
            (L("Save .vtt", ".vtt সেভ"), lambda: self._tx_subs("vtt"), tx["result"] is not None),
            (L("Save summary (.md)", "সারাংশ (.md)"), self._tx_summary, bool(tx["text"])),
        )
        for text, cmd, on in acts:
            b = k.button(line, text, cmd)
            b.pack(side="left", padx=(0, k.s(8)))
            b.set_enabled(on)

    def _tx_set(self, status: str, error: bool = False) -> None:
        self._tx.update(status=status, error=error)
        try:
            if self._tx_status is not None and self._tx_status.winfo_exists():
                self._tx_status.configure(text=status, fg=self.palette["danger"] if error else self.palette["fg_muted"])
        except Exception:
            self._tx_status = None

    def _pick_audio(self) -> None:
        from tkinter import filedialog

        if not is_pack_installed(self.cfg["language"], self.models_dir):
            self._show_toast(self.t("err_no_model"), warn=True)
            return
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_AUDIO_EXTENSIONS))
        fp = filedialog.askopenfilename(
            parent=self.settings_win, title=self.L("Choose a recording", "রেকর্ডিং বাছাই করুন"),
            filetypes=[(self.L("Audio files", "অডিও ফাইল"), exts), (self.L("All files", "সব ফাইল"), "*.*")],
        )
        if fp:
            self.transcribe_file(Path(fp))

    def transcribe_file(self, path: Path) -> None:
        if self._tx["busy"]:
            return
        self._tx.update(busy=True, text="", result=None, error=False,
                        status=self.L(f"Reading {path.name}…", f"{path.name} পড়া হচ্ছে…"))
        self._refresh("tools.transcribe")

        def work() -> None:
            try:
                res = transcribe_audio_file(
                    audio_path=path, models_dir=self.models_dir, language=self.cfg["language"],
                    auto_detect_lid=bool(self.cfg.get("auto_detect_language_lid", False)),
                    allowed_languages=self.cfg.get("pinned_languages", ["en"]),
                    snippets=self.cfg.get("snippets", {}),
                    smart_auto_format=bool(self.cfg.get("smart_auto_format", True)),
                    memory=self.memory,
                    progress_cb=lambda m: self._post(lambda: self._tx_set(str(m))),
                )
                mins = f"{int(res.duration_seconds // 60)}:{int(res.duration_seconds % 60):02d}"
                name = get_pack(res.detected_language).name
                msg = (f"{path.name}  ·  {name}  ·  {mins}" if res.final_text
                       else self.L("No speech was found in this file.", "এই ফাইলে কোনো কথা পাওয়া যায়নি।"))
                self._tx.update(text=res.final_text, result=res if res.final_text else None, status=msg, error=not res.final_text)
            except Exception as exc:
                self._tx.update(status=self.L(f"Could not transcribe: {exc}", f"লেখা বের করা যায়নি: {exc}"), error=True)
            self._tx["busy"] = False
            self._post(lambda: self._refresh("tools.transcribe"))

        self._bg(work)

    def _tx_copy(self) -> None:
        self.typer.copy_only(self._tx["text"])
        self._show_toast(self.t("toast_copied"))

    def _ask_save(self, ext: str, name: str) -> Optional[Path]:
        from tkinter import filedialog

        fp = filedialog.asksaveasfilename(parent=self.settings_win, defaultextension=ext, initialfile=name,
                                          filetypes=[(ext, f"*{ext}")])
        return Path(fp) if fp else None

    def _tx_subs(self, fmt: str) -> None:
        res = self._tx["result"]
        out = self._ask_save(f".{fmt}", f"{Path(res.source_file).stem}.{fmt}")
        if out:
            res.export_subtitles(out, fmt)
            self._show_toast(self.L(f"Saved {out.name}", f"{out.name} সেভ হয়েছে"))

    def _tx_summary(self) -> None:
        out = self._ask_save(".md", "summary.md")
        if out:
            s = summarize_transcript(self._tx["text"], title="Voice Note Summary")
            out.write_text(s.markdown, encoding="utf-8")
            self._show_toast(self.L(f"Saved {out.name}", f"{out.name} সেভ হয়েছে"))

    def _page_tools_templates(self, body: Any) -> None:
        k, p, L = self.kit, self.palette, self.L
        self._heading(body, L("Templates", "টেমপ্লেট"),
                      L("Save text you use often. Say “paste template” and its name to insert it.",
                        "যে লেখা বারবার লাগে তা সেভ রাখুন। “টেমপ্লেট” আর নামটা বললেই বসে যাবে।"))
        c = k.card(body)

        def add(name: str, text: str) -> None:
            self.clipboard_ring.pin_template(name, text)
            self._refresh("tools.templates")

        self._pair_form(c, L("Name, e.g. address", "নাম, যেমন ঠিকানা"), L("Text to insert", "যে লেখা বসবে"),
                        L("+ Pin Template", "+ যোগ করুন"), add)
        items = self.clipboard_ring.pinned_templates()
        for t in items:
            self._item(c, t.name, t.text, [
                (L("Copy", "কপি"), lambda x=t.text: (self.typer.copy_only(x), self._show_toast(self.t("toast_copied"))), "secondary"),
                (L("Delete", "মুছুন"), lambda n=t.name: (self.clipboard_ring.unpin_template(n), self._refresh("tools.templates")), "danger"),
            ])
        if not items:
            k.label(c, L("No templates yet.", "এখনো কোনো টেমপ্লেট নেই।"), 10, fg=p["fg_muted"]).pack(fill="x", pady=(k.s(6), 0))

    def _page_tools_history(self, body: Any) -> None:
        k, p, L = self.kit, self.palette, self.L
        self._heading(body, L("Dictation history", "আগের লেখাগুলো"),
                      L("Kept only on this computer. Private mode pauses it.", "শুধু এই কম্পিউটারেই থাকে। প্রাইভেট মোডে জমা হয় না।"))
        top = self.tk.Frame(body, bg=p["win_bg"])
        top.pack(fill="x", pady=(0, k.s(10)))
        k.button(top, L("Clear all", "সব মুছুন"), self._clear_history, "danger").pack(side="right", padx=(k.s(8), 0))
        k.button(top, L("Export", "এক্সপোর্ট"), self._export_history).pack(side="right", padx=(k.s(8), 0))
        ent = k.entry(top, L("Search your dictations", "লেখার মধ্যে খুঁজুন"), self._hist_query)
        ent.pack(side="left", fill="x", expand=True)
        self._hist_holder = self.tk.Frame(body, bg=p["win_bg"])
        self._hist_holder.pack(fill="x")

        def search(_e: Any) -> None:
            if ent.get() != self._hist_query:
                self._hist_query = ent.get()
                self._populate_history()

        ent.entry.bind("<KeyRelease>", search, add="+")
        self._populate_history()

    def _populate_history(self) -> None:
        k, p, L = self.kit, self.palette, self.L
        for ch in self._hist_holder.winfo_children():
            ch.destroy()
        items = self.history_store.search(self._hist_query, limit=60)
        if not items:
            c = k.card(self._hist_holder)
            k.label(c, L("Nothing found.", "কিছু পাওয়া যায়নি।") if self._hist_query else
                    L(f"Nothing yet. Press {self.cfg['hotkey']} and say something.", f"এখনো কিছু নেই। {self.cfg['hotkey']} চেপে কিছু বলুন।"),
                    10, fg=p["fg_muted"]).pack(pady=k.s(20))
            return
        c = k.card(self._hist_holder)
        for i, e in enumerate(items):
            if i:
                k.separator(c, 6)
            line = k.frame(c)
            line.pack(fill="x")
            k.button(line, L("Copy", "কপি"), lambda x=e.text: (self.typer.copy_only(x), self._show_toast(self.t("toast_copied"))),
                     small=True).pack(side="right", anchor="n", padx=(k.s(12), 0))
            txt = k.frame(line)
            txt.pack(side="left", fill="x", expand=True)
            k.label(txt, e.text, 10, wrap=True).pack(fill="x")
            name = get_pack(e.language).name if e.language in PACK_BY_CODE else e.language
            k.label(txt, f"{e.timestamp[:16].replace('T', '  ')}  ·  {name}", 9, fg=p["fg_muted"]).pack(fill="x", pady=(k.s(2), 0))

    def _page_tools_training(self, body: Any) -> None:
        k, p, L = self.kit, self.palette, self.L
        refresh = lambda: self._refresh("tools.training")
        c = k.card(body)
        self._cfg_toggle(c, "save_training_audio", L("Keep my recordings", "আমার রেকর্ডিং রাখুন"),
                         L("Saves each dictation up to 30 seconds with its text, on this computer only. Nothing is ever sent by itself.",
                           "৩০ সেকেন্ড পর্যন্ত প্রতিটা কথা আর তার লেখা শুধু এই কম্পিউটারে থাকে। নিজে থেকে কোথাও যায় না।"))
        clips = self.trainer.clips()
        ready = [r for r in clips if r["reviewed"]]
        todo = [r for r in clips if not r["reviewed"]]
        k.separator(c, 2)
        mins = sum(r["seconds"] for r in ready) / 60
        right = k.row(c, L(f"{len(ready)} checked, {mins:.1f} minutes", f"{len(ready)}টা দেখা হয়েছে, {mins:.1f} মিনিট"),
                      L("Save them as one file to train a better language pack.", "একটা ফাইলে সেভ করে ভাষার প্যাক ট্রেন করা যায়।"))

        def export() -> None:
            out = self._ask_save(".zip", "tinyasr-training.zip")
            if out:
                n = self.trainer.export_training_zip(out)
                self._show_toast(L(f"Saved {n} recordings", f"{n}টা রেকর্ডিং সেভ হয়েছে"))

        b = k.button(right, L("Save file", "ফাইল সেভ করুন"), export, "primary" if ready else "secondary")
        b.pack()
        b.set_enabled(bool(ready))

        self._heading(body, L(f"To check ({len(todo)})", f"দেখা বাকি ({len(todo)})"),
                      L("Listen, correct the text so it is exactly what you said, then press Correct.",
                        "শুনুন, যা বলেছেন হুবহু সেটা লিখুন, তারপর ঠিক আছে চাপুন।"))
        c = k.card(body)
        if not todo:
            k.label(c, L("Nothing to check.", "দেখার মতো কিছু নেই।") if self.cfg.get("save_training_audio") else
                    L("Turn on Keep my recordings, then dictate as usual.", "উপরে রেকর্ডিং রাখা চালু করুন, তারপর স্বাভাবিকভাবে কথা বলুন।"),
                    10, fg=p["fg_muted"]).pack(pady=k.s(18))
        for i, r in enumerate(todo[:20]):
            if i:
                k.separator(c, 6)
            line = k.frame(c)
            line.pack(fill="x", pady=k.s(4))
            k.button(line, L("Play", "শুনুন"), lambda r=r: self._play_clip(r), small=True).pack(side="left", padx=(0, k.s(8)))
            k.button(line, L("Delete", "মুছুন"), lambda r=r: (self.trainer.delete_clip(r["id"]), refresh()), "danger", small=True).pack(side="right", padx=(k.s(6), 0))
            ent = k.entry(line, "", r["text"])
            k.button(line, L("Correct", "ঠিক আছে"), lambda r=r, e=ent: (self.trainer.review_clip(r["id"], e.get()), refresh()), small=True).pack(side="right", padx=(k.s(8), 0))
            ent.pack(side="left", fill="x", expand=True)

    def _play_clip(self, row: dict) -> None:
        try:
            import wave

            import numpy as np
            import sounddevice as sd

            with wave.open(str(self.trainer.training_dir / row["audio"])) as w:
                sd.play(np.frombuffer(w.readframes(w.getnframes()), "<i2"), w.getframerate())
        except Exception as exc:
            self._show_toast(str(exc), warn=True)

    def _clear_history(self) -> None:
        from tkinter import messagebox

        if messagebox.askyesno(self.L("Clear history", "হিস্ট্রি মুছুন"),
                               self.L("Delete every saved dictation? This cannot be undone.", "জমা সব লেখা মুছে যাবে, আর ফেরানো যাবে না। মুছবেন?"),
                               parent=self.settings_win):
            self.history_store.clear()
            self.clipboard_ring.clear_recent()
            self._refresh("tools.history")

    def _export_history(self) -> None:
        out = self._ask_save(".md", "dictation-history.md")
        if out:
            out.write_text(self.history_store.export("md", self._hist_query), encoding="utf-8")
            self._show_toast(self.L(f"Saved {out.name}", f"{out.name} সেভ হয়েছে"))

    # ── Smart Rules ─────────────────────────────────────────────────────────

    def _page_rules_words(self, body: Any) -> None:
        k, L = self.kit, self.L
        refresh = lambda: self._refresh("rules.words")
        rm = L("Delete", "মুছুন")

        self._heading(body, L("Names and details", "নাম ও নিজের তথ্য"),
                      L("Teach your name, email or brand once. It is spelled your way in every language.",
                        "নিজের নাম, ইমেইল বা ব্র্যান্ড একবার শিখিয়ে দিন। যে ভাষাতেই বলুন, বানান ঠিক থাকবে।"))
        c = k.card(body)

        def teach(a: str, v: str) -> None:
            self.memory.teach_personal_term(a, v)
            self._show_toast(L(f"Learned: {v}", f"শিখে নিয়েছে: {v}"))
            refresh()

        self._pair_form(c, L("When I say: my email", "যখন বলি: আমার ইমেইল"), L("Write: you@example.com", "লিখবে: you@example.com"), L("Teach", "শেখান"), teach)
        for a, v in list(self.memory.personal_lexicon.items()):
            self._item(c, a, v, [(rm, lambda a=a: (self.memory.remove_personal_term(a), refresh()), "danger")])

        self._heading(body, L("Spelling corrections", "বানান সংশোধন"),
                      L("If a word keeps coming out wrong, fix it here once.", "কোনো শব্দ বারবার ভুল এলে এখানে একবার ঠিক করে দিন।"))
        c = k.card(body)

        def fix(a: str, v: str) -> None:
            self.trainer.record_training_sample(raw_asr=a, corrected_text=v, primary_lang=self.cfg["language"])
            self._show_toast(L(f"Learned: {a} → {v}", f"শিখে নিয়েছে: {a} → {v}"))
            refresh()

        self._pair_form(c, L("Wrong word", "ভুল শব্দ"), L("Correct spelling", "ঠিক বানান"), L("Fix", "ঠিক করুন"), fix)
        for wrong, right in list(self.memory.corrections.items()):
            shown = right.get("right", "") if isinstance(right, dict) else str(getattr(right, "right", right))
            self._item(c, wrong, shown, [(rm, lambda w=wrong: (self.memory.remove_correction(w), refresh()), "danger")])

        self._heading(body, L("Snippets", "স্নিপেট"),
                      L("Say a short phrase, get longer text.", "ছোট করে বলুন, পুরো লেখাটা বসে যাবে।"))
        c = k.card(body)

        def snip(a: str, v: str) -> None:
            self.cfg["snippets"][a] = v
            self._save()
            refresh()

        def unsnip(a: str) -> None:
            self.cfg["snippets"].pop(a, None)
            self._save()
            refresh()

        self._pair_form(c, L("Phrase: next js", "যা বলবেন: next js"), L("Text: Next.js", "যা লিখবে: Next.js"), L("Add", "যোগ করুন"), snip)
        for a, v in list(self.cfg.get("snippets", {}).items()):
            self._item(c, a, v, [(rm, lambda a=a: unsnip(a), "danger")])

    def _page_rules_commands(self, body: Any) -> None:
        k, L = self.kit, self.L
        c = k.card(body)
        self._cfg_toggle(c, "voice_commands", L("Basic commands", "সাধারণ কমান্ড"),
                         L("“new line”, “new paragraph”, “undo last”.", "“নতুন লাইন”, “নতুন প্যারাগ্রাফ”, “মুছে ফেলো”।"), True)
        k.separator(c, 2)
        self._cfg_toggle(c, "voice_cursor_edit", L("Editing by voice", "কথায় এডিট"),
                         L("“delete last word”, “select all”, “copy all”, “go to end of line”.", "“শেষ শব্দ মুছো”, “সব সিলেক্ট করো”, “সব কপি করো”।"), True)
        k.separator(c, 2)
        self._cfg_toggle(c, "spreadsheet_entry_mode", L("Spreadsheet mode", "স্প্রেডশিট মোড"),
                         L("“next cell” presses Tab, “next row” presses Enter.", "“পরের ঘর” বললে Tab, “পরের সারি” বললে Enter।"))
        k.separator(c, 2)
        self._cfg_toggle(c, "cli_voice_commands", L("Terminal commands", "টার্মিনাল কমান্ড"),
                         L("Types “git status”, “run tests” and similar. Never presses Enter for you.", "“git status”, “run tests” ইত্যাদি লিখে দেয়। Enter নিজে চাপে না।"))

        self._heading(body, L("Open things by voice", "কথায় অ্যাপ বা সাইট খোলা"),
                      L("Say “open” and the name of any installed app, or one of the phrases below, on its own.",
                        "যেকোনো অ্যাপের নাম বলে “খোলো” বলুন, অথবা নিচের কোনো বাক্য আলাদা করে বলুন।"))
        c = k.card(body)
        self._cfg_toggle(c, "voice_macros_enabled", L("Voice macros", "ভয়েস ম্যাক্রো"), "", True)
        k.separator(c, 4)

        self._macro_form(c)
        for m in self.macros.list_macros():
            target = m.label if m.action_type in ("builtin", "installed_app") else m.target
            self._item(c, m.trigger, target, [(L("Delete", "মুছুন"), lambda t=m.trigger: (self.macros.remove_macro(t), self._refresh("rules.commands")), "danger")])

    def _macro_form(self, card: Any) -> None:
        """What to say, then what it does. Apps are picked by name, so nobody has to look up a path."""
        k, L = self.kit, self.L
        picked: dict[str, Any] = {"v": None}
        k.label(card, L("Add your own", "নিজের কমান্ড যোগ করুন"), 10, True).pack(anchor="w", pady=(k.s(4), k.s(4)))
        line = k.frame(card)
        line.pack(fill="x", pady=(0, k.s(6)))
        side = k.frame(line)
        side.pack(side="right", padx=(k.s(8), 0))
        fields = k.frame(line)
        fields.pack(side="left", fill="x", expand=True)
        fields.columnconfigure(0, weight=1, uniform="f")
        fields.columnconfigure(1, weight=1, uniform="f")
        say = k.entry(fields, L("When I say…", "আমি যখন বলব…"), width=8)
        do = k.entry(fields, L("Open: app, site or action", "খুলবে: অ্যাপ, সাইট বা কাজ"), width=8)
        say.grid(row=0, column=0, sticky="ew", padx=(0, k.s(8)))
        do.grid(row=0, column=1, sticky="ew")
        found = k.frame(card)
        found.pack(fill="x", pady=(0, k.s(6)))
        actions = [(target, L(en, bn)) for target, en, bn in QUICK_ACTIONS]

        def choose(choice: tuple[str, str, str]) -> None:
            picked["v"] = choice
            do.set(choice[0])
            if not say.get():
                name = choice[0].lower()
                say.set(name if choice[1] == "builtin" else L(f"open {name}", f"{name} খোলো"))
            say.entry.focus_set()

        def suggest(_e: Any = None) -> None:
            if picked["v"] is not None and do.get() != picked["v"][0]:
                picked["v"] = None
            for w in found.winfo_children():
                w.destroy()
            row, used = None, 0
            for choice in self.app_launcher.choices(do.get(), actions):
                if row is None or used > k.s(440):
                    row, used = k.frame(found), 0
                    row.pack(fill="x", pady=(0, k.s(4)))
                text = choice[0] if len(choice[0]) <= 26 else choice[0][:25] + "…"
                b = k.button(row, text, lambda ch=choice: choose(ch), small=True)
                b.pack(side="left", padx=(0, k.s(6)))
                used += b.winfo_reqwidth() + k.s(6)

        def browse() -> None:
            from tkinter import filedialog

            path = filedialog.askopenfilename(parent=self.settings_win, title=L("Choose an app or file", "অ্যাপ বা ফাইল বাছুন"))
            if path:
                choose((path.rsplit("/", 1)[-1], "open_app", path))

        def add(_e: Any = None) -> None:
            phrase, typed = say.get(), do.get()
            if not phrase or not typed:
                (say if not phrase else do).entry.focus_set()
                self._show_toast(L("Fill in both fields first.", "আগে দুটো ঘরই পূরণ করুন।"), warn=True)
                return
            label, kind, target = picked["v"] or self._macro_target(typed, actions) or ("", "", "")
            if not target:
                self._show_toast(L("Nothing found with that name. Pick one from the list or use Browse.",
                                   "এই নামে কিছু পাওয়া যায়নি। তালিকা থেকে বাছুন, অথবা “খুঁজুন” চাপুন।"), warn=True)
                return
            try:
                self.macros.add_macro(phrase, kind, target, label)
                self._refresh("rules.commands")
            except Exception as exc:
                self._show_toast(str(exc), warn=True)

        k.button(side, L("Browse", "খুঁজুন"), browse).pack(side="left", padx=(0, k.s(6)))
        k.button(side, L("+ Add Macro", "+ যোগ করুন"), add, "primary").pack(side="left")
        say.entry.bind("<Return>", lambda e: do.entry.focus_set())
        do.entry.bind("<Return>", add)
        do.entry.bind("<KeyRelease>", suggest, add="+")
        suggest()

    def _macro_target(self, typed: str, actions: list[tuple[str, str]]) -> Optional[tuple[str, str, str]]:
        """Turn a typed name, link or path into (label, kind, target)."""
        text = typed.strip().strip('"')
        if text.startswith(("http://", "https://")):
            return text, "open_url", text
        if os.path.exists(text):
            return os.path.basename(text) or text, "open_app", text
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", text):
            return text, "open_url", "https://" + text
        found = self.app_launcher.choices(text, actions, limit=1)
        return found[0] if found else None

    def _page_rules_format(self, body: Any) -> None:
        k, L = self.kit, self.L
        c = k.card(body)
        right = k.row(c, L("Writing style", "লেখার ধরন"), L("How dictated text is shaped before it is typed.", "টাইপ হওয়ার আগে লেখা কীভাবে সাজানো হবে।"))
        k.segmented(right, [("raw", "Raw"), ("chat", "Chat"), ("email", "Email"), ("code", "Code")],
                    self.cfg.get("dictation_profile", "chat"), lambda v: self._set_cfg("dictation_profile", v)).pack()
        k.separator(c, 2)
        self._cfg_toggle(c, "app_auto_profile", L("Choose the style by app", "অ্যাপ দেখে ধরন ঠিক করবে"),
                         L("VS Code uses Code, Outlook uses Email, WhatsApp uses Chat.", "VS Code-এ Code, Outlook-এ Email, WhatsApp-এ Chat।"), True)

        self._heading(body, L("Clean up", "লেখা গোছানো"))
        c = k.card(body)
        rows = (
            ("smart_auto_format", L("Capital letters and spacing", "বড় হাতের অক্ষর ও স্পেস"), "", True),
            ("number_formatting", L("Numbers and money", "সংখ্যা ও টাকা"), L("“five hundred dollars” becomes $500.", "“পাঁচ হাজার টাকা” হবে ৫,০০০ টাকা।"), True),
            ("filler_cleaner", L("Remove filler words", "বাড়তি শব্দ বাদ"), L("Drops “um” and “uh”, keeps words that carry meaning.", "“উম”, “হুম” বাদ যাবে; অর্থ আছে এমন শব্দ থাকবে।"), False),
            ("tinypar_enabled", L("Split long text into paragraphs", "লম্বা লেখা প্যারায় ভাগ"), "", False),
            ("voice_symbols_enabled", L("Symbols and emoji", "চিহ্ন ও ইমোজি"), L("“check mark”, “arrow right”, “smile emoji”.", "“check mark”, “arrow right”, “smile emoji”।"), False),
            ("profanity_masking", L("Mask swear words", "খারাপ শব্দ ঢেকে দেওয়া"), "", False),
        )
        for i, (key, t, d, dv) in enumerate(rows):
            if i:
                k.separator(c, 2)
            self._cfg_toggle(c, key, t, d, dv)

        self._heading(body, L("Language by app", "অ্যাপ অনুযায়ী ভাষা"),
                      L("Switch language automatically when an app is in front.", "কোনো অ্যাপ সামনে এলে ভাষা নিজেই বদলে যাবে।"))
        c = k.card(body)
        line = k.frame(c)
        line.pack(fill="x", pady=(k.s(4), k.s(6)))
        ent = k.entry(line, L("App file name, e.g. whatsapp.exe", "অ্যাপের ফাইলের নাম, যেমন whatsapp.exe"))
        choice = {"v": self.cfg["language"]}
        codes = [x for x in self.cfg["pinned_languages"] if x in PACK_BY_CODE] or [self.cfg["language"]]

        def add() -> None:
            exe = ent.get().lower()
            if not exe:
                ent.entry.focus_set()
                self._show_toast(L("Type the app's file name first.", "আগে অ্যাপের ফাইলের নাম লিখুন।"), warn=True)
                return
            self.cfg["per_app_languages"][exe] = choice["v"]
            self._save()
            self._refresh("rules.format")

        k.button(line, L("Add", "যোগ করুন"), add, "primary").pack(side="right", padx=(k.s(8), 0))
        k.dropdown(line, [(x, get_pack(x).name) for x in codes], choice["v"] if choice["v"] in codes else codes[0],
                   lambda v: choice.__setitem__("v", v)).pack(side="right", padx=(k.s(8), 0))
        ent.pack(side="left", fill="x", expand=True)

        def drop(exe: str) -> None:
            self.cfg["per_app_languages"].pop(exe, None)
            self._save()
            self._refresh("rules.format")

        for exe, code in list(self.cfg.get("per_app_languages", {}).items()):
            self._item(c, exe, get_pack(code).name, [(L("Delete", "মুছুন"), lambda e=exe: drop(e), "danger")])

        self._heading(body, L("Local AI polish", "লোকাল AI দিয়ে ঠিক করা"))
        c = k.card(body)
        self._cfg_toggle(c, "ollama_enabled", L("Fix grammar with Ollama", "Ollama দিয়ে ব্যাকরণ ঠিক করা"),
                         L("Needs Ollama running on this computer. Adds a short delay.", "এই কম্পিউটারে Ollama চালু থাকতে হবে। একটু সময় বেশি লাগে।"),
                         after=lambda v: self._refresh("rules.format"))
        if self.cfg.get("ollama_enabled"):
            right = k.row(c, L("Model", "মডেল"))
            e = k.entry(right, "llama3.2:1b", str(self.cfg.get("ollama_model", "")), 20)
            e.pack()
            e.entry.bind("<KeyRelease>", lambda ev: self._set_cfg("ollama_model", e.get() or "llama3.2:1b"), add="+")

    # ── Settings ────────────────────────────────────────────────────────────

    def _page_settings_general(self, body: Any) -> None:
        k, L = self.kit, self.L
        self._heading(body, L("Appearance", "চেহারা"))
        c = k.card(body)
        right = k.row(c, L("App language", "অ্যাপের ভাষা"))
        k.segmented(right, [("en", "English"), ("bn", "বাংলা")], self.cfg["ui_language"], self._set_ui_lang).pack()
        k.separator(c, 2)
        right = k.row(c, L("Theme", "থিম"))
        k.theme_picker(c, [(t, self.THEMES[t]) for t in ("graphite", "midnight", "nordic", "paper", "sand")],
                       self.cfg["theme"], self._set_theme).pack(anchor="w", pady=(0, k.s(8)))
        k.separator(c, 2)
        self._cfg_toggle(c, "auto_sync_system_theme", L("Match the system", "সিস্টেমের সাথে মিলিয়ে"),
                         L("Graphite in dark mode, Warm Paper in light mode.", "ডার্ক মোডে Graphite, লাইট মোডে Warm Paper।"),
                         after=lambda v: self._sync_system_theme())

        self._heading(body, L("Floating capsule", "ভাসমান ক্যাপসুল"))
        c = k.card(body)
        right = k.row(c, L("Shape", "আকার"), L("Right-click the capsule for its menu.", "ক্যাপসুলে রাইট-ক্লিক করলে মেনু আসবে।"))
        k.segmented(right, [("mini_dot", L("Dot", "ডট")), ("compact", L("Small", "ছোট")), ("normal", L("Medium", "মাঝারি")), ("large", L("Large", "বড়"))],
                    "mini_dot" if self.cfg.get("capsule_mode") == "mini_dot" else self.cfg.get("capsule_size", "normal"),
                    self._set_capsule_shape).pack()
        k.separator(c, 2)
        right = k.row(c, L("Opacity", "স্বচ্ছতা"))
        k.segmented(right, [(0.7, "70%"), (0.85, "85%"), (0.96, "96%"), (1.0, "100%")],
                    min((0.7, 0.85, 0.96, 1.0), key=lambda v: abs(v - float(self.cfg.get("capsule_opacity", 0.96)))),
                    lambda v: (self._set_cfg("capsule_opacity", v), self._apply_capsule_style())).pack()
        k.separator(c, 2)
        self._cfg_toggle(c, "edge_snap", L("Snap to screen edges", "স্ক্রিনের কিনারায় আটকাবে"), "", True)
        k.separator(c, 2)
        self._cfg_toggle(c, "show_live_preview", L("Show words while I speak", "বলার সময় লেখা দেখাবে"), "", True)

        self._heading(body, L("Running and typing", "চালু থাকা ও টাইপিং"))
        c = k.card(body)
        if sys.platform == "win32":
            def startup(v: bool) -> None:
                if set_startup_enabled(v, self.base_dir):
                    self._set_cfg("launch_at_startup", v)
                else:
                    self._show_toast(L("Windows did not allow this change.", "Windows এটা বদলাতে দেয়নি।"), warn=True)
                    self._refresh("settings.general")

            k.toggle(c, L("Start with Windows", "Windows চালু হলে চলবে"), L("Opens quietly in the tray.", "চুপচাপ ট্রে-তে চালু হবে।"),
                     bool(self.cfg["launch_at_startup"]), startup)
            k.separator(c, 2)
        self._cfg_toggle(c, "run_in_background", L("Keep running when I hide the capsule", "ক্যাপসুল লুকালেও চলবে"),
                         L("When off, closing the capsule quits the app.", "বন্ধ থাকলে ক্যাপসুল বন্ধ করলেই অ্যাপ বন্ধ হবে।"), True)
        k.separator(c, 2)
        right = k.row(c, L("How text is typed", "লেখা কীভাবে বসবে"),
                      L("Use direct typing if an app blocks pasting.", "কোনো অ্যাপে পেস্ট কাজ না করলে সরাসরি টাইপ বেছে নিন।"))

        def mode(v: str) -> None:
            self.typer.mode = v
            self._set_cfg("typing_mode", v)

        k.segmented(right, [("clipboard", L("Paste", "পেস্ট")), ("sendinput", L("Direct typing", "সরাসরি টাইপ"))], self.cfg["typing_mode"], mode).pack()
        k.separator(c, 2)
        self._cfg_toggle(c, "auto_space", L("Add a space after each phrase", "প্রতিটা বাক্যের পর স্পেস"), "", True,
                         after=lambda v: setattr(self.typer, "auto_space", v))

    def _page_settings_voice(self, body: Any) -> None:
        k, L = self.kit, self.L
        self._heading(body, L("Shortcuts", "শর্টকাট"))
        c = k.card(body)
        self._hk_buttons = {}
        for i, (field, t, d) in enumerate((
            ("hotkey", L("Start or stop dictation", "কথা শুরু বা শেষ"), L("Click, then press the new keys. Esc cancels.", "ক্লিক করে নতুন কি চাপুন। বাতিল করতে Esc।")),
            ("switch_lang_hotkey", L("Switch language", "ভাষা বদল"), ""),
        )):
            if i:
                k.separator(c, 2)
            b = k.button(k.row(c, t, d), self.cfg[field], lambda f=field: self._begin_hotkey_record(f), min_width=120)
            b.pack()
            self._hk_buttons[field] = b
        if sys.platform == "win32":
            k.separator(c, 2)
            right = k.row(c, L("Shortcut works as", "শর্টকাট কীভাবে কাজ করবে"))
            k.segmented(right, [("toggle", L("Press to start, press to stop", "একবার শুরু, আবার শেষ")), ("push_to_talk", L("Hold to talk", "চেপে ধরে বলা"))],
                        self.cfg["dictation_mode"], lambda v: self._set_cfg("dictation_mode", v)).pack()

        self._heading(body, L("Microphone", "মাইক্রোফোন"))
        c = k.card(body)
        mics = [("default", L("System default", "সিস্টেম ডিফল্ট"))] + [(m, m) for m in self.list_microphones()]
        cur = self.cfg.get("mic_device", "default")
        if cur not in [m[0] for m in mics]:
            mics.append((cur, L(f"{cur} (not connected)", f"{cur} (সংযুক্ত নেই)")))
        k.dropdown(k.row(c, L("Input", "ইনপুট")), mics, cur, lambda v: self._set_cfg("mic_device", v)).pack()
        k.separator(c, 2)
        right = k.row(c, L("Background noise", "আশপাশের শব্দ"), L("Gently lowers fan and AC hum. Quiet speech is kept.", "ফ্যান বা এসির শব্দ কমায়, আস্তে বলা কথা বাদ যায় না।"))
        self._noise_seg = k.segmented(right, [("off", L("Off", "বন্ধ")), ("light", L("Light", "হালকা")), ("balanced", L("Balanced", "মাঝারি"))],
                                      self.cfg.get("noise_filter", "balanced"), lambda v: self._set_cfg("noise_filter", v))
        self._noise_seg.pack()
        k.separator(c, 2)
        right = k.row(c, L("Tune to this room", "ঘরের শব্দ মেপে নিন"), L("Stay quiet for five seconds and it sets itself.", "পাঁচ সেকেন্ড চুপ থাকুন, নিজেই ঠিক করে নেবে।"))
        self._cal_btn = k.button(right, L("Calibrate Mic (5s)", "মেপে নিন (৫ সে.)"), self._calibrate)
        self._cal_btn.pack()
        k.separator(c, 2)
        self._cfg_toggle(c, "audio_clip_warning", L("Warn when I am too loud", "বেশি জোরে হলে জানাবে"), "", True)

        self._heading(body, L("While dictating", "কথা বলার সময়"))
        c = k.card(body)
        right = k.row(c, L("Stop after silence", "চুপ থাকলে থামবে"))
        k.segmented(right, [(0, L("Never", "না")), (2, L("2 s", "২ সে.")), (3, L("3 s", "৩ সে.")), (5, L("5 s", "৫ সে."))],
                    int(self.cfg.get("auto_stop_silence_s", 0)), lambda v: self._set_cfg("auto_stop_silence_s", v)).pack()
        k.separator(c, 2)
        self._cfg_toggle(c, "auto_audio_ducking", L("Lower other sounds", "অন্য শব্দ কমাবে"), L("Turns music and videos down while you speak.", "কথা বলার সময় গান বা ভিডিওর আওয়াজ কমবে।"), True)
        k.separator(c, 2)
        self._cfg_toggle(c, "sound_cue", L("Start and stop sound", "শুরু ও শেষের শব্দ"), "", True)

        self._heading(body, L("Hands-free", "হাত ছাড়া ব্যবহার"))
        c = k.card(body)
        self._cfg_toggle(c, "hands_free_enabled", L("Start when I speak", "কথা বললেই শুরু"),
                         L("The microphone stays on while this is enabled. Typing stops after a short pause.",
                           "এটা চালু থাকলে মাইক্রোফোন সব সময় খোলা থাকে। একটু থামলেই লেখা বসে যায়।"),
                         after=lambda v: self._sync_hands_free())
        k.separator(c, 2)
        self._cfg_toggle(c, "hands_free_wake_word", L("Only after a wake phrase", "নির্দিষ্ট কথা বললে তবেই"),
                         L("Begin with “start typing” or “dictate”.", "“টাইপ করো” বলে শুরু করুন।"),
                         after=lambda v: setattr(self.hands_free, "wake_word_enabled", v))

    def _calibrate(self) -> None:
        L, btn = self.L, self._cal_btn
        if self._recording:
            self._show_toast(L("Stop dictation first.", "আগে কথা রেকর্ড থামান।"), warn=True)
            return
        btn.set_enabled(False)
        btn.set_text(L("Listening… stay quiet", "শুনছি… চুপ থাকুন"))

        def done(msg: str, warn: bool) -> None:
            self._show_toast(msg, warn=warn, duration_ms=4000)
            self._refresh("settings.voice")

        def work() -> None:
            try:
                r = run_live_mic_calibration(duration_s=5.0, device=self.cfg.get("mic_device", "default"))
                self.cfg["hands_free_speech_rms"] = r.recommended_threshold
                self.cfg["noise_filter"] = r.recommended_noise_filter
                self.hands_free.speech_rms_threshold = r.recommended_threshold
                self._save()
                self._post(lambda: done(L("Microphone tuned to this room.", "ঘরের শব্দ অনুযায়ী মাইক ঠিক হয়েছে।"), False))
            except Exception as exc:
                self._post(lambda e=exc: done(L(f"Could not use the microphone: {e}", f"মাইক্রোফোন ব্যবহার করা যায়নি: {e}"), True))

        self._bg(work)

    def _begin_hotkey_record(self, field: str) -> None:
        self._stop_hotkey_record()
        self._recording_hk_field = field
        self.hotkey_listener.update_hotkeys("", "")  # so the current shortcut can be pressed again
        self._hk_buttons[field].set_text(self.L("Press keys…", "কি চাপুন…"))
        self._hk_buttons[field].set_kind("primary")
        self._hk_bind = self.settings_win.bind("<KeyPress>", self._on_hotkey_keypress)
        self.settings_win.focus_force()

    def _stop_hotkey_record(self) -> None:
        field, self._recording_hk_field = self._recording_hk_field, None
        if not field:
            return
        if self._settings_open():
            self.settings_win.unbind("<KeyPress>")
        b = getattr(self, "_hk_buttons", {}).get(field)
        if b is not None and b.winfo_exists():
            b.set_kind("secondary")
            b.set_text(self.cfg[field])
        self.hotkey_listener.update_hotkeys(self.cfg["hotkey"], self.cfg["switch_lang_hotkey"])

    def _on_hotkey_keypress(self, event: Any) -> str:
        field = self._recording_hk_field
        if not field:
            return ""
        if event.keysym == "Escape":
            self._stop_hotkey_record()
            return "break"
        combo = self.format_key_event(event.keysym, event.state)
        if not combo:
            return "break"
        other = "switch_lang_hotkey" if field == "hotkey" else "hotkey"
        if combo == self.cfg[other]:
            self._show_toast(self.L(f"{combo} is already used for the other shortcut.", f"{combo} অন্য শর্টকাটে ব্যবহার হচ্ছে।"), warn=True)
            return "break"
        self._set_cfg(field, combo)
        self._stop_hotkey_record()
        self._redraw_capsule()
        self._show_toast(self.L(f"Shortcut set to {combo}", f"নতুন শর্টকাট: {combo}"))
        return "break"

    def _page_settings_privacy(self, body: Any) -> None:
        k, L = self.kit, self.L
        c = k.card(body)
        self._cfg_toggle(c, "incognito_mode", L("Private mode", "প্রাইভেট মোড"),
                         L("Nothing you dictate is added to history, statistics or templates.", "যা বলবেন তা হিস্ট্রি, হিসাব বা টেমপ্লেটে জমা হবে না।"))
        k.separator(c, 2)
        self._cfg_toggle(c, "local_bridge_enabled", L("Connect the browser extension", "ব্রাউজার এক্সটেনশনের সংযোগ"),
                         L("Only programs on this computer can reach it.", "শুধু এই কম্পিউটারের প্রোগ্রাম এটা ব্যবহার করতে পারে।"), True,
                         after=lambda v: self._sync_bridge())
        k.separator(c, 2)
        self._cfg_toggle(c, "plugins_enabled", L("Load plugins", "প্লাগইন চালু"), L("Runs Python files from the plugins folder. Use only ones you trust.", "plugins ফোল্ডারের Python ফাইল চালায়। বিশ্বস্ত ফাইলই রাখুন।"), True)

        self._heading(body, L("Backup", "ব্যাকআপ"), L("Settings, words, macros and templates in one file. History is not included.", "সেটিংস, শব্দ, ম্যাক্রো আর টেমপ্লেট একটা ফাইলে। হিস্ট্রি এতে থাকে না।"))
        c = k.card(body)
        line = k.frame(c)
        line.pack(fill="x")
        k.button(line, L("Save a backup", "ব্যাকআপ নিন"), self.export_settings_backup, "primary").pack(side="left")
        k.button(line, L("Restore", "ফিরিয়ে আনুন"), self.import_settings_backup).pack(side="left", padx=k.s(8))

        st = self.trainer.get_stats()
        self._heading(body, L("Help improve TinyASR", "TinyASR উন্নত করতে সাহায্য"),
                      L("Optional. Shares spelling corrections only; names, emails and phone numbers are removed first, and you see everything before it is sent.",
                        "ইচ্ছা হলে। শুধু বানানের সংশোধন যায়; নাম, ইমেইল, ফোন নম্বর আগে বাদ দেওয়া হয়, পাঠানোর আগে সব দেখে নিতে পারবেন।"))
        c = k.card(body)
        self._cfg_toggle(c, "community_consent_given", L("I agree to share my corrections", "আমার সংশোধনগুলো শেয়ার করতে রাজি"), "",
                         after=lambda v: btn.set_enabled(v))
        btn = k.button(c, L(f"Review and share ({st['corrections']})", f"দেখে শেয়ার করুন ({st['corrections']})"), self._contribute_to_github)
        btn.pack(anchor="w", pady=(k.s(6), 0))
        btn.set_enabled(bool(self.cfg.get("community_consent_given")))

    def _contribute_to_github(self) -> None:
        try:
            self.trainer.open_github_contribution(consent_given=True, repo=str(self.cfg.get("github_repo", GITHUB_REPO)))
        except Exception as exc:
            self._show_toast(str(exc), warn=True)

    def _page_settings_about(self, body: Any) -> None:
        k, p, L = self.kit, self.palette, self.L
        repo = str(self.cfg.get("github_repo", GITHUB_REPO))
        c = k.card(body, pad=20)
        right = k.frame(c)
        right.pack(side="right", padx=(k.s(16), 0))
        info = self._update_info
        if info is not None and info.update_available and info.download_url and sys.platform == "win32":
            b = k.button(right, L(f"Install v{info.latest_version}", f"v{info.latest_version} ইনস্টল"), self._install_update_now, "primary")
        elif info is not None and info.update_available:
            b = k.button(right, L("Open download page", "ডাউনলোড পেজ খুলুন"), lambda: webbrowser.open(info.release_url), "primary")
        else:
            b = k.button(right, L("Check for updates", "আপডেট আছে কি না দেখুন"), self._check_updates_clicked)
        b.pack()
        b.set_enabled(not self._update_busy)
        k.label(c, f"TinyASR Voice Typer {APP_VERSION}", 13, True).pack(fill="x")
        k.label(c, self._update_status or L("Free, open source and fully offline.", "ফ্রি, ওপেন সোর্স, পুরোপুরি অফলাইন।"),
                10, fg=p["fg_muted"], wrap=True).pack(fill="x", pady=(k.s(3), 0))

        c = k.card(body)
        self._cfg_toggle(c, "auto_check_updates", L("Check for updates at start", "চালু হলে আপডেট দেখবে"), "", True)
        k.separator(c, 2)
        k.button(k.row(c, L("Source code and help", "সোর্স কোড ও সাহায্য")), "GitHub", lambda: webbrowser.open(f"https://github.com/{repo}")).pack()
        k.separator(c, 2)
        k.button(k.row(c, L("Report a problem", "সমস্যা জানান"), L("Copies technical details without any of your text.", "আপনার কোনো লেখা ছাড়া শুধু টেকনিক্যাল তথ্য কপি হবে।")),
                 L("Copy details", "তথ্য কপি"), self.copy_diagnostics).pack()

        self._heading(body, L("Support Free Open-Source Development", "ফ্রি ওপেন-সোর্স কাজে সহায়তা"),
                      L("Entirely optional.", "সম্পূর্ণ আপনার ইচ্ছা।"))
        c = k.card(body)
        line = k.frame(c)
        line.pack(fill="x")
        url = str(self.cfg.get("donate_patreon_url", "")).strip()
        sol = str(self.cfg.get("donate_solana_usdt_usdc", "")).strip()
        if url:
            k.button(line, L("Support on Patreon", "Patreon-এ সহায়তা"), lambda: webbrowser.open(url), "primary").pack(side="left", padx=(0, k.s(8)))
        if sol:
            k.button(line, L("Copy USDT / USDC address", "USDT / USDC ঠিকানা কপি"),
                     lambda: (self.typer.copy_only(sol), self._show_toast(L("Address copied. Solana network only.", "ঠিকানা কপি হয়েছে। শুধু Solana নেটওয়ার্ক।")))).pack(side="left")
            k.label(c, L(f"Solana network only:  {sol}", f"শুধু Solana নেটওয়ার্ক:  {sol}"), 9, fg=p["fg_muted"], wrap=True).pack(fill="x", pady=(k.s(10), 0))

    # ── Settings actions ────────────────────────────────────────────────────

    def _set_ui_lang(self, code: str) -> None:
        self._set_cfg("ui_language", code)
        self._redraw_capsule()
        self.root.after_idle(self._render_settings_window)

    def _set_theme(self, theme: str) -> None:
        self.cfg["theme"] = theme
        self.cfg["auto_sync_system_theme"] = False  # a hand-picked theme wins over the system
        self._save()
        self._apply_theme_colors()
        self._redraw_capsule()
        self.root.after_idle(self._render_settings_window)

    def _sync_system_theme(self) -> None:
        from theme_sync import resolve_synced_theme

        if not self.cfg.get("auto_sync_system_theme"):
            return
        want = resolve_synced_theme(self.cfg["theme"], True)
        if want != self.cfg["theme"]:
            self.cfg["theme"] = want
            self._save()
            self._apply_theme_colors()
            self._redraw_capsule()
            self.root.after_idle(self._render_settings_window)

    def _set_capsule_shape(self, v: str) -> None:
        self.cfg["capsule_mode"] = "mini_dot" if v == "mini_dot" else "pill"
        if v != "mini_dot":
            self.cfg["capsule_size"] = v
        self._save()
        self._apply_capsule_style()

    def _check_updates_clicked(self) -> None:
        self._update_busy = True
        self._update_status = self.L("Checking…", "দেখা হচ্ছে…")
        self._refresh("settings.about")
        self._bg(lambda: self._check_updates_bg(False))

    def _check_updates_bg(self, silent: bool = False) -> None:
        L = self.L
        try:
            info = check_for_updates(repo=str(self.cfg.get("github_repo", GITHUB_REPO)), current_version=APP_VERSION)
            self._update_info = info
            if info.update_available:
                self._update_status = L(f"Version {info.latest_version} is available.", f"ভার্সন {info.latest_version} এসেছে।")
                if silent:
                    self._ui_queue.put(("toast", L(f"TinyASR {info.latest_version} is available. Open Settings to update.",
                                                  f"TinyASR {info.latest_version} এসেছে। সেটিংস থেকে আপডেট করুন।"), False))
            elif not silent:
                self._update_status = L("You have the latest version.", "আপনার কাছে সর্বশেষ ভার্সনই আছে।")
        except Exception as exc:
            if not silent:
                self._update_status = (
                    L("GitHub is busy right now. Try again in an hour.", "GitHub এখন ব্যস্ত। এক ঘণ্টা পর আবার দেখুন।")
                    if getattr(exc, "code", 0) in (403, 429) else
                    L("Could not reach GitHub. Check your internet and try again.", "GitHub-এ পৌঁছানো যায়নি। ইন্টারনেট দেখে আবার চেষ্টা করুন।"))
        self._update_busy = False
        self._post(lambda: self._refresh("settings.about", "home"))

    def _install_update_now(self) -> None:
        info = self._update_info
        if not info or not info.download_url or self._update_busy:
            return
        self._update_busy = True
        self._update_status = self.L("Downloading the update…", "আপডেট ডাউনলোড হচ্ছে…")
        self._refresh("settings.about")

        def work() -> None:
            try:
                staged = download_and_stage_update(info.download_url)
                if apply_windows_update_and_restart(staged, self.base_dir):
                    self._post(self.quit_app)
                    return
                self._update_status = self.L(f"Downloaded to {staged}", f"ডাউনলোড হয়েছে: {staged}")
            except Exception as exc:
                self._update_status = self.L(f"Update failed: {exc}", f"আপডেট হয়নি: {exc}")
            self._update_busy = False
            self._post(lambda: self._refresh("settings.about"))

        self._bg(work)

    def export_settings_backup(self) -> Optional[Path]:
        out = self._ask_save(".tinyasr-backup", "tinyasr.tinyasr-backup")
        if not out:
            return None
        create_backup(self.runtime_paths.config_path, self.runtime_paths.user_data_dir, out)
        self._show_toast(self.L(f"Backup saved as {out.name}", f"ব্যাকআপ সেভ হয়েছে: {out.name}"))
        return out

    def import_settings_backup(self) -> None:
        from tkinter import filedialog

        fp = filedialog.askopenfilename(parent=self.settings_win, title=self.L("Choose a backup", "ব্যাকআপ বাছাই করুন"),
                                        filetypes=[("TinyASR", "*.tinyasr-backup"), ("*", "*.*")])
        if not fp:
            return
        try:
            restore_backup(Path(fp), self.runtime_paths.config_path, self.runtime_paths.user_data_dir)
        except Exception as exc:
            self._show_toast(self.L(f"This backup could not be read: {exc}", f"ব্যাকআপটা পড়া যায়নি: {exc}"), warn=True, duration_ms=4500)
            return
        self._reload_everything()
        self._render_settings_window()
        self._show_toast(self.L("Backup restored.", "ব্যাকআপ ফিরিয়ে আনা হয়েছে।"))

    def copy_diagnostics(self) -> str:
        report = build_diagnostics_report(self.models_dir, self.cfg, self._recent_errors)
        self.typer.copy_only(report)
        self._show_toast(self.L("Details copied.", "তথ্য কপি হয়েছে।"))
        return report

    # ── Quick tour ──────────────────────────────────────────────────────────

    def open_quick_tour(self) -> None:
        old = getattr(self, "_tour_win", None)
        if old is not None and old.winfo_exists():
            old.lift()
            return
        k, p, L = self._make_kit(), self.palette, self.L
        steps = get_tour_steps(self.cfg.get("ui_language", "en"))
        win = self._tour_win = self.tk.Toplevel(self.root)
        win.withdraw()
        win.title(L("Quick tour", "কুইক ট্যুর"))
        win.configure(bg=p["win_bg"])
        win.resizable(False, False)
        W, H = k.s(540), k.s(390)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"{W}x{H}+{(sw - W) // 2}+{(sh - H) // 2 - 20}")
        idx = [0]
        foot = self.tk.Frame(win, bg=p["win_bg"])
        foot.pack(side="bottom", fill="x", padx=k.s(26), pady=k.s(20))
        main = self.tk.Frame(win, bg=p["win_bg"])
        main.pack(fill="both", expand=True, padx=k.s(26), pady=(k.s(22), 0))

        def finish() -> None:
            self._set_cfg("tour_completed", True)
            win.destroy()

        def move(d: int) -> None:
            if idx[0] + d >= len(steps):
                finish()
                return
            idx[0] = max(0, idx[0] + d)
            render()

        nxt = k.button(foot, L("Next", "পরেরটা"), lambda: move(1), "primary", min_width=84)
        nxt.pack(side="right")
        back = k.button(foot, L("Back", "আগেরটা"), lambda: move(-1))
        back.pack(side="right", padx=k.s(8))
        k.button(foot, L("Skip", "বাদ দিন"), finish, "ghost").pack(side="left")

        def render() -> None:
            for ch in main.winfo_children():
                ch.destroy()
            st = steps[idx[0]]
            k.label(main, L(f"Step {idx[0] + 1} of {len(steps)}", f"ধাপ {idx[0] + 1} / {len(steps)}"), 9, fg=p["fg_muted"]).pack(fill="x")
            k.label(main, st["title"], 14, True, wrap=True).pack(fill="x", pady=(k.s(4), k.s(8)))
            k.label(main, st["body"], 10, fg=p["fg_muted"], wrap=True).pack(fill="x", pady=(0, k.s(14)))
            c = k.card(main)
            for h in st["highlights"]:
                line = k.frame(c)
                line.pack(fill="x", pady=k.s(3))
                k.label(line, "•", 10, fg=p["fg_subtle"]).pack(side="left", anchor="n", padx=(0, k.s(8)))
                k.label(line, h, 10, wrap=True).pack(side="left", fill="x", expand=True)
            back.set_enabled(idx[0] > 0)
            nxt.set_text(L("Done", "শেষ") if idx[0] == len(steps) - 1 else L("Next", "পরেরটা"))

        win.protocol("WM_DELETE_WINDOW", finish)
        win.bind("<Escape>", lambda e: finish())
        render()
        win.deiconify()
        self._apply_win11_titlebar(win)
        win.lift()
        nxt.focus_set()
