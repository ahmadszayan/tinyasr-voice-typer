# Contributing to TinyASR Voice Typer

Contributions are welcome! Whether it's a bug fix, UI translation, new automation feature, or packaging improvement, we'd love your help.

## Development Setup

```bash
git clone https://github.com/<your-username>/tinyasr-voice-typer.git
cd tinyasr-voice-typer
setup.bat
```

## Running Tests

```bash
pip install pytest
pytest -v
```

## Guidelines
- Keep the app **100% offline-first** and lightweight (no cloud telemetry or heavy runtime frameworks).
- Preserve `WS_EX_NOACTIVATE` focus safety so clicking the floating capsule never steals cursor focus.
- Run `pytest -v` before opening a Pull Request.
- Keep UI translations in `app.py` (`STRINGS`) clean and idiomatic.
