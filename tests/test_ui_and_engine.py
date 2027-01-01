"""Regression tests for dictation, file transcription, shortcuts and the Settings window."""

from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as app_mod
import asr_engine as ae
import audio_dropzone as dz
import settings_ui
import ui_kit


def _word(text, start=0.0, end=0.5, join=False):
    return types.SimpleNamespace(text=text, start=start, end=end, join=join)


def _fake_tinyasr(monkeypatch, pushes):
    """Stand-in with the same event shapes as tinyasr 0.3: words, no `.text`."""
    class Partial:
        def __init__(self, open_, tail):
            self.open, self.tail = open_, tail

    class Commit:
        def __init__(self, words):
            self.words = words

    class Stream:
        def push(self, pcm):
            pushes.append(len(pcm))
            return (Partial((_word("Hello"),), (_word("wor"),)),)

        def finish(self):
            return (Commit((_word("Hello"), _word("world"), _word(".", join=True))),)

        def close(self):
            pass

    model = types.SimpleNamespace(stream=lambda language=None: Stream())
    monkeypatch.setitem(sys.modules, "tinyasr", types.SimpleNamespace(Partial=Partial, Commit=Commit))
    monkeypatch.setattr(ae, "has_native_tinyasr_pkg", lambda: True)
    monkeypatch.setattr(ae, "get_native_model", lambda code, models_dir: model)


def _run_session(chunks):
    partials, commits, errors = [], [], []
    s = ae.TinyASRStreamSession("en", Path("."), on_partial=partials.append, on_commit=commits.append, on_error=errors.append)
    s._audio_queue.maxsize = 0
    s.start()
    for c in chunks:
        s.push_pcm16(c)
    s.stop(flush=True)
    for _ in range(300):
        if s._native_stream is None:
            break
        time.sleep(0.01)
    return partials, commits, errors


def test_native_events_become_text(monkeypatch):
    """The engine sends words, not a text field; reading `.text` typed nothing at all."""
    _fake_tinyasr(monkeypatch, [])
    partials, commits, errors = _run_session([b"\0" * 3200])
    assert partials == ["Hello wor"]
    assert commits == ["Hello world."]
    assert not errors


def test_long_dictation_rolls_over_before_engine_limit(monkeypatch):
    _fake_tinyasr(monkeypatch, [])
    monkeypatch.setattr(ae, "NATIVE_STREAM_MAX_BYTES", 6400)
    _, commits, _ = _run_session([b"\0" * 3200] * 5)
    assert commits == ["Hello world."] * 3


def test_stop_marker_survives_a_full_queue():
    s = ae.TinyASRStreamSession("en", Path("."))
    s._running = True
    while not s._audio_queue.full():
        s._audio_queue.put_nowait(b"x")
    s.stop(flush=True)
    items = []
    while not s._audio_queue.empty():
        items.append(s._audio_queue.get_nowait())
    assert items[-1] is None


def test_file_transcription_and_timed_subtitles(monkeypatch, tmp_path):
    import wave

    wav = tmp_path / "note.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * 3)
    words = (_word("Good", 0.5, 0.8), _word("morning", 0.8, 1.2), _word(".", 1.2, 1.3, True), _word("Hello", 2.4, 2.8))
    model = types.SimpleNamespace(transcribe=lambda p, language=None: types.SimpleNamespace(text="Good morning. Hello", words=words))
    monkeypatch.setattr(dz, "has_native_tinyasr_pkg", lambda: True)
    monkeypatch.setattr(dz, "get_native_model", lambda code, d: model)
    res = dz.transcribe_audio_file(wav, tmp_path, language="en")
    assert res.final_text.startswith("Good morning.")
    srt = res.export_subtitles(tmp_path / "o.srt").read_text(encoding="utf-8")
    assert "00:00:00,500 --> 00:00:01,300\nGood morning." in srt
    assert "00:00:02,400" in srt


def test_numlock_is_not_recorded_as_alt(monkeypatch):
    monkeypatch.setattr(app_mod, "IS_WINDOWS", True)
    assert app_mod.format_tk_key_event("k", 0x0004 | 0x0008) == "Ctrl+K"
    assert app_mod.format_tk_key_event("v", 0x20000 | 0x0008) == "Alt+V"


def test_x11_shortcuts_register_and_rebind(monkeypatch):
    made = []

    class Hot:
        def __init__(self, mapping):
            self.mapping, self.stopped = mapping, False
            made.append(self)

        def start(self):
            pass

        def stop(self):
            self.stopped = True

    kb = types.SimpleNamespace(GlobalHotKeys=Hot)
    monkeypatch.setitem(sys.modules, "pynput", types.SimpleNamespace(keyboard=kb))
    monkeypatch.setitem(sys.modules, "pynput.keyboard", kb)
    monkeypatch.setattr(app_mod, "IS_WINDOWS", False)
    hits = []
    lis = app_mod.Win32HotkeyListener("Alt+V", "Alt+L", lambda vk: hits.append("d"), lambda: hits.append("s"))
    lis.start()
    made[0].mapping["<alt>+v"]()
    made[0].mapping["<alt>+l"]()
    assert hits == ["d", "s"]
    lis.update_hotkeys("Ctrl+Shift+Space", "Alt+L")
    assert made[0].stopped and "<ctrl>+<shift>+<space>" in made[1].mapping


@pytest.mark.parametrize("name", list(app_mod.THEMES))
def test_theme_text_is_readable(name):
    t = app_mod.THEMES[name]
    for bg in ("win_bg", "card_bg", "sidebar_bg", "pill_bot"):
        assert ui_kit.contrast(t["fg"], t[bg]) >= 7
        assert ui_kit.contrast(t["fg_muted"], t[bg]) >= 4.5, bg
    assert ui_kit.contrast(t["accent_fg"], t["accent"]) >= 4.5
    assert ui_kit.contrast(t["accent"], t["card_bg"]) >= 1.8  # a switched-on control stands out


def test_manifest_hashes_are_well_formed():
    import re

    scoop = json.loads((ROOT / "bucket" / "tinyasr-voice-typer.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{64}", scoop["architecture"]["64bit"]["hash"])
    assert f"/v{scoop['version']}/" in scoop["architecture"]["64bit"]["url"]
    assert scoop["extract_dir"] == "TinyASR_Voice_Typer" and scoop["persist"] == "PortableData"


def test_update_manifests_script(tmp_path):
    import shutil
    import subprocess

    for d in ("bucket", "packaging/winget"):
        shutil.copytree(ROOT / d, tmp_path / d)
    rel = tmp_path / "rel"
    rel.mkdir()
    (rel / "TinyASR_Voice_Typer_Windows_Portable.zip").write_bytes(b"zip")
    (rel / "TinyASR_Voice_Typer_Setup.exe").write_bytes(b"exe")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "update_manifests.py"), "9.8.7", str(rel), str(tmp_path)], check=True)
    import hashlib

    scoop = json.loads((tmp_path / "bucket" / "tinyasr-voice-typer.json").read_text(encoding="utf-8"))
    assert scoop["version"] == "9.8.7" and scoop["architecture"]["64bit"]["hash"] == hashlib.sha256(b"zip").hexdigest()
    inst = (tmp_path / "packaging" / "winget" / "AhmadSZayan.TinyASRVoiceTyper.installer.yaml").read_text(encoding="utf-8")
    assert "PackageVersion: 9.8.7" in inst and hashlib.sha256(b"exe").hexdigest().upper() in inst


@pytest.fixture()
def running_app(monkeypatch, tmp_path):
    tk = pytest.importorskip("tkinter")
    try:
        probe = tk.Tk()
        probe.destroy()
    except tk.TclError:
        pytest.skip("no display")
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    cfg.update(tour_completed=True, auto_check_updates=False, local_bridge_enabled=False)
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(app_mod, "BASE_DIR", tmp_path)
    monkeypatch.setattr(app_mod.TinyASRCapsuleApp, "_start_tray", lambda self: None)
    monkeypatch.setattr(app_mod.Win32HotkeyListener, "start", lambda self: None)
    monkeypatch.setattr(app_mod.Win32HotkeyListener, "update_hotkeys", lambda self, a, b: None)
    monkeypatch.setattr(app_mod, "list_input_microphones", lambda: [])
    monkeypatch.setattr(app_mod.AppLauncher, "load_in_background", lambda self: None)
    a = app_mod.TinyASRCapsuleApp()
    errors = []
    a.root.report_callback_exception = lambda *e: errors.append(e)
    yield a
    a.quit_app()
    assert not errors


def _walk(w):
    for c in w.winfo_children():
        yield c
        yield from _walk(c)


@pytest.mark.parametrize("lang", ["en", "bn"])
def test_every_page_opens_and_nothing_is_cut_off(running_app, lang):
    a = running_app
    a.cfg["ui_language"] = lang
    a.open_settings()
    a.settings_win.geometry(f"{a.kit.s(860)}x{a.kit.s(540)}")
    for sec in settings_ui.SECTIONS:
        for sub in sec[3] or ((None, "", ""),):
            a._go(sec[0], sub[0])
            for _ in range(6):
                a.root.update()
                time.sleep(0.02)
            right = a._page.winfo_rootx() + a._page.winfo_width()
            for w in _walk(a._page):
                if w.winfo_ismapped() and (hasattr(w, "button") or hasattr(w, "flip") or hasattr(w, "choose")):
                    assert w.winfo_width() >= w.winfo_reqwidth() - 1, (sec[0], sub[0])
                    assert w.winfo_rootx() + w.winfo_width() <= right, (sec[0], sub[0])


def test_switch_saves_without_redrawing_the_page(running_app, tmp_path):
    a = running_app
    a.open_settings("voice")
    a.root.update()
    page = a._page
    sw = [w for w in _walk(page) if hasattr(w, "flip")]
    before = dict(a.cfg)
    sw[0].flip()
    a.root.update()
    assert a._page is page
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert sum(saved[k] != before[k] for k in before) == 1


def test_capsule_shapes_resize_the_window(running_app):
    a = running_app
    sizes = {}
    for shape in ("mini_dot", "compact", "normal", "large"):
        a._set_capsule_shape(shape)
        a.root.update()
        sizes[shape] = a.CAPSULE_W
        assert "mic" in a._hitboxes
    a._set_capsule_shape("normal")
    assert a.CAPSULE_W <= 180 * a.ui_scale and "menu" in a._hitboxes
    assert sizes["mini_dot"] < sizes["compact"] < sizes["normal"] < sizes["large"]


def test_spreadsheet_and_terminal_commands_are_connected(running_app, monkeypatch):
    a = running_app
    typed, keys = [], []
    monkeypatch.setattr(a.typer, "type_text", lambda t, auto_space=None: typed.append(t))
    real = app_mod.execute_spreadsheet_actions
    monkeypatch.setattr(app_mod, "execute_spreadsheet_actions", lambda acts, type_fn: real(acts, type_fn, keys.append))
    a.cfg.update(spreadsheet_entry_mode=True, cli_voice_commands=True)
    a._handle_committed_text("apples next cell twelve next row", "en")
    a._handle_committed_text("git status", "en")
    assert keys == ["tab", "enter"] and typed[0] == "apples" and typed[-1] == "git status"


def test_macos_build_cannot_block_windows_and_linux_release():
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    publish = text.split("  publish-release:")[1].split("  publish-macos:")[0]
    assert "needs: [build-windows, build-linux]" in publish and "macos-bundle" not in publish
    assert "needs: [build-macos, publish-release]" in text.split("  publish-macos:")[1]


@pytest.mark.parametrize("raw", ["আমি ভালো আছি।.", "আমি ভালো আছি। .", "আমি ভালো আছি। ।", "আমি ভালো আছি।।", "আমি ভালো আছি."])
def test_bangla_sentence_ends_with_one_dari(raw):
    from text_pipeline import process_dictated_text

    assert process_dictated_text(raw, lang_code="bn").text == "আমি ভালো আছি।"


def test_sentences_are_typed_in_the_order_they_were_spoken(running_app, monkeypatch):
    a, done = running_app, []

    def handle(text, lang):
        time.sleep(0.2 if text == "first" else 0)
        done.append(text)

    monkeypatch.setattr(a, "_handle_committed_text", handle)
    for text in ("first", "second", "third"):
        a._ui_queue.put(("commit", text, "bn"))
    end = time.monotonic() + 3
    while len(done) < 3 and time.monotonic() < end:
        a.root.update()
        time.sleep(0.01)
    assert done == ["first", "second", "third"]


def test_english_words_do_not_switch_bangla_dictation_to_the_english_pack(running_app, monkeypatch):
    a, started = running_app, []
    monkeypatch.setattr(app_mod, "is_pack_installed", lambda code, d: True)
    monkeypatch.setattr(a, "_start_engine", started.append)
    monkeypatch.setattr(a, "_stop_engine", lambda flush=True: None)
    monkeypatch.setattr(a, "_push_audio", lambda pcm: None)
    a._recording = True
    try:
        for current, heard, expected in (("bn", "en", "bn"), ("en", "bn", "bn"), ("bn", "ar", "ar")):
            a.cfg["language"], a._lid_state = current, "running"
            a._language_detected(a._session_id, heard)
            assert a.cfg["language"] == expected and a._lid_state == "done"
    finally:
        a._recording = False
    assert started == ["bn", "ar"]


def test_commands_survive_small_recognition_mistakes(tmp_path):
    from voice_accessibility import match_cursor_edit_command
    from voice_macros import VoiceMacroEngine

    m = VoiceMacroEngine(tmp_path)
    for said, target in {
        "Open calculators.": "open_calculator", "Please open the calculator.": "open_calculator", "open note pad": "open_notepad",
        "ক্যালকুলেটার খোলো।": "open_calculator", "Volume up!": "volume_up", "Volume down.": "volume_down", "ভলিউম কমাও।": "volume_down",
    }.items():
        assert m.match(said) is not None and m.match(said).target == target, said
    for said in ("I need to open calculator later", "Don't open calculator", "close browser", "open calendar", "volume app",
                 "The volume went down", "lock the door"):
        assert m.match(said) is None, said
    assert match_cursor_edit_command("Delete last words.").action == "delete_last_word"
    assert match_cursor_edit_command("delete the last world war chapter") is None


def test_open_any_installed_app_by_name():
    from voice_match import AppLauncher

    a = AppLauncher({"Google Chrome": "chrome-id", "Word": "word-id", "Blender 5.3": "blender-id", "Uninstall Blender": "bad",
                     "Cheat Engine": "ce", "Cheat Engine (64-bit)": "ce64", "Visual Studio Code": "code-id"})
    for said, target in {"Open Chrome.": "chrome-id", "ক্রোম খুলে দাও।": "chrome-id", "ওয়ার্ড খোলো": "word-id", "open blender": "blender-id",
                         "launch VS Code please": "code-id", "open cheat engine": "ce", "ওপেন করো ইউটিউব": "https://www.youtube.com"}.items():
        assert a.find(said) is not None and a.find(said)[1] == target, said
    for said in ("open the door", "Open Chrome and search for shoes today", "chrome is open", "start", "দরজা খোলো", "uninstall blender"):
        assert a.find(said) is None, said


@pytest.mark.parametrize("rate", [16000, 44100, 48000])
def test_microphone_audio_is_resampled_cleanly(rate):
    from audio_dsp import StreamResampler

    def run(freq):
        x = 0.5 * np.sin(2 * np.pi * freq * np.arange(rate) / rate)
        r, step = StreamResampler(rate), int(rate * 0.16)
        return np.frombuffer(b"".join(r.process(x[i:i + step]) for i in range(0, rate, step)), "<i2")[800:-800] / 32767.0

    tone = run(1000)
    assert abs(len(tone) + 1600 - 16000) <= 2
    spectrum = np.abs(np.fft.rfft(tone * np.hanning(len(tone))))
    peak = int(spectrum.argmax())
    assert abs(peak * 16000 / len(tone) - 1000) < 3
    spectrum[peak - 4:peak + 5] = 0
    assert spectrum.max() < 0.01 * len(tone) * 0.25
    if rate > 20000:
        assert np.abs(run(10000)).max() < 0.005


def test_command_prompt_runs_without_a_macro():
    from voice_match import AppLauncher

    a = AppLauncher({"Command Prompt": "cmd-id", "Node.js command prompt": "node-id", "Task Manager": "task-id"})
    for said in ("Run command prompt.", "কমান্ড প্রম্পট রান করো।", "আমার পিসিতে কমান্ড প্রম্পট রান করো", "Command Prompt চালাও", "open cmd"):
        assert a.find(said) is not None and a.find(said)[1] == "cmd-id", said
    assert a.choices("comm")[0] == ("Command Prompt", "installed_app", "cmd-id")
    assert a.choices("টাস্ক ম্যানেজার")[0][2] == "task-id"


def test_macro_is_added_by_picking_a_name(running_app, monkeypatch):
    a = running_app
    a.app_launcher._set({"Command Prompt": "cmd-id", "Google Chrome": "chrome-id"})
    a.open_settings()
    a._go("rules", "commands")
    a.root.update()
    do = [w for w in _walk(a._page) if hasattr(w, "entry")][1]
    do.entry.focus_force()
    a.root.update()
    do.entry.insert(0, "comm")
    do.entry.event_generate("<KeyRelease>", keysym="m")
    a.root.update()
    shown = [w.button.text for w in _walk(a._page) if hasattr(w, "button")]
    assert "Command Prompt" in shown and "Google Chrome" not in shown
    button = next(w for w in _walk(a._page) if getattr(getattr(w, "button", None), "text", "") == "Command Prompt")
    button.button.invoke()
    add = next(w for w in _walk(a._page) if getattr(getattr(w, "button", None), "text", "") == "+ Add Macro")
    add.button.invoke()
    a.root.update()
    m = a.macros.match("open command prompt")
    assert (m.action_type, m.target, m.label) == ("installed_app", "cmd-id", "Command Prompt")
    opened = []
    monkeypatch.setattr("voice_macros.open_installed_app", opened.append)
    assert a.macros.try_execute("Open command prompts.").executed and opened == ["cmd-id"]
    assert a._macro_target("prothomalo.com", []) == ("prothomalo.com", "open_url", "https://prothomalo.com")
    assert a._macro_target("chrome", [])[2] == "chrome-id" and a._macro_target("zzzz", []) is None


def test_extension_can_start_dictation_and_switch_language(running_app, monkeypatch):
    a = running_app[0] if isinstance(running_app, tuple) else running_app
    hits = []
    monkeypatch.setattr(a, "toggle_recording", lambda: hits.append("toggle"))
    monkeypatch.setattr(a, "_post", lambda fn: fn())
    assert a._bridge_control("start", "") and hits == ["toggle"]
    assert a._bridge_control("stop", "") and hits == ["toggle"]  # already stopped
    assert not a._bridge_control("language", "zz")
