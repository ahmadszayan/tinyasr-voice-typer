"""Example Plugin: Code Comment Wrapper.

Copy into `plugins/` to enable.
Spoken input:  "py comment retry timeout"  ->  "# TODO: retry timeout"
               "js comment handle null"    ->  "// TODO: handle null"
"""

from __future__ import annotations

import re

_PY_RE = re.compile(r"^py\s+comment\s+(.+)$", re.IGNORECASE)
_JS_RE = re.compile(r"^(?:js|ts|cpp)\s+comment\s+(.+)$", re.IGNORECASE)


def transform_text(text: str, lang_code: str = "en") -> str:
    raw = (text or "").strip()
    m_py = _PY_RE.match(raw)
    if m_py:
        return f"# TODO: {m_py.group(1).strip()}"
    m_js = _JS_RE.match(raw)
    if m_js:
        return f"// TODO: {m_js.group(1).strip()}"
    return text
