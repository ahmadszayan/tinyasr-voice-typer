"""Example Plugin: Markdown Table Formatter.

Copy into `plugins/` to enable.
Spoken input:  "table: Name, Role | Alice, Dev | Bob, QA"
Output:        Clean GitHub-flavored Markdown table.
"""

from __future__ import annotations


def transform_text(text: str, lang_code: str = "en") -> str:
    raw = (text or "").strip()
    if not raw.lower().startswith("table:"):
        return text
    body = raw[6:].strip()
    rows = [[c.strip() for c in r.split(",") if c.strip()] for r in body.split("|") if r.strip()]
    if len(rows) < 2:
        return text
    cols = max(len(r) for r in rows)
    norm = [r + [""] * (cols - len(r)) for r in rows]
    lines = [
        "| " + " | ".join(norm[0]) + " |",
        "| " + " | ".join("---" for _ in range(cols)) + " |",
    ]
    for r in norm[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)
