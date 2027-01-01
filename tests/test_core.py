"""Automated unit tests for TinyASR Voice Typer core modules."""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as app_mod
import asr_engine as ae
import models_catalog as mc
import startup_win as sw
import text_pipeline as tp
import typer_win as tw


def test_catalog_has_70_plus_verified_languages(tmp_path: Path) -> None:
    assert len(mc.LANGUAGE_CATALOG) >= 70
    assert mc.get_pack("en").tzf_name == "en-ru-uk.tzf"
    assert mc.get_pack("bn").tzf_name == "bn.tzf"
    assert mc.get_pack("fr").tzf_name == "fr-de.tzf"
    assert mc.get_pack("es").tzf_name == "en-es-it-pt.tzf"

    assert any(p.code == "bn" for p in mc.search_packs("বাংলা"))
    assert any(p.code == "ja" for p in mc.search_packs("japanese"))

    (tmp_path / "silero_vad.onnx").write_bytes(b"v" * 200_000)
    (tmp_path / "en-ru-uk.tzf").write_bytes(b"e" * 200_000)
    (tmp_path / "bn.tzf").write_bytes(b"b" * 200_000)
    assert mc.is_pack_installed("en", tmp_path)
    assert mc.is_pack_installed("bn", tmp_path)
    # Deleting ru while en is protected must keep en-ru-uk.tzf
    assert not mc.delete_pack_files("ru", tmp_path, protected_codes={"en"})
    assert (tmp_path / "en-ru-uk.tzf").exists()
    # Deleting en when unprotected succeeds (user can remove English)
    assert mc.delete_pack_files("en", tmp_path, protected_codes={"bn"})
    assert not (tmp_path / "en-ru-uk.tzf").exists()


def test_text_pipeline_commands_snippets_and_formatting() -> None:
    # Undo voice commands (EN & BN)
    assert tp.process_dictated_text("undo last").action == "undo"
    assert tp.process_dictated_text("মুছে ফেলো").action == "undo"

    # Inline newline + custom snippets + smart capitalization
    res = tp.process_dictated_text(
        "hello next js new line my email",
        lang_code="en",
        voice_commands=True,
        snippets={"next js": "Next.js", "my email": "dev@example.com"},
        smart_format=True,
    )
    assert res.action == "type"
    assert res.text == "Hello Next.js\nDev@example.com" or "Next.js\n" in res.text
    assert "Next.js" in res.text and "\n" in res.text and "example.com" in res.text


def test_edge_snap_and_hotkeys() -> None:
    # Snap near left & top edge
    x, y = app_mod.snap_to_edges(20, 18, 296, 48, (0, 0, 1920, 1080), margin=12, threshold=18, enabled=True)
    assert (x, y) == (12, 12)
    # Clamp off-screen coordinates on multi-monitor disconnect
    x2, y2 = app_mod.snap_to_edges(4000, 2000, 296, 48, (0, 0, 1920, 1080), margin=12, threshold=18, enabled=True)
    assert x2 == 1920 - 296 - 12 and y2 == 1080 - 48 - 12

    mods, vk = app_mod.parse_hotkey("Ctrl+Shift+Space")
    assert (mods & app_mod.MOD_CONTROL) and (mods & app_mod.MOD_SHIFT) and vk == 0x20
    assert app_mod.format_tk_key_event("v", 0x20000) == "Alt+V"
    assert app_mod.format_tk_key_event("F9", 0) == "F9"
    assert app_mod.format_tk_key_event("a", 0) is None


def test_resampler_capsule_and_typer() -> None:
    pcm = app_mod.resample_linear_int16(np.zeros(480, dtype=np.float32), 48000, 16000)
    assert len(pcm) == 320
    pill = app_mod.render_capsule_pil(296, 48, "#23252A", "#14161A", "#343840", "#3B3F48")
    assert pill.size == (296, 48)
    assert tw.encode_utf16_units("বাংলা") == [0x09AC, 0x09BE, 0x0982, 0x09B2, 0x09BE]
    assert "--minimized" in sw.build_startup_command(ROOT)


def test_warm_daemon_roundtrip(tmp_path: Path) -> None:
    (tmp_path / "silero_vad.onnx").write_bytes(b"v" * 200_000)
    (tmp_path / "en-ru-uk.tzf").write_bytes(b"e" * 200_000)
    mock = tmp_path / "mock_daemon.py"
    mock.write_text(
        """
import base64, json, sys
for line in sys.stdin:
    if not line.strip(): continue
    m = json.loads(line)
    c = m.get("cmd")
    if c == "load": print(json.dumps({"type": "loaded"}), flush=True)
    elif c == "start": print(json.dumps({"type": "ready"}), flush=True)
    elif c == "audio":
        if len(base64.b64decode(m["pcm_b64"])) >= 4:
            print(json.dumps({"type": "partial", "open": [{"text": "hello", "join": False}], "tail": []}), flush=True)
    elif c == "finish":
        print(json.dumps({"type": "commit", "words": [{"text": "hello", "join": False}, {"text": "world", "join": False}]}), flush=True)
        print(json.dumps({"type": "done"}), flush=True)
    elif c == "quit": break
""".strip(),
        encoding="utf-8",
    )
    daemon = ae.WarmTinyASRDaemon(tmp_path, cmd_override=[sys.executable, str(mock)])
    daemon.preload("en")
    commits: list[str] = []
    ready = threading.Event()
    daemon.start_session("en", on_ready=ready.set, on_commit=commits.append)
    assert ready.wait(timeout=3.0)
    daemon.push_pcm16(b"\x01\x02\x03\x04" * 8)
    time.sleep(0.05)
    daemon.stop_session(flush=True)
    assert commits == ["hello world"]
    daemon.shutdown()


def test_memory_store_lexicon_fuzzy_and_pii_stripping(tmp_path: Path) -> None:
    import memory_store as ms

    mem = ms.MemoryStore(tmp_path / "memory.json")
    # Teach personal terms (name & email) — works in ANY language
    mem.teach_personal_term("my email", "rafin@example.com")
    mem.teach_personal_term("রাফিন", "Rafin")
    # Teach general spelling correction
    mem.teach_correction("microsft", "Microsoft", lang="any")

    out_en = mem.apply("Send my email to microsft please", lang_code="en")
    assert "rafin@example.com" in out_en and "Microsoft" in out_en

    out_bn = mem.apply("আমার নাম রাফিন এবং microsfot ব্যবহার করি", lang_code="bn")
    assert "Rafin" in out_bn and "Microsoft" in out_bn

    # Community export MUST strip personal lexicon & email PII
    mem.teach_correction("contact", "secret@private.org", lang="en")
    exported = mem.export_anonymized_community_payload()
    assert any(x["right"] == "Microsoft" for x in exported)
    assert not any("example.com" in x["right"] or "private.org" in x["right"] for x in exported)


def test_local_trainer_consent_and_wav_manifest(tmp_path: Path) -> None:
    import local_trainer as lt
    import memory_store as ms

    mem = ms.MemoryStore(tmp_path / "user_data" / "memory.json")
    trainer = lt.LocalTrainer(tmp_path, mem)
    entry = trainer.record_training_sample(
        raw_asr="hello microsft",
        corrected_text="hello Microsoft",
        primary_lang="en",
        secondary_lang="bn",
        pcm16_bytes=b"\x00\x01" * 160,
        save_audio=True,
    )
    assert entry["bilingual"] is True
    assert (tmp_path / "user_data" / "training" / entry["audio"]).exists()
    assert trainer.get_stats()["samples"] == 1
    assert mem.apply("microsft", "en") == "Microsoft"

    # Without consent -> MUST raise PermissionError
    try:
        trainer.build_github_contribution_url(consent_given=False)
        assert False, "Expected PermissionError without consent"
    except PermissionError:
        pass

    url = trainer.build_github_contribution_url(consent_given=True, repo="demo/repo")
    assert url.startswith("https://github.com/demo/repo/issues/new?")


def test_updater_semver() -> None:
    import updater as up

    assert up.is_newer_version("v1.1.0", "1.0.0")
    assert up.is_newer_version("2.0.0", "1.9.9")
    assert not up.is_newer_version("v1.0.0", "1.0.0")
    assert not up.is_newer_version("0.9.5", "1.0.0")


def test_single_instance_and_monitor_unplug_recovery():
    from system_integration import SingleInstanceGuard, clamp_window_to_monitors

    guard1 = SingleInstanceGuard(app_id="TinyASR_UnitTest_Lock_v1")
    guard2 = SingleInstanceGuard(app_id="TinyASR_UnitTest_Lock_v1")
    assert guard1.acquire() is True
    assert guard2.acquire() is False
    guard1.release()
    assert guard2.acquire() is True
    guard2.release()

    # Capsule was on unplugged secondary monitor at x=2400 -> must recover to primary (0..1920)
    primary = (0, 0, 1920, 1080)
    nx, ny, recovered = clamp_window_to_monitors(2400, 500, 292, 46, [primary], primary)
    assert recovered is True
    assert 0 <= nx <= 1920 - 292
    assert 0 <= ny <= 1080 - 46


def test_download_resume_and_sha256_verification(tmp_path):
    import hashlib
    import http.server
    import threading
    from download_models import compute_sha256, download_with_resume_and_verify

    payload = b"TinyASR-resumable-verified-payload-" * 500
    expected_sha = hashlib.sha256(payload).hexdigest()

    class RangeHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                start = int(rng.split("=")[1].split("-")[0])
                chunk = payload[start:]
                self.send_response(206)
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), RangeHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        dst = tmp_path / "sample.tzf.gz"
        part = tmp_path / "sample.tzf.gz.part"
        part.write_bytes(payload[:1000])  # Simulate interrupted partial download

        out_path, actual_sha = download_with_resume_and_verify(
            f"http://127.0.0.1:{port}/sample.tzf.gz",
            dst,
            expected_sha256=expected_sha,
        )
        assert out_path == dst
        assert actual_sha == expected_sha
        assert compute_sha256(dst) == expected_sha
        assert dst.read_bytes() == payload
        assert (tmp_path / "sample.tzf.gz.sha256").exists()
    finally:
        srv.shutdown()


def test_tinylid_dropzone_and_packaging_manifests(tmp_path):
    import json
    import wave
    from audio_dropzone import convert_to_pcm16_wav, is_supported_audio_file
    from tinylid import TinyLIDDetector

    # 1. TinyLID best-language selection filters to installed languages
    lang, conf = TinyLIDDetector._select_best_language(
        {"probabilities": {"fr": 0.92, "bn": 0.78, "en": 0.15}},
        allowed=["en", "bn"],
        fallback_language="en",
    )
    assert lang == "bn" and conf == 0.78

    # 2. Audio Drop-Zone supports voice note extensions & native 16kHz WAV pass-through
    assert is_supported_audio_file(Path("voice_note.ogg"))
    assert is_supported_audio_file(Path("meeting.mp3"))
    assert not is_supported_audio_file(Path("notes.txt"))

    src_wav = tmp_path / "clip.wav"
    with wave.open(str(src_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 8000)  # 0.5s silence
    dst_wav = tmp_path / "out.wav"
    dur = convert_to_pcm16_wav(src_wav, dst_wav)
    assert abs(dur - 0.5) < 0.01

    # 3. Verify WinGet, Scoop & Linux files exist and are valid
    root = Path(__file__).resolve().parent.parent
    scoop = json.loads((root / "bucket" / "tinyasr-voice-typer.json").read_text(encoding="utf-8"))
    assert scoop["license"] == "Apache-2.0"
    assert (root / "packaging" / "winget" / "AhmadSZayan.TinyASRVoiceTyper.yaml").exists()
    assert (root / "install_linux.sh").exists()
    assert (root / "run_linux.sh").exists()


def test_balanced_noise_filter_never_drops_quiet_speech():
    import numpy as np
    from audio_dsp import BalancedNoiseFilter, PreRollBuffer

    sr = 16000
    t = np.arange(sr // 2) / sr  # 0.5s
    # 50 Hz fan hum should be reduced by 75 Hz high-pass
    hum = (0.15 * np.sin(2 * np.pi * 50.0 * t) * 32767.0).astype("<i2")
    # Quiet 400 Hz speech tone (0.04 amplitude) must NEVER be hard-muted
    quiet_speech = (0.04 * np.sin(2 * np.pi * 400.0 * t) * 32767.0).astype("<i2")

    flt = BalancedNoiseFilter(sample_rate=sr, preset="balanced")
    out_hum = np.frombuffer(flt.process_pcm16(hum.tobytes()), dtype="<i2").astype(np.float32)
    hum_in_rms = float(np.sqrt(np.mean(hum.astype(np.float32) ** 2)))
    hum_out_rms = float(np.sqrt(np.mean(out_hum ** 2)))
    assert hum_out_rms < hum_in_rms * 0.75

    out_sp = np.frombuffer(flt.process_pcm16(quiet_speech.tobytes()), dtype="<i2").astype(np.float32)
    sp_in_rms = float(np.sqrt(np.mean(quiet_speech.astype(np.float32) ** 2)))
    sp_out_rms = float(np.sqrt(np.mean(out_sp ** 2)))
    assert sp_out_rms > sp_in_rms * 0.55  # Quiet speech preserved cleanly!

    buf = PreRollBuffer(sample_rate=sr, max_seconds=1.5)
    buf.append(quiet_speech.tobytes())
    assert abs(buf.duration_seconds - 0.5) < 0.01
    assert len(buf.get_bytes()) == len(quiet_speech.tobytes())


def test_context_safe_filler_cleaner_preserves_meaning():
    from text_pipeline import clean_filler_words

    # Hesitation fillers MUST be cleaned
    assert clean_filler_words("মানে, হুম, আমি কালকে আসব", "bn", True) == "আমি কালকে আসব"
    assert clean_filler_words("um, I think uh we should ship it", "en", True) == "I think we should ship it"
    assert clean_filler_words("ইয়া, এটা পাঠিয়ে দিয়েছি, আর কি।", "bn", True) == "এটা পাঠিয়ে দিয়েছি।"

    # Meaningful sentences MUST be 100% preserved
    assert clean_filler_words("এটার মানে কী?", "bn", True) == "এটার মানে কী?"
    assert clean_filler_words("আমি আর কি করব?", "bn", True) == "আমি আর কি করব?"
    assert clean_filler_words("I like this app", "en", True) == "I like this app"


def test_profiles_tinypar_and_free_selected_text_voice_edit():
    from text_pipeline import (
        apply_dictation_profile,
        apply_selected_text_voice_edit,
        apply_tinypar_paragraphs,
    )

    assert apply_dictation_profile("camel case user profile id", "code") == "userProfileId"
    assert apply_dictation_profile("snake case audio duck level", "code") == "audio_duck_level"
    assert apply_dictation_profile("hello team", "email") == "Hello team."

    long_text = "First sentence. Second sentence. Third sentence. However, fourth sentence starts a new topic."
    para = apply_tinypar_paragraphs(long_text, enabled=True, max_sentences_per_para=3)
    assert "\n\n" in para

    # 100% Free TinyASR-only Selected-Text Voice Edits (zero API / zero LLM)
    res, act = apply_selected_text_voice_edit("hello world", "uppercase")
    assert res == "HELLO WORLD" and act == "uppercase"
    res2, act2 = apply_selected_text_voice_edit("Buy milk. Call Arif.", "bullet list")
    assert res2 == "- Buy milk.\n- Call Arif." and act2 == "bullet_list"
    res3, act3 = apply_selected_text_voice_edit("old draft", "replace with final version")
    assert res3 == "final version" and act3 == "replaced"


def test_diagnostics_macos_and_inno_setup_packaging(tmp_path):
    from diagnostics import build_diagnostics_report

    rep = build_diagnostics_report(tmp_path, {"language": "en", "noise_filter": "balanced"}, ["Sample err"])
    assert "Privacy-Safe" in rep
    assert "noise_filter=balanced" in rep

    root = Path(__file__).resolve().parent.parent
    assert (root / "install_macos.sh").exists()
    assert (root / "run_macos.sh").exists()
    assert (root / "packaging" / "windows" / "TinyASR_Installer.iss").exists()


def test_meeting_captions_loopback_and_markdown_export(tmp_path):
    from meeting_captions import MeetingCaptionSession, find_system_loopback_device

    # Simulated Windows WASAPI & Linux Monitor devices
    win_devs = [
        {"index": 0, "name": "Microphone Array", "max_input_channels": 2, "max_output_channels": 0, "hostapi_name": "WASAPI", "default_samplerate": 48000},
        {"index": 1, "name": "Speakers (Realtek Audio)", "max_input_channels": 0, "max_output_channels": 2, "hostapi_name": "WASAPI", "default_samplerate": 48000},
    ]
    dev = find_system_loopback_device(win_devs)
    assert dev is not None and dev.backend == "wasapi_loopback" and dev.index == 1

    linux_devs = [
        {"index": 3, "name": "Monitor of Built-in Audio Analog Stereo", "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 48000},
    ]
    ldev = find_system_loopback_device(linux_devs)
    assert ldev is not None and ldev.backend == "linux_monitor" and ldev.index == 3

    sess = MeetingCaptionSession(meetings_dir=tmp_path, title="Sprint Sync", language="en")
    sess.add_caption("We are shipping v1.0 today.", language="en")
    sess.add_caption("আজকেই রিলিজ করে দিচ্ছি।", language="bn")
    lines = sess.get_overlay_lines(max_lines=2)
    assert len(lines) == 2
    md_path = sess.export_markdown()
    assert md_path.exists()
    content = md_path.read_text(encoding="utf-8")
    assert "# Sprint Sync" in content
    assert "`[BN]` আজকেই রিলিজ করে দিচ্ছি।" in content


def test_portable_usb_mode_paths_and_flag(tmp_path):
    from portable_mode import ensure_portable_layout, resolve_runtime_paths

    std = resolve_runtime_paths(tmp_path, force_portable=False)
    assert std.portable is False and std.config_path == tmp_path / "config.json"

    port = resolve_runtime_paths(tmp_path, force_portable=True)
    assert port.portable is True and port.root_dir == tmp_path / "PortableData"
    ensure_portable_layout(port)
    assert port.models_dir.exists() and port.meetings_dir.exists()

    # Auto-detect via portable.flag sentinel file
    (tmp_path / "portable.flag").write_text("", encoding="utf-8")
    auto_port = resolve_runtime_paths(tmp_path, force_portable=False)
    assert auto_port.portable is True and auto_port.config_path == tmp_path / "PortableData" / "config.json"


def test_github_pages_landing_site_and_no_slop():
    root = Path(__file__).resolve().parent.parent
    idx = root / "docs" / "index.html"
    assert idx.exists()
    html = idx.read_text(encoding="utf-8")
    assert "TinyASR Voice Typer" in html
    assert "Whisper vs. TinyASR Benchmark" in html
    assert "winget install AhmadSZayan.TinyASRVoiceTyper" in html
    assert "obsidian" not in html.lower()
    assert "#10b981" not in html.lower()


def test_tray_quick_profile_and_mic_wiring():
    root = Path(__file__).resolve().parent.parent
    app_src = (root / "app.py").read_text(encoding="utf-8")
    assert "Quick Profile" in app_src
    assert "Microphone" in app_src
    assert "Live Meeting Captions" in app_src
    assert "--portable" in app_src


def test_srt_and_vtt_subtitle_export(tmp_path):
    from audio_dropzone import FileTranscriptionResult
    from meeting_captions import MeetingCaptionSession

    # 1. Audio Drop-Zone -> .srt and .vtt
    res = FileTranscriptionResult(
        source_file="demo.mp3",
        detected_language="bn",
        duration_seconds=6.0,
        raw_text="আজকের ভিডিওতে স্বাগতম। এখন আমরা TinyASR টেস্ট করব।",
        final_text="আজকের ভিডিওতে স্বাগতম। এখন আমরা TinyASR টেস্ট করব।",
    )
    srt_path = res.export_subtitles(tmp_path / "demo.srt", fmt="srt")
    vtt_path = res.export_subtitles(tmp_path / "demo.vtt", fmt="vtt")
    srt_txt = srt_path.read_text(encoding="utf-8")
    vtt_txt = vtt_path.read_text(encoding="utf-8")
    assert "00:00:00,000 --> " in srt_txt and "আজকের ভিডিওতে স্বাগতম।" in srt_txt
    assert vtt_txt.startswith("WEBVTT") and "00:00:00.000 --> " in vtt_txt

    # 2. Meeting Captions -> .srt
    sess = MeetingCaptionSession(meetings_dir=tmp_path, title="YT Shoot", language="en")
    sess.add_caption("Welcome back everyone.", language="en")
    msrt = sess.export_subtitles(fmt="srt")
    assert msrt.exists() and "Welcome back everyone." in msrt.read_text(encoding="utf-8")


def test_backup_and_restore_roundtrip_and_zipslip_guard(tmp_path):
    import json
    from backup_restore import create_backup, restore_backup

    src_cfg = tmp_path / "src" / "config.json"
    src_ud = tmp_path / "src" / "user_data"
    src_cfg.parent.mkdir(parents=True, exist_ok=True)
    src_ud.mkdir(parents=True, exist_ok=True)
    src_cfg.write_text(json.dumps({"theme": "nordic", "language": "bn"}), encoding="utf-8")
    (src_ud / "memory.json").write_text(json.dumps({"lexicon": ["TinyASR"]}), encoding="utf-8")

    summary = create_backup(src_cfg, src_ud, tmp_path / "my.tinyasr-backup")
    assert summary.archive_path.exists()
    assert "config.json" in summary.files_included
    assert "user_data/memory.json" in summary.files_included

    dst_cfg = tmp_path / "dst" / "config.json"
    dst_ud = tmp_path / "dst" / "user_data"
    restored = restore_backup(summary.archive_path, dst_cfg, dst_ud)
    assert "config.json" in restored and "user_data/memory.json" in restored
    assert json.loads(dst_cfg.read_text(encoding="utf-8"))["theme"] == "nordic"
    assert json.loads((dst_ud / "memory.json").read_text(encoding="utf-8"))["lexicon"] == ["TinyASR"]


def test_linux_appimage_script_exists_and_valid():
    root = Path(__file__).resolve().parent.parent
    script = root / "packaging" / "linux" / "build_appimage.sh"
    assert script.exists()
    content = script.read_text(encoding="utf-8")
    assert "AppRun" in content and "appimagetool" in content


def test_shortcut_creator_and_inno_setup_checkboxes(tmp_path):
    from create_shortcuts import generate_app_icon

    ico = generate_app_icon(tmp_path / "tinyasr.ico")
    assert ico.exists() and ico.stat().st_size > 200

    root = Path(__file__).resolve().parent.parent
    iss = (root / "packaging" / "windows" / "TinyASR_Installer.iss").read_text(encoding="utf-8")
    assert 'Name: "startmenuicon"' in iss
    assert 'Name: "desktopicon"' in iss
    assert 'Name: "autostart"' in iss
    assert "Tasks: startmenuicon" in iss
    assert "Tasks: desktopicon" in iss
    assert "create_shortcuts.py --gui" in (root / "setup.bat").read_text(encoding="utf-8")


def test_local_stats_store_words_and_time_saved(tmp_path):
    from stats_store import StatsStore

    st = StatsStore(tmp_path, baseline_typing_wpm=40.0)
    # 80 words takes ~2.0 min typing at 40 WPM, ~0.5 min speaking (30s) -> 1.5 min saved
    snap = st.record_dictation(" ".join(["word"] * 80), lang_code="en", duration_seconds=30.0)
    assert snap.total_words == 80
    assert snap.total_sessions == 1
    assert abs(snap.minutes_saved - 1.5) < 0.05
    assert snap.avg_wpm == 160
    assert snap.words_by_language["en"] == 80

    # Persistence reload check
    st2 = StatsStore(tmp_path, baseline_typing_wpm=40.0)
    snap2 = st2.record_dictation("বাংলা ভয়েস টাইপিং টেস্ট", lang_code="bn", duration_seconds=2.0)
    assert snap2.total_words == 84
    assert snap2.words_by_language["bn"] == 4


def test_signpath_policy_and_lean_build_script():
    root = Path(__file__).resolve().parent.parent
    pol = (root / "packaging" / "windows" / "SIGNPATH_POLICY.md").read_text(encoding="utf-8")
    assert "SignPath" in pol
    bat = (root / "build_exe.bat").read_text(encoding="utf-8")
    assert "--exclude-module pytest" in bat
    assert "--collect-all tinyasr" in bat


# ── New Feature Tests: Voice Macros, Clipboard Ring, Hands-Free, Theme Sync, Publish Script ──

def test_voice_macros_exact_match_and_no_sentence_hijack(tmp_path):
    from voice_macros import VoiceMacroEngine

    executed = []
    engine = VoiceMacroEngine(tmp_path, executor=lambda m: (executed.append(m.target) or True, f"ok:{m.target}"))

    # Built-in exact match works (English & Bengali)
    r1 = engine.try_execute("Open Calculator.")
    assert r1.matched and r1.executed and executed[-1] == "open_calculator"
    r2 = engine.try_execute("স্ক্রিন লক করো")
    assert r2.matched and r2.executed and executed[-1] == "lock_screen"

    # Normal dictation sentence containing the phrase must NOT trigger a macro!
    r3 = engine.try_execute("I need to open calculator later today")
    assert not r3.matched and not r3.executed

    # Custom URL macro persists and validates
    engine.add_macro("open github", "open_url", "https://github.com", label="GitHub")
    engine2 = VoiceMacroEngine(tmp_path, executor=lambda m: (True, m.target))
    r4 = engine2.try_execute("open github")
    assert r4.matched and r4.executed and r4.message == "https://github.com"


def test_clipboard_ring_recent_and_pinned_voice_templates(tmp_path):
    from clipboard_ring import ClipboardRingStore

    store = ClipboardRingStore(tmp_path, max_items=3)
    store.push_dictation("First note", "en")
    store.push_dictation("Second note", "en")
    store.push_dictation("Third note", "bn")
    store.push_dictation("Fourth note", "en")
    assert len(store.recent_items()) == 3
    assert store.recent_items()[0].text == "Fourth note"

    store.pin_template("signature", "Best regards, Zahmed")
    store.pin_template("অফিস", "House 12, Road 4, Dhaka")

    reloaded = ClipboardRingStore(tmp_path, max_items=3)
    m1 = reloaded.match_voice_template("paste template signature")
    assert m1 is not None and m1.text == "Best regards, Zahmed"
    m2 = reloaded.match_voice_template("পিন অফিস পেস্ট")
    assert m2 is not None and "Dhaka" in m2.text
    assert reloaded.match_voice_template("normal text") is None


def test_hands_free_auto_pause_and_wake_word():
    from hands_free import HandsFreeController

    hf = HandsFreeController(speech_rms_threshold=0.02, speech_onset_ms=200, silence_pause_s=1.0, wake_word_enabled=True)
    # Quiet background noise stays idle
    assert hf.feed_rms(0.008, 100).action == "none"
    assert hf.state == "idle"

    # Sustained speech >= 200ms auto-starts
    assert hf.feed_rms(0.05, 120).action == "none"
    ev_start = hf.feed_rms(0.06, 120)
    assert ev_start.action == "start" and hf.state == "listening"

    # 1.0s continuous silence auto-commits and returns to idle
    assert hf.feed_rms(0.005, 500).action == "none"
    ev_commit = hf.feed_rms(0.005, 600)
    assert ev_commit.action == "commit" and hf.state == "idle"

    # Wake-word gating strips wake word or rejects non-wake utterances
    assert hf.strip_wake_word("Start typing, hello world") == "hello world"
    assert hf.strip_wake_word("টাইপ করো আজকের মিটিং") == "আজকের মিটিং"
    assert hf.strip_wake_word("just talking in the room") is None


def test_portable_system_theme_auto_sync():
    from theme_sync import DARK_THEME_KEY, LIGHT_THEME_KEY, resolve_synced_theme

    assert DARK_THEME_KEY == "graphite"
    assert LIGHT_THEME_KEY == "paper"
    assert resolve_synced_theme("nordic", auto_sync=False, detected_appearance="light") == "nordic"
    assert resolve_synced_theme("graphite", auto_sync=True, detected_appearance="light") == "paper"
    assert resolve_synced_theme("paper", auto_sync=True, detected_appearance="dark") == "graphite"


def test_backup_restore_includes_stats_macros_and_clipboard_ring(tmp_path):
    from backup_restore import create_backup, restore_backup
    from clipboard_ring import ClipboardRingStore
    from stats_store import StatsStore
    from voice_macros import VoiceMacroEngine

    cfg = tmp_path / "config.json"
    cfg.write_text('{"theme": "graphite"}', encoding="utf-8")
    ud = tmp_path / "user_data"
    StatsStore(ud).record_dictation("hello world test", "en")
    VoiceMacroEngine(ud).add_macro("open docs", "open_url", "https://docs.google.com")
    ClipboardRingStore(ud).pin_template("addr", "Dhaka")

    summary = create_backup(cfg, ud, tmp_path / "full.tinyasr-backup")
    assert "user_data/stats.json" in summary.files_included
    assert "user_data/voice_macros.json" in summary.files_included
    assert "user_data/clipboard_ring.json" in summary.files_included

    restore_dir = tmp_path / "restored"
    restored = restore_backup(summary.archive_path, restore_dir / "config.json", restore_dir / "user_data")
    assert "user_data/stats.json" in restored
    assert "user_data/voice_macros.json" in restored
    assert "user_data/clipboard_ring.json" in restored


def test_publish_github_scripts_exist_and_safe():
    root = Path(__file__).resolve().parent.parent
    bat = (root / "publish_github.bat").read_text(encoding="utf-8")
    sh = (root / "publish_github.sh").read_text(encoding="utf-8")
    assert "git init -b main" in bat and "git push origin" in bat
    assert "models/" in bat and "user_data/" in bat
    assert "git init -b main" in sh and "git push origin" in sh


# ── Batch 2 Tests: Meeting Summary, Mic Calibration, Banglish Code-Switch, Quick Tour ──

def test_offline_meeting_summary_en_and_bn():
    from meeting_summary import summarize_transcript

    transcript = (
        "Today we reviewed the Q1 release plan with the team. "
        "Action item: Zahmed will send the installer build by Friday. "
        "কালকে অফিসের রিপোর্ট পাঠাতে হবে। "
        "We also confirmed the offline accuracy benchmarks look solid."
    )
    res = summarize_transcript(transcript, title="Weekly Sync")
    assert len(res.action_items) == 2
    assert any("Friday" in a for a in res.action_items)
    assert any("পাঠাতে হবে" in a for a in res.action_items)
    assert "Friday" in res.dates_mentioned or "friday" in [d.lower() for d in res.dates_mentioned]
    assert "## Action Items" in res.markdown
    assert "- [ ] " in res.markdown


def test_mic_calibration_quiet_moderate_and_noisy():
    from mic_calibration import compute_calibration_from_rms

    quiet = compute_calibration_from_rms([0.001, 0.002, 0.0015, 0.002])
    assert quiet.recommended_noise_filter == "off"
    assert 0.015 <= quiet.recommended_threshold <= 0.025

    fan = compute_calibration_from_rms([0.009, 0.010, 0.011, 0.012])
    assert fan.recommended_noise_filter == "balanced"
    assert fan.recommended_threshold > fan.ambient_rms * 2.0

    noisy = compute_calibration_from_rms([0.025, 0.028, 0.030, 0.027])
    assert noisy.recommended_noise_filter == "strong"
    assert noisy.recommended_threshold <= 0.085


def test_banglish_code_switch_smart_punctuation():
    from code_switch import format_code_switch_text

    out_bn = format_code_switch_text("আজকে github-এ python api আপডেট করেছি.", lang_code="bn")
    assert "GitHub" in out_bn and "Python" in out_bn and "API" in out_bn
    assert out_bn.endswith("।")

    out_en = format_code_switch_text("deployed docker and vscode with json api", lang_code="en")
    assert "Docker" in out_en and "VS Code" in out_en and "JSON" in out_en and "API" in out_en


def test_quick_tour_five_sections_en_and_bn():
    from quick_tour import get_tour_steps

    en_steps = get_tour_steps("en")
    bn_steps = get_tour_steps("bn")
    assert len(en_steps) == 5 and len(bn_steps) == 5
    assert [s["section"] for s in en_steps] == ["home", "languages", "tools", "rules", "settings"]
    assert all(len(s["highlights"]) >= 3 for s in bn_steps)


def test_in_app_macro_and_template_editor_wired_in_app():
    root = Path(__file__).resolve().parent.parent
    src = "".join((root / f).read_text(encoding="utf-8") for f in ("app.py", "settings_ui.py"))
    assert "+ Add Macro" in src
    assert "+ Pin Template" in src
    assert "Calibrate Mic (5s)" in src
    assert "Save summary (.md)" in src
    assert "def open_quick_tour" in src
    assert "Update available:" in src


def test_code_switch_integrated_into_text_pipeline():
    from text_pipeline import process_dictated_text

    res = process_dictated_text("আজকে github আর python api চেক করেছি.", lang_code="bn", smart_format=True)
    assert res.action == "type"
    assert "GitHub" in res.text and "Python" in res.text and "API" in res.text


# ── Batch 3 Tests: All 22 New Power Features ──

def test_spoken_numbers_and_currency_en_and_bn():
    from dictation_enhancers import format_spoken_numbers_and_currency

    assert format_spoken_numbers_and_currency("পাঁচ হাজার টাকা দিতে হবে") == "৫,০০০ টাকা দিতে হবে"
    assert format_spoken_numbers_and_currency("দুই শত পঞ্চাশ টাকা") == "২৫০ টাকা"
    assert format_spoken_numbers_and_currency("It costs five hundred dollars today") == "It costs $500 today"
    assert format_spoken_numbers_and_currency("Budget is two thousand five hundred dollars") == "Budget is $2,500"


def test_code_dictation_developer_mode():
    from dictation_enhancers import apply_code_dictation

    assert "() => {}" in apply_code_dictation("const fn = arrow function")
    assert "userProfileName" in apply_code_dictation("camel case user profile name")
    assert "max_retry_count" in apply_code_dictation("snake case max retry count")
    assert "nav-bar-item" in apply_code_dictation("kebab case nav bar item")
    assert "try {" in apply_code_dictation("try catch")


def test_voice_symbols_and_profanity_masking():
    from dictation_enhancers import apply_voice_symbols, mask_sensitive_words

    assert apply_voice_symbols("Done check mark arrow right", enabled=True) == "Done ✓ →"
    assert apply_voice_symbols("Great job thumbs up", enabled=False) == "Great job thumbs up"
    assert mask_sensitive_words("That was damn slow", enabled=True) == "That was *** slow"
    assert mask_sensitive_words("Secret alpha project", enabled=True, custom_words=["alpha"]) == "Secret *** project"


def test_rolling_long_form_buffer_and_quick_formatter():
    from dictation_enhancers import RollingDictationBuffer, format_selected_text_offline

    buf = RollingDictationBuffer(max_pending_words=10)
    c1 = buf.push_chunk("First sentence is done. Second sentence starts")
    assert c1 == ["First sentence is done."]
    assert buf.flush() == "Second sentence starts"

    assert format_selected_text_offline("hello world", "uppercase") == "HELLO WORLD"
    assert format_selected_text_offline("hello world", "title case") == "Hello World"
    assert format_selected_text_offline("one. two.", "bullet list") == "- one.\n- two."
    assert format_selected_text_offline("one. two.", "numbered list") == "1. one.\n2. two."


def test_chained_workflows_and_daily_scratchpad(tmp_path):
    from productivity_hub import ChainedWorkflowEngine, DailyScratchpad
    from voice_macros import VoiceMacroEngine

    ran = []
    me = VoiceMacroEngine(tmp_path, executor=lambda m: (ran.append(m.target) or True, "ok"))
    wf = ChainedWorkflowEngine(tmp_path, me)
    hit, steps = wf.try_execute("morning setup")
    assert hit and len(steps) == 2 and ran == ["open_browser", "open_notepad"]

    pad = DailyScratchpad(tmp_path)
    p = pad.append_note("Finish release notes", tag="work")
    assert p.exists() and "Finish release notes" in p.read_text(encoding="utf-8") and "#work" in p.read_text(encoding="utf-8")


def test_searchable_history_auto_profile_and_community_pack(tmp_path):
    from productivity_hub import (
        DictationHistoryStore,
        export_community_pack,
        import_community_pack,
        resolve_profile_for_app,
    )

    hs = DictationHistoryStore(tmp_path)
    hs.add("Shipped the Python API", language="en", profile="code", tags=("dev",))
    hs.add("আজকের মিটিং শেষ", language="bn", profile="chat", tags=("meeting",))
    assert len(hs.search(query="python")) == 1
    assert len(hs.search(tag="meeting")) == 1
    assert "Shipped the Python API" in hs.export("csv")
    assert "# TinyASR Dictation History" in hs.export("md")

    assert resolve_profile_for_app("Code.exe") == "code"
    assert resolve_profile_for_app("OUTLOOK.EXE") == "email"
    assert resolve_profile_for_app("WhatsApp.exe") == "chat"

    pack_path = export_community_pack(tmp_path / "bn_pack.json", "Bangla Dev Pack", [{"trigger": "open docs", "action_type": "open_url", "target": "https://docs.python.org"}], lexicon={"টিম": "Team"})
    loaded = import_community_pack(pack_path)
    assert loaded["pack_name"] == "Bangla Dev Pack" and loaded["lexicon"]["টিম"] == "Team"


def test_media_pro_batch_dual_speaker_and_subtitle_optimizer(tmp_path):
    from media_pro import DualSpeakerCaptionLog, batch_transcribe_folder, optimize_subtitle_segments
    from subtitles import SubtitleCue

    # 42-char YouTube subtitle line-wrap optimizer
    long_seg = SubtitleCue(0.0, 5.0, "This is a deliberately long subtitle line that should wrap cleanly within forty two characters per line for YouTube viewers.")
    opt = optimize_subtitle_segments([long_seg], max_line_chars=42, max_lines=2)
    assert len(opt) >= 2
    for seg in opt:
        for line in seg.text.splitlines():
            assert len(line) <= 42

    # Dual-speaker separation
    log = DualSpeakerCaptionLog()
    log.add_line("remote", "Can you send the invoice?", 12.0, 15.0)
    log.add_line("you", "Sure, sending it now.", 5.0, 8.0)
    md = log.to_markdown()
    assert md.index("[You]") < md.index("[Remote]")
    assert "[Remote]" in log.to_subtitles("srt")

    # Batch audio folder transcriber
    in_dir = tmp_path / "audio_in"
    out_dir = tmp_path / "audio_out"
    in_dir.mkdir()
    (in_dir / "clip1.wav").write_bytes(b"RIFF")
    (in_dir / "clip2.ogg").write_bytes(b"OggS")
    res = batch_transcribe_folder(in_dir, out_dir, lambda p: [SubtitleCue(0.0, 2.0, f"Hello from {p.stem}")])
    assert len(res) == 2 and all(r.ok for r in res)
    assert (out_dir / "clip1.srt").exists() and (out_dir / "clip2.txt").exists()


def test_privacy_incognito_encrypted_backup_capsule_ram_and_cue(tmp_path):
    import pytest
    from privacy_and_polish import (
        CapsuleDisplayConfig,
        IncognitoController,
        ModelIdleUnloader,
        create_encrypted_backup,
        restore_encrypted_backup,
        synthesize_cue_wave,
    )

    inc = IncognitoController(False)
    assert inc.should_record_local_data() is True
    inc.toggle()
    assert inc.should_record_local_data() is False

    # Encrypted backup + wrong password rejection
    cfg = tmp_path / "config.json"
    cfg.write_text('{"theme": "graphite"}', encoding="utf-8")
    ud = tmp_path / "user_data"
    ud.mkdir()
    enc_path = create_encrypted_backup(cfg, ud, tmp_path / "secret.tinyasr-enc", "my-secret-pass")
    assert enc_path.exists()
    with pytest.raises(ValueError):
        restore_encrypted_backup(enc_path, tmp_path / "r1" / "config.json", tmp_path / "r1" / "ud", "wrong-pass")
    restored = restore_encrypted_backup(enc_path, tmp_path / "r2" / "config.json", tmp_path / "r2" / "ud", "my-secret-pass")
    assert "config.json" in restored

    # Capsule Mini-Dot & Opacity
    assert CapsuleDisplayConfig(mode="mini_dot").dimensions() == (42, 42)
    assert CapsuleDisplayConfig(opacity=0.2).clamped_opacity() == 0.45

    # RAM Idle Auto-Unload Timer
    unloaded = []
    timer = ModelIdleUnloader(idle_minutes=15, unload_fn=lambda: unloaded.append(True))
    timer.touch(now=100.0)
    assert timer.check(now=500.0) is False
    assert timer.check(now=100.0 + 16 * 60.0) is True
    assert len(unloaded) == 1

    # Custom audio cue wave
    w = synthesize_cue_wave("start", volume=0.4)
    assert len(w) > 1000 and float(w.max()) <= 0.41


def test_generated_assets_and_inno_setup_release_pipeline():
    root = Path(__file__).resolve().parent.parent
    assert (root / "docs" / "assets" / "preview_graphite.png").exists()
    assert (root / "docs" / "assets" / "preview_warm_paper.png").exists()
    assert (root / "docs" / "assets" / "demo_capsule.gif").exists()
    assert (root / "build_installer.bat").exists()
    wf = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "TinyASR_Installer.iss" in wf


# ── Batch 4 Tests: All 12 Final Power & Release Features ──

def test_voice_cursor_navigation_tts_and_push_to_mute():
    from voice_accessibility import (
        MicMuteController,
        execute_cursor_edit,
        match_cursor_edit_command,
        read_back_text,
    )

    c1 = match_cursor_edit_command("delete last word")
    c2 = match_cursor_edit_command("শেষ শব্দ মুছো")
    c3 = match_cursor_edit_command("copy all")
    assert c1 is not None and c2 is not None and c3 is not None
    sent = []
    assert execute_cursor_edit(c1, send_shortcut_fn=lambda k: sent.append(k), platform="win32")
    assert sent[-1] == ("ctrl", "backspace")

    ok_win, cmd_win = read_back_text("Hello TinyASR", dry_run=True, platform="win32")
    ok_mac, cmd_mac = read_back_text("Hello TinyASR", dry_run=True, platform="darwin")
    assert ok_win and cmd_win[0] == "powershell"
    assert ok_mac and cmd_mac == ["say", "Hello TinyASR"]

    mute = MicMuteController(False)
    assert mute.hud_status()["state"] == "live"
    mute.toggle()
    assert mute.hud_status()["state"] == "muted"


def test_developer_vault_sync_safe_cli_plugins_and_local_bridge(tmp_path):
    import json
    import urllib.request
    from developer_integrations import (
        LocalBridgeServer,
        PluginManager,
        VaultNoteSync,
        match_cli_voice_command,
    )

    # Obsidian / Logseq direct vault sync
    vs = VaultNoteSync(tmp_path / "ObsidianVault")
    note = vs.save_daily_note("Reviewed v1.0.0 release checklist")
    content = note.read_text(encoding="utf-8")
    assert "tags: [tinyasr, voice-note]" in content and "Reviewed v1.0.0" in content

    # Safe CLI commands never auto-press Enter
    cli = match_cli_voice_command("git status")
    assert cli is not None and cli.command == "git status" and cli.auto_enter is False
    assert match_cli_voice_command("rm -rf /") is None

    # Custom plugin loader with exception isolation
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    (pdir / "good_plugin.py").write_text(
        "def transform_text(text, lang_code):\n    return text.replace('foo', 'BAR')\n",
        encoding="utf-8",
    )
    (pdir / "bad_plugin.py").write_text(
        "def transform_text(text, lang_code):\n    raise RuntimeError('boom')\n",
        encoding="utf-8",
    )
    pm = PluginManager(pdir)
    loaded = pm.load_all()
    assert "good_plugin" in loaded
    assert pm.apply_text_transforms("hello foo", "en") == "hello BAR"

    # Localhost-only REST bridge (ephemeral port 0)
    srv = LocalBridgeServer(port=0, stats_provider=lambda: {"words": 42})
    port = srv.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            assert json.loads(r.read().decode("utf-8"))["status"] == "ok"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/stats", timeout=2) as r:
            assert json.loads(r.read().decode("utf-8"))["words"] == 42
    finally:
        srv.stop()


def test_multilang_lexicon_audio_health_and_device_watchdog():
    import numpy as np
    from quality_and_multilang import (
        AudioDeviceWatchdog,
        AudioHealthMonitor,
        get_lexicon_pack,
        list_available_lexicon_languages,
    )

    langs = list_available_lexicon_languages()
    assert {"bn", "en", "hi", "ar", "es", "fr", "de"}.issubset(set(langs))
    assert get_lexicon_pack("bn")["গিটহাব"] == "GitHub"
    assert get_lexicon_pack("en")["get hub"] == "GitHub"
    assert get_lexicon_pack("hi")["गिटहब"] == "GitHub"
    assert get_lexicon_pack("de")["dsgvo"] == "DSGVO"

    mon = AudioHealthMonitor()
    ok = mon.inspect_frame(np.full(512, 0.15, dtype=np.float32))
    assert ok.state == "ok"
    clip = mon.inspect_frame(np.full(512, 0.999, dtype=np.float32))
    assert clip.state == "clipping"

    reconnected = []
    wd = AudioDeviceWatchdog(timeout_s=3.0, reconnect_fn=lambda: (reconnected.append(True) or True))
    wd.heartbeat(now=10.0)
    assert wd.check_and_recover(is_recording=True, now=11.0) is False
    assert wd.check_and_recover(is_recording=True, now=14.0) is True
    assert len(reconnected) == 1


def test_release_preflight_and_readme_assets():
    from release_preflight import run_release_preflight

    root = Path(__file__).resolve().parent.parent
    rep = run_release_preflight(root)
    assert rep.passed is True and rep.gitignore_ok is True and rep.missing_files == []
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "hero_banner.jpg" in readme and "studio_themes.jpg" in readme
    assert "বাংলায় কুইক স্টার্ট" in readme


# ── Batch 5 Tests: v2.0 Ecosystem Features + In-App Donate ──

def test_example_plugins_pack_works():
    import importlib.util
    root = Path(__file__).resolve().parent.parent / "plugins" / "examples"

    def _load(name):
        spec = importlib.util.spec_from_file_location(name, root / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    tbl = _load("markdown_table_formatter").transform_text("table: Name, Role | Alice, Dev | Bob, QA")
    assert "| Name | Role |" in tbl and "| Alice | Dev |" in tbl

    gr_en = _load("email_greetings").transform_text("greet Sarah", "en")
    gr_bn = _load("email_greetings").transform_text("greet রহিম", "bn")
    assert "Hi Sarah," in gr_en and "রহিম" in gr_bn

    cc = _load("code_comment_wrapper")
    assert cc.transform_text("py comment fix retry") == "# TODO: fix retry"
    assert cc.transform_text("js comment handle null") == "// TODO: handle null"

    dt = _load("bangla_date_stamp").transform_text("আজকের তারিখ", "bn")
    assert len(dt) == 10 and dt.count("-") == 2


def test_spreadsheet_voice_entry_mode_en_and_bn():
    from spreadsheet_mode import execute_spreadsheet_actions, has_spreadsheet_commands, parse_spreadsheet_utterance

    utt = "500 next cell 1200 পরের ঘর Dhaka next row"
    assert has_spreadsheet_commands(utt) is True
    acts = parse_spreadsheet_utterance(utt)
    typed, keys = [], []
    count = execute_spreadsheet_actions(acts, type_fn=typed.append, key_fn=keys.append)
    assert count == 6
    assert typed == ["500", "1200", "Dhaka"]
    assert keys == ["tab", "tab", "enter"]


def test_workspace_profiles_work_vs_personal_isolation(tmp_path):
    from workspace_profiles import WorkspaceProfileManager

    mgr = WorkspaceProfileManager(tmp_path)
    assert mgr.active_profile().name == "Personal"
    work = mgr.switch_profile("Work")
    assert work.name == "Work" and work.data_dir.exists()
    custom = mgr.create_profile("Freelance")
    assert custom.slug == "freelance"
    reloaded = WorkspaceProfileManager(tmp_path)
    assert reloaded.active_profile().name == "Work"
    assert len(reloaded.list_profiles()) == 3


def test_browser_extension_msix_flatpak_and_funding_files():
    import json
    root = Path(__file__).resolve().parent.parent

    mf = json.loads((root / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert mf["manifest_version"] == 3
    assert "http://127.0.0.1:18765/*" in mf["host_permissions"]
    assert (root / "browser_extension" / "content.js").exists()
    assert (root / "browser_extension" / "popup.html").exists()

    assert (root / "packaging" / "msix" / "AppxManifest.xml").exists()
    assert (root / "packaging" / "flatpak" / "io.github.tinyasr.VoiceTyper.yml").exists()
    assert (root / ".github" / "FUNDING.yml").exists()
    assert "Support Free Open-Source Development" in (root / "settings_ui.py").read_text(encoding="utf-8")


def test_bridge_controls_work_for_the_extension_but_not_for_websites():
    import json
    import urllib.error
    import urllib.request
    from developer_integrations import LocalBridgeServer

    calls = []
    srv = LocalBridgeServer(port=0)
    srv.control = lambda action, value: calls.append((action, value)) is None and action == "toggle"
    port = srv.start()

    def post(path, body, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode(), headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=2) as r:
                return r.status, json.loads(r.read()), r.headers.get("Access-Control-Allow-Origin")
        except urllib.error.HTTPError as e:
            return e.code, {}, e.headers.get("Access-Control-Allow-Origin")

    try:
        ext = "chrome-extension://abc"
        assert post("/control", {"action": "toggle"}, Origin=ext) == (200, {"ok": True}, ext)
        assert post("/control", {"action": "nope"}, Origin=ext)[0] == 400
        before = len(calls)
        assert post("/control", {"action": "toggle"}, Origin="https://evil.example")[0] == 403
        assert post("/control", {"action": "toggle"}, Host="evil.example")[0] == 403
        assert len(calls) == before
        assert post("/format", {"text": "a b", "command": "upper"}, Origin=ext)[1] == {"text": "A B"}
    finally:
        srv.stop()


def test_update_check_works_when_the_github_api_limit_is_used_up(monkeypatch):
    import contextlib
    import urllib.error
    import updater as up

    def fake(req, timeout=0):
        if "api.github.com" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", None, None)
        url = "https://github.com/o/r/releases/tag/v9.9.9" if req.full_url.endswith("/latest") else req.full_url
        return contextlib.nullcontext(type("R", (), {"url": url})())

    monkeypatch.setattr(up.urllib.request, "urlopen", fake)
    info = up.check_for_updates("o/r", "1.3.0")
    assert info.update_available and info.latest_version == "9.9.9"
    assert info.download_url.startswith("https://github.com/o/r/releases/download/v9.9.9/TinyASR_Voice_Typer")


def test_training_clip_keeps_the_whole_recording_with_its_checked_text(tmp_path):
    import json
    import zipfile
    from local_trainer import LocalTrainer
    from memory_store import MemoryStore

    t = LocalTrainer(tmp_path, MemoryStore(tmp_path / "memory.json"))
    a = t.add_clip(b"\1\0" * 16000, "ঘুম হয়ে যায়।", "bn")
    b = t.add_clip(b"\1\0" * 16000, "অন্য কথা", "bn")
    assert a and b
    assert t.add_clip(b"\0" * (LocalTrainer.MAX_BYTES + 2), "too long", "bn") is None
    assert t.add_clip(b"\0" * 32000, "", "bn") is None
    t.review_clip(a, "গু হয়ে যায়।")
    assert not t.memory.corrections  # one sentence must not become a rule for every sentence
    assert t.export_training_zip(tmp_path / "out.zip") == 1
    with zipfile.ZipFile(tmp_path / "out.zip") as z:
        row = json.loads(z.read("manifest.jsonl"))
        assert row["text"] == "গু হয়ে যায়।" and row["seconds"] == 1.0 and len(z.read(row["audio"])) == 32044
    t.delete_clip(b)
    assert [r["id"] for r in t.clips()] == [a] and not (t.clips_dir / f"{b}.wav").exists()


def test_saved_bangla_words_never_change_the_inside_of_other_words():
    from text_pipeline import apply_snippets

    assert apply_snippets("গুবলেট হয়ে গেছে, গু আর আগুন", {"গু": "ময়লা"}) == "গুবলেট হয়ে গেছে, ময়লা আর আগুন"
    assert apply_snippets("রহিমের বই রহিমকে দাও", {"রহিম": "রহীম"}) == "রহীমের বই রহীমকে দাও"
