"""Example Plugin: Quick Date Stamp (EN + BN).

Copy into `plugins/` to enable.
Spoken input: "আজকের তারিখ" or "insert today date" -> YYYY-MM-DD
"""

from __future__ import annotations

import datetime as _dt


def transform_text(text: str, lang_code: str = "en") -> str:
    low = (text or "").strip().rstrip(".!?।").lower()
    if low in ("আজকের তারিখ", "insert today date", "today date"):
        return _dt.date.today().isoformat()
    return text
