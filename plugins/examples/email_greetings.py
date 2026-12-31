"""Example Plugin: Email Greetings Inserter.

Copy into `plugins/` to enable.
Spoken input:  "greet Sarah"  ->  "Hi Sarah,\n\nHope you're doing well."
"""

from __future__ import annotations

import re

_RE = re.compile(r"^greet\s+([A-Za-z\u0980-\u09FF]+)[.!?।]?$", re.IGNORECASE | re.UNICODE)


def transform_text(text: str, lang_code: str = "en") -> str:
    m = _RE.match((text or "").strip())
    if not m:
        return text
    name = m.group(1)
    if lang_code.startswith("bn"):
        return f"আসসালামু আলাইকুম {name},\n\nআশা করি ভালো আছেন।"
    return f"Hi {name},\n\nHope you're doing well."
