"""Power-User & Developer Integrations (100% Offline, Pure Stdlib).

Includes:
1. Obsidian / Notion / Logseq Direct-Vault Sync (Markdown + YAML frontmatter)
2. Optional Localhost REST API & Webhook Bridge (strictly bound to 127.0.0.1)
3. Safe Terminal & CLI Voice Command Mode (allowlisted, never auto-presses Enter)
4. Custom Community Plugin Loader (`plugins/*.py` with exception isolation)
"""

from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import threading
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from dictation_enhancers import format_selected_text_offline


# ── 1. Obsidian / Notion / Logseq Direct-Vault Sync ──────────────────────────

class VaultNoteSync:
    """Writes daily voice notes & meeting summaries directly into an Obsidian/Logseq vault."""

    def __init__(self, vault_dir: Optional[Path] = None, subfolder: str = "TinyASR Notes") -> None:
        self.vault_dir = Path(vault_dir) if vault_dir else None
        self.subfolder = subfolder

    def is_configured(self) -> bool:
        return self.vault_dir is not None and str(self.vault_dir).strip() != ""

    def save_daily_note(
        self,
        text: str,
        tags: tuple[str, ...] = ("tinyasr", "voice-note"),
        date: Optional[_dt.date] = None,
    ) -> Path:
        if not self.is_configured():
            raise ValueError("Vault directory is not configured.")
        assert self.vault_dir is not None
        target_dir = self.vault_dir / self.subfolder
        target_dir.mkdir(parents=True, exist_ok=True)
        day = date or _dt.date.today()
        note_path = target_dir / f"{day.isoformat()}.md"
        stamp = _dt.datetime.now().strftime("%H:%M")
        if not note_path.exists():
            tag_yaml = ", ".join(tags)
            frontmatter = f"---\ndate: {day.isoformat()}\ntags: [{tag_yaml}]\n---\n\n# Voice Notes — {day.isoformat()}\n\n"
            note_path.write_text(frontmatter, encoding="utf-8")
        with note_path.open("a", encoding="utf-8") as f:
            f.write(f"- **[{stamp}]** {(text or '').strip()}\n")
        return note_path


# ── 2. Safe Terminal & CLI Voice Command Mode ────────────────────────────────

_SAFE_CLI_COMMANDS: dict[str, str] = {
    "git status": "git status",
    "git diff": "git diff",
    "git pull": "git pull",
    "git log": "git log -n 10 --oneline",
    "git commit": 'git commit -m ""',
    "run tests": "pytest -q",
    "run pytest": "pytest -q",
    "list files": "ls -la",
    "check python version": "python --version",
    "docker ps": "docker ps",
}


@dataclass(frozen=True)
class CliCommandMatch:
    spoken: str
    command: str
    auto_enter: bool = False  # Always False so user confirms before executing!


def match_cli_voice_command(utterance: str) -> Optional[CliCommandMatch]:
    """Match safe allowlisted CLI voice commands without ever auto-executing."""
    key = " ".join((utterance or "").strip().rstrip(".!?।").lower().split())
    cmd = _SAFE_CLI_COMMANDS.get(key)
    if cmd is None:
        return None
    return CliCommandMatch(spoken=key, command=cmd, auto_enter=False)


# ── 3. Custom Plugin Loader (`plugins/*.py`) ─────────────────────────────────

class PluginManager:
    """Safely loads optional user Python plugins from `plugins/` with error isolation."""

    def __init__(self, plugins_dir: Path) -> None:
        self.plugins_dir = Path(plugins_dir)
        self._modules: list[tuple[str, Any]] = []

    def load_all(self) -> list[str]:
        self._modules = []
        if not self.plugins_dir.exists():
            return []
        loaded: list[str] = []
        for py_file in sorted(self.plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"tinyasr_plugin_{py_file.stem}", py_file)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    self._modules.append((py_file.stem, mod))
                    loaded.append(py_file.stem)
            except Exception:
                continue
        return loaded

    def apply_text_transforms(self, text: str, lang_code: str = "en") -> str:
        out = text
        for _name, mod in self._modules:
            fn = getattr(mod, "transform_text", None)
            if callable(fn):
                try:
                    res = fn(out, lang_code)
                    if isinstance(res, str):
                        out = res
                except Exception:
                    continue
        return out

    def notify_commit(self, text: str, lang_code: str = "en") -> None:
        for _name, mod in self._modules:
            fn = getattr(mod, "on_commit", None)
            if callable(fn):
                try:
                    fn(text, lang_code)
                except Exception:
                    continue


# ── 4. Optional Localhost REST API & Webhook Bridge (127.0.0.1 only) ─────────

def dispatch_local_webhook(url: str, payload: dict[str, Any], timeout_s: float = 1.5) -> bool:
    """POST a JSON dictation event strictly to a localhost webhook URL."""
    if not url or not (url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
        return False
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


class LocalBridgeServer:
    """Lightweight localhost-only HTTP bridge (`127.0.0.1`) for scripts & Stream Deck."""

    def __init__(
        self,
        port: int = 18765,
        stats_provider: Optional[Callable[[], dict[str, Any]]] = None,
    ) -> None:
        self.host = "127.0.0.1"
        self.port = int(port)
        self._stats_provider = stats_provider or (lambda: {"status": "ok"})
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.control: Optional[Callable[[str, str], bool]] = None

    def start(self) -> int:
        stats_cb = self._stats_provider
        bridge = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _origin(self) -> str:
                """The caller's origin if it is a browser extension, else an empty string."""
                o = self.headers.get("Origin") or ""
                return o if o.startswith(("chrome-extension://", "moz-extension://")) else ""

            def _allowed(self) -> bool:
                """Refuse websites. Extensions and local scripts (which send no Origin) may use the bridge."""
                host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
                if host not in ("127.0.0.1", "localhost") or (self.headers.get("Origin") and not self._origin()):
                    self._send_json(403, {"error": "forbidden"})
                    return False
                return True

            def _cors(self) -> None:
                if self._origin():
                    self.send_header("Access-Control-Allow-Origin", self._origin())
                    self.send_header("Vary", "Origin")

            def _send_json(self, code: int, obj: dict[str, Any]) -> None:
                body = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self._cors()
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self._cors()
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()

            def do_GET(self) -> None:
                if not self._allowed():
                    return
                if self.path == "/health":
                    self._send_json(200, {"status": "ok", "service": "tinyasr-local-bridge"})
                elif self.path == "/stats":
                    self._send_json(200, stats_cb())
                else:
                    self._send_json(404, {"error": "not_found"})

            def do_POST(self) -> None:
                if not self._allowed():
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if length > 262144:  # never cut a long selection short
                    self._send_json(413, {"error": "too_long"})
                    return
                raw = self.rfile.read(length)
                if self.path == "/control":
                    try:
                        data = json.loads(raw.decode("utf-8"))
                        ok = bridge.control is not None and bridge.control(str(data.get("action", "")), str(data.get("value", "")))
                    except Exception:
                        ok = False
                    self._send_json(200 if ok else 400, {"ok": bool(ok)})
                elif self.path == "/format":
                    try:
                        data = json.loads(raw.decode("utf-8"))
                        out = format_selected_text_offline(str(data.get("text", "")), str(data.get("command", "")))
                        self._send_json(200, {"text": out})
                    except Exception as exc:
                        self._send_json(400, {"error": str(exc)})
                else:
                    self._send_json(404, {"error": "not_found"})

        self._httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        actual_port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return actual_port

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
