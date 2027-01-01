"""Streaming TinyASR engine wrapper supporting:
  1. Warm Persistent Rust Daemon (`tinyasr_helper.exe --daemon`) — keeps active
     model in RAM for instant <1 ms start latency across dictation sessions.
  2. `tinyasr-python` CLI fallback (`tinyasr stream --model ... --language ... --offline`).

Supports ALL official Telegram TinyASR language packs from `models_catalog.py`,
strictly locking each session to one selected language.
"""

from __future__ import annotations

import base64
import json
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

from models_catalog import PACK_BY_CODE, get_pack

BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def find_rust_helper() -> Optional[Path]:
    candidates = [
        BASE_DIR / "tinyasr_helper.exe",
        BASE_DIR / "rust_helper" / "target" / "release" / "tinyasr_helper.exe",
        BASE_DIR / "rust_helper" / "target" / "release" / "tinyasr_helper",
    ]
    for path in candidates:
        if path.exists() and path.is_file():
            return path
    return None


def has_native_tinyasr_pkg() -> bool:
    try:
        import tinyasr  # noqa: F401
        return True
    except Exception:
        return False


def find_tinyasr_cli() -> Optional[str]:
    found = shutil.which("tinyasr")
    if found:
        return found
    # Check beside current Python executable (.venv/Scripts/tinyasr.exe or .venv/bin/tinyasr)
    exe_dir = Path(sys.executable).resolve().parent
    for name in ("tinyasr.exe", "tinyasr"):
        cand = exe_dir / name
        if cand.exists() and cand.is_file():
            return str(cand)
    return None


def detect_backend(preferred: str = "auto") -> str:
    if preferred == "rust" and find_rust_helper():
        return "rust"
    if preferred == "native_py" and has_native_tinyasr_pkg():
        return "native_py"
    if preferred == "python_cli" and find_tinyasr_cli():
        return "python_cli"
    if find_rust_helper():
        return "rust"
    if has_native_tinyasr_pkg():
        return "native_py"
    if find_tinyasr_cli():
        return "python_cli"
    return "missing"


def words_to_text(words: list) -> str:
    parts: list[str] = []
    for item in words:
        if isinstance(item, str):
            text, join = item, False
        elif isinstance(item, dict):
            text = str(item.get("text", ""))
            join = bool(item.get("join", False))
        else:
            continue
        if not text:
            continue
        if parts and not join:
            parts.append(" ")
        parts.append(text)
    return "".join(parts).strip()


def resolve_model_paths(lang_code: str, models_dir: Path, prefer_uncompressed: bool) -> tuple[Path, Path]:
    pack = get_pack(lang_code)
    vad_path = models_dir / "silero_vad.onnx"
    if not vad_path.exists():
        raise FileNotFoundError(
            f"Silero VAD file missing: {vad_path}\nDownload a language pack in Settings -> Languages."
        )
    tzf_path = models_dir / pack.tzf_name
    gz_path = models_dir / Path(pack.repo_gz).name
    if prefer_uncompressed:
        if not tzf_path.exists():
            raise FileNotFoundError(
                f"Model file missing: {tzf_path}\nDownload {pack.name} in Settings -> Languages."
            )
        return tzf_path, vad_path
    if gz_path.exists():
        return gz_path, vad_path
    if tzf_path.exists():
        return tzf_path, vad_path
    raise FileNotFoundError(
        f"Model file missing for {pack.name}.\nDownload it in Settings -> Languages."
    )


class WarmTinyASRDaemon:
    """Persistent resident Rust daemon keeping the selected TinyASR model warm in RAM."""

    def __init__(self, models_dir: Path, cmd_override: Optional[list[str]] = None) -> None:
        self.models_dir = models_dir
        self._cmd_override = cmd_override
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._loaded_lang: Optional[str] = None
        self._active_session = False
        self._suppress = False
        self._committed_any = False

        self._on_ready: Optional[Callable[[], None]] = None
        self._on_partial: Optional[Callable[[str], None]] = None
        self._on_commit: Optional[Callable[[str], None]] = None
        self._on_error: Optional[Callable[[str], None]] = None
        self._done_event = threading.Event()
        self._loaded_event = threading.Event()
        self._last_error: Optional[str] = None

    def _ensure_process(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        if self._cmd_override is not None:
            cmd = list(self._cmd_override)
        else:
            helper = find_rust_helper()
            if helper is None:
                raise RuntimeError("tinyasr_helper.exe not found. Run setup.bat first.")
            cmd = [str(helper), "--daemon"]

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            creationflags=creation_flags,
        )
        self._proc = proc
        self._loaded_lang = None
        threading.Thread(target=self._reader_loop, args=(proc,), daemon=True).start()

    def _send_json(self, obj: dict) -> None:
        proc = self._proc
        if not proc or not proc.stdin:
            return
        payload = (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")
        with self._write_lock:
            proc.stdin.write(payload)
            proc.stdin.flush()

    def preload(self, lang_code: str) -> None:
        """Load the model into RAM ahead of time so clicking mic is instantaneous."""
        if lang_code not in PACK_BY_CODE:
            raise ValueError(f"Unsupported language: {lang_code}")
        with self._lock:
            self._ensure_process()
            if self._loaded_lang == lang_code:
                return
            model_path, vad_path = resolve_model_paths(lang_code, self.models_dir, prefer_uncompressed=True)
            self._loaded_event.clear()
            self._last_error = None
            self._send_json(
                {
                    "cmd": "load",
                    "model": str(model_path),
                    "vad": str(vad_path),
                    "lang": lang_code,
                }
            )
            self._loaded_event.wait(timeout=10.0)
            if self._last_error:
                raise RuntimeError(self._last_error)
            self._loaded_lang = lang_code

    def start_session(
        self,
        lang_code: str,
        on_ready: Optional[Callable[[], None]] = None,
        on_partial: Optional[Callable[[str], None]] = None,
        on_commit: Optional[Callable[[str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.preload(lang_code)
        with self._lock:
            self._on_ready = on_ready
            self._on_partial = on_partial
            self._on_commit = on_commit
            self._on_error = on_error
            self._active_session = True
            self._suppress = False
            self._committed_any = False
            self._done_event.clear()
            self._send_json({"cmd": "start", "lang": lang_code})

    def push_pcm16(self, pcm_bytes: bytes) -> None:
        if not self._active_session or not pcm_bytes:
            return
        b64 = base64.b64encode(pcm_bytes).decode("ascii")
        try:
            self._send_json({"cmd": "audio", "pcm_b64": b64})
        except Exception:
            pass

    def stop_session(self, flush: bool = True) -> None:
        if not self._active_session:
            return
        self._active_session = False
        self._suppress = not flush
        try:
            self._send_json({"cmd": "finish" if flush else "cancel"})
            self._done_event.wait(timeout=4.0 if flush else 1.0)
        except Exception:
            pass

    def shutdown(self) -> None:
        self._active_session = False
        self._suppress = True
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.write(b'{"cmd":"quit"}\n')
                    proc.stdin.flush()
                    proc.stdin.close()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        if not proc.stdout:
            return
        for raw_line in iter(proc.stdout.readline, b""):
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            self._dispatch(ev)

    def _dispatch(self, ev: dict) -> None:
        etype = ev.get("type")
        if etype == "loaded":
            self._loaded_event.set()
        elif etype == "ready":
            if not self._suppress and self._on_ready:
                self._on_ready()
        elif etype == "partial":
            if self._suppress:
                return
            open_txt = words_to_text(ev.get("open", []))
            tail_txt = words_to_text(ev.get("tail", []))
            combined = " ".join(p for p in (open_txt, tail_txt) if p).strip()
            if self._on_partial:
                self._on_partial(combined)
        elif etype == "commit":
            if self._suppress:
                return
            text = words_to_text(ev.get("words", []))
            if text and self._on_commit:
                self._committed_any = True
                self._on_commit(text)
        elif etype == "replace":
            if self._suppress or self._committed_any:
                return
            text = words_to_text(ev.get("words", []))
            if text and self._on_commit:
                self._committed_any = True
                self._on_commit(text)
        elif etype == "done":
            self._done_event.set()
        elif etype == "error":
            msg = str(ev.get("message", "Unknown TinyASR error"))
            self._last_error = msg
            self._loaded_event.set()
            self._done_event.set()
            if not self._suppress and self._on_error:
                self._on_error(msg)


_NATIVE_MODEL_CACHE: dict[tuple[str, str], object] = {}
_NATIVE_MODEL_LOCK = threading.Lock()

# The native engine accepts at most five minutes of audio per live stream, so long
# dictations and meetings are rolled over to a fresh stream shortly before that.
NATIVE_STREAM_MAX_BYTES = 285 * 16000 * 2


def get_native_model(lang_code: str, models_dir: Path) -> object:
    """Return the in-process TinyASR model for `lang_code`, loading it once."""
    import tinyasr

    model_path, vad_path = resolve_model_paths(lang_code, models_dir, prefer_uncompressed=True)
    key = (str(model_path), str(vad_path))
    with _NATIVE_MODEL_LOCK:
        model = _NATIVE_MODEL_CACHE.get(key)
        if model is None:
            model = tinyasr.Model(model_path, vad=vad_path, offline=True)
            _NATIVE_MODEL_CACHE[key] = model
    return model


def unload_native_models() -> None:
    """Drop warm in-process models to free RAM; they reload on next use."""
    with _NATIVE_MODEL_LOCK:
        _NATIVE_MODEL_CACHE.clear()


class TinyASRStreamSession:
    """Fallback one-shot streaming session for tinyasr-python CLI."""

    def __init__(
        self,
        language: str,
        models_dir: Path,
        sample_rate: int = 16000,
        on_ready: Optional[Callable[[], None]] = None,
        on_partial: Optional[Callable[[str], None]] = None,
        on_commit: Optional[Callable[[str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        cmd_override: Optional[list[str]] = None,
    ) -> None:
        self.lang = get_pack(language)
        self.models_dir = models_dir
        self.sample_rate = sample_rate
        self.on_ready = on_ready
        self.on_partial = on_partial
        self.on_commit = on_commit
        self.on_error = on_error
        self._cmd_override = cmd_override

        self._proc: Optional[subprocess.Popen] = None
        self.done = threading.Event()  # set once the last words have been delivered
        self._native_stream = None
        self._audio_queue: queue.Queue[Optional[bytes]] = queue.Queue(maxsize=120)
        self._running = False
        self._stopped_by_user = False
        self._suppress_output = False
        self._committed_any = False

    def _start_native_inprocess(self) -> None:
        model = get_native_model(self.lang.code, self.models_dir)
        stream = model.stream(language=self.lang.code)
        self._native_stream = stream
        self._running = True
        self._stopped_by_user = False
        self._suppress_output = False
        self._committed_any = False
        if self.on_ready:
            self.on_ready()

        def _worker() -> None:
            import tinyasr as _ta

            nonlocal stream
            stream_bytes = 0

            def _event_text(ev, *fields: str) -> str:
                # Events carry Word tuples (Partial: open + tail, Commit: words), not a text field.
                words = [w for f in fields for w in (getattr(ev, f, None) or ())]
                if words:
                    return "".join(w.text if (w.join or i == 0) else f" {w.text}" for i, w in enumerate(words)).strip()
                return str(getattr(ev, "text", "") or "").strip()

            def _emit_events(events) -> None:
                if self._suppress_output:
                    return
                for ev in events:
                    if isinstance(ev, _ta.Partial):
                        txt = _event_text(ev, "open", "tail")
                        if txt and self.on_partial:
                            self.on_partial(txt)
                    elif isinstance(ev, _ta.Commit):
                        txt = _event_text(ev, "words")
                        if txt and self.on_commit:
                            self._committed_any = True
                            self.on_commit(txt)

            try:
                while True:
                    chunk = self._audio_queue.get()
                    if chunk is None:
                        break
                    if stream_bytes + len(chunk) > NATIVE_STREAM_MAX_BYTES:
                        _emit_events(stream.finish())
                        stream.close()
                        stream = model.stream(language=self.lang.code)
                        self._native_stream = stream
                        stream_bytes = 0
                    stream_bytes += len(chunk)
                    _emit_events(stream.push(chunk))
                if not self._suppress_output:
                    _emit_events(stream.finish())
            except Exception as exc:
                if not self._stopped_by_user and self.on_error:
                    self.on_error(f"TinyASR error: {exc}")
            finally:
                try:
                    stream.close()
                except Exception:
                    pass
                self._native_stream = None
                self._running = False
                self.done.set()

        threading.Thread(target=_worker, daemon=True, name="TinyASRNativeStream").start()

    def start(self) -> None:
        if self._cmd_override is None and has_native_tinyasr_pkg():
            self._start_native_inprocess()
            return
        if self._cmd_override is not None:
            cmd = list(self._cmd_override)
        else:
            cli = find_tinyasr_cli()
            if not cli:
                raise RuntimeError("No TinyASR backend found. Install tinyasr>=0.3.0.")
            model_path, vad_path = resolve_model_paths(self.lang.code, self.models_dir, prefer_uncompressed=False)
            cmd = [cli, "stream", "--model", str(model_path), "--vad", str(vad_path), "--language", self.lang.code, "--offline"]

        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            creationflags=creation_flags,
        )
        self._proc = proc
        self._running = True
        self._stopped_by_user = False
        self._suppress_output = False
        self._committed_any = False

        threading.Thread(target=self._writer_loop, args=(proc,), daemon=True).start()
        threading.Thread(target=lambda: (self._reader_loop(proc), self.done.set()), daemon=True).start()
        threading.Thread(target=self._stderr_loop, args=(proc,), daemon=True).start()

    def push_pcm16(self, pcm_bytes: bytes) -> None:
        if not self._running or not pcm_bytes:
            return
        try:
            self._audio_queue.put_nowait(pcm_bytes)
        except queue.Full:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._audio_queue.put_nowait(pcm_bytes)
            except queue.Full:
                pass

    def stop(self, flush: bool = True) -> None:
        if not self._running:
            return
        self._running = False
        self._stopped_by_user = True
        self._suppress_output = not flush
        proc = self._proc
        # The stop marker must always get in, or the worker would wait forever.
        while True:
            try:
                self._audio_queue.put_nowait(None)
                break
            except queue.Full:
                try:
                    self._audio_queue.get_nowait()
                except queue.Empty:
                    pass
        if proc is not None and not flush:
            try:
                proc.terminate()
            except Exception:
                pass
        self._proc = None

    def _writer_loop(self, proc: subprocess.Popen) -> None:
        if not proc.stdin:
            return
        try:
            while True:
                chunk = self._audio_queue.get()
                if chunk is None:
                    break
                proc.stdin.write(chunk)
                proc.stdin.flush()
        except Exception:
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        if not proc.stdout:
            return
        for raw_line in iter(proc.stdout.readline, b""):
            if self._suppress_output:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            etype = ev.get("type")
            if etype == "ready" and self.on_ready:
                self.on_ready()
            elif etype == "partial" and self.on_partial:
                combined = " ".join(p for p in (words_to_text(ev.get("open", [])), words_to_text(ev.get("tail", []))) if p).strip()
                self.on_partial(combined)
            elif etype == "commit" and self.on_commit:
                txt = words_to_text(ev.get("words", []))
                if txt:
                    self._committed_any = True
                    self.on_commit(txt)
            elif etype == "replace" and not self._committed_any and self.on_commit:
                txt = words_to_text(ev.get("words", []))
                if txt:
                    self._committed_any = True
                    self.on_commit(txt)
            elif etype == "error" and self.on_error:
                self.on_error(str(ev.get("message", "Unknown error")))

    def _stderr_loop(self, proc: subprocess.Popen) -> None:
        if not proc.stderr:
            return
        lines = [l.decode("utf-8", errors="replace").strip() for l in iter(proc.stderr.readline, b"") if l.strip()]
        rc = proc.wait()
        if not self._stopped_by_user and rc not in (0, None) and lines and self.on_error:
            self.on_error(lines[-1])


class DualLanguageOrchestrator:
    """Runs two warm TinyASR daemons in parallel for bilingual / code-switching dictation.

    Note: Telegram's single-pack benchmarks show single-language mode is most accurate;
    this experimental orchestrator feeds the exact same 16 kHz PCM stream to two warm
    language daemons and selects the cleaner/higher-signal transcript on stop.
    """

    def __init__(self, models_dir: Path, cmd_override: Optional[list[str]] = None) -> None:
        self.primary = WarmTinyASRDaemon(models_dir, cmd_override=cmd_override)
        self.secondary = WarmTinyASRDaemon(models_dir, cmd_override=cmd_override)
        self._lock = threading.Lock()
        self._primary_chunks: list[str] = []
        self._secondary_chunks: list[str] = []
        self._on_commit: Optional[Callable[[str, str], None]] = None
        self._primary_lang = "en"
        self._secondary_lang = "bn"
        self._active = False

    def preload(self, primary_lang: str, secondary_lang: str) -> None:
        self.primary.preload(primary_lang)
        if secondary_lang and secondary_lang != primary_lang:
            self.secondary.preload(secondary_lang)

    def start_session(
        self,
        primary_lang: str,
        secondary_lang: str,
        on_partial: Optional[Callable[[str], None]] = None,
        on_commit: Optional[Callable[[str, str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._primary_lang = primary_lang
        self._secondary_lang = secondary_lang
        self._primary_chunks = []
        self._secondary_chunks = []
        self._on_commit = on_commit
        self._active = True

        self.primary.start_session(
            primary_lang,
            on_partial=on_partial,
            on_commit=lambda txt: self._record_chunk(True, txt),
            on_error=on_error,
        )
        if secondary_lang and secondary_lang != primary_lang:
            self.secondary.start_session(
                secondary_lang,
                on_commit=lambda txt: self._record_chunk(False, txt),
            )

    def _record_chunk(self, is_primary: bool, txt: str) -> None:
        with self._lock:
            if is_primary:
                self._primary_chunks.append(txt)
            else:
                self._secondary_chunks.append(txt)

    def push_pcm16(self, pcm_bytes: bytes) -> None:
        if not self._active:
            return
        self.primary.push_pcm16(pcm_bytes)
        if self._secondary_lang and self._secondary_lang != self._primary_lang:
            self.secondary.push_pcm16(pcm_bytes)

    @staticmethod
    def _score_candidate(text: str) -> float:
        s = text.strip()
        if not s:
            return 0.0
        words = s.split()
        alpha_chars = sum(1 for ch in s if ch.isalpha())
        return alpha_chars + len(words) * 1.5

    def stop_session(self, flush: bool = True) -> None:
        if not self._active:
            return
        self._active = False
        self.primary.stop_session(flush=flush)
        if self._secondary_lang and self._secondary_lang != self._primary_lang:
            self.secondary.stop_session(flush=flush)
        if not flush or not self._on_commit:
            return
        p_txt = " ".join(self._primary_chunks).strip()
        s_txt = " ".join(self._secondary_chunks).strip()
        if not p_txt and not s_txt:
            return
        if self._score_candidate(s_txt) > self._score_candidate(p_txt) * 1.15:
            self._on_commit(s_txt, self._secondary_lang)
        else:
            self._on_commit(p_txt or s_txt, self._primary_lang if p_txt else self._secondary_lang)

    def shutdown(self) -> None:
        self._active = False
        self.primary.shutdown()
        self.secondary.shutdown()
