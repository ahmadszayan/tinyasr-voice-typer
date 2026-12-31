"""Offline Dictation Enhancers (Zero Extra AI / Zero Extra Packages).

Includes:
1. Spoken Number & Currency Formatter (EN + BN: 'পাঁচ হাজার টাকা' -> '৫,০০০ টাকা', 'five hundred dollars' -> '$500')
2. Code-Dictation Developer Mode (arrow function, if else, try catch, camelCase, snake_case, kebab-case)
3. Optional Voice Symbol / Chat Shortcuts (opt-in toggle, never in UI chrome)
4. Long-Form Sliding Rolling-Dictation Buffer (auto-commits sentences so RAM stays flat)
5. Optional Profanity / Sensitive Word Masking ('***')
6. Offline Quick Selected-Text Formatter (UPPERCASE, Title Case, bullet list, numbered list)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable


# ── 1. Spoken Number & Currency Formatter (EN + BN) ──────────────────────────

_EN_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_EN_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_EN_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000}

_BN_UNITS = {
    "শূন্য": 0, "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5,
    "ছয়": 6, "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "নয়": 9, "দশ": 10,
    "বিশ": 20, "ত্রিশ": 30, "চল্লিশ": 40, "পঞ্চাশ": 50, "ষাট": 60,
    "সত্তর": 70, "আশি": 80, "নব্বই": 90,
}
_BN_SCALES = {"শো": 100, "শত": 100, "হাজার": 1000, "লাখ": 100_000, "লক্ষ": 100_000, "কোটি": 10_000_000}
_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def _parse_en_number(words: list[str]) -> int | None:
    if not words:
        return None
    total = 0
    current = 0
    matched = False
    for w in words:
        lw = w.lower()
        if lw == "and":
            continue
        if lw in _EN_UNITS:
            current += _EN_UNITS[lw]
            matched = True
        elif lw in _EN_TENS:
            current += _EN_TENS[lw]
            matched = True
        elif lw == "hundred":
            current = (current or 1) * 100
            matched = True
        elif lw in ("thousand", "million"):
            total += (current or 1) * _EN_SCALES[lw]
            current = 0
            matched = True
        else:
            return None
    return (total + current) if matched else None


def _parse_bn_number(words: list[str]) -> int | None:
    if not words:
        return None
    total = 0
    current = 0
    matched = False
    for w in words:
        if w in _BN_UNITS:
            current += _BN_UNITS[w]
            matched = True
        elif w in ("শো", "শত"):
            current = (current or 1) * 100
            matched = True
        elif w in _BN_SCALES:
            total += (current or 1) * _BN_SCALES[w]
            current = 0
            matched = True
        else:
            return None
    return (total + current) if matched else None


_EN_NUM_WORD = "|".join(list(_EN_UNITS) + list(_EN_TENS) + list(_EN_SCALES) + ["and"])
_EN_CURRENCY_RE = re.compile(
    rf"\b((?:(?:{_EN_NUM_WORD})\s+)+)(dollars?|usd|taka|bdt)\b",
    re.IGNORECASE,
)

_BN_NUM_WORD = "|".join(list(_BN_UNITS) + list(_BN_SCALES))
_BN_CURRENCY_RE = re.compile(
    rf"((?:(?:{_BN_NUM_WORD})\s+)+)(টাকা|ডলার)",
    re.UNICODE,
)


def format_spoken_numbers_and_currency(text: str, enabled: bool = True) -> str:
    """Convert spoken EN/BN currency & number phrases into clean formatted digits."""
    if not enabled or not text:
        return text

    def _repl_en(m: re.Match) -> str:
        words = m.group(1).strip().split()
        unit = m.group(2).lower()
        val = _parse_en_number(words)
        if val is None:
            return m.group(0)
        formatted = f"{val:,}"
        if unit.startswith("dollar") or unit == "usd":
            return f"${formatted}"
        return f"৳{formatted}"

    def _repl_bn(m: re.Match) -> str:
        words = m.group(1).strip().split()
        unit = m.group(2)
        val = _parse_bn_number(words)
        if val is None:
            return m.group(0)
        bn_num = f"{val:,}".translate(_BN_DIGITS)
        return f"{bn_num} {unit}"

    out = _EN_CURRENCY_RE.sub(_repl_en, text)
    out = _BN_CURRENCY_RE.sub(_repl_bn, out)
    return out


# ── 2. Code-Dictation Developer Mode ─────────────────────────────────────────

_CODE_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\barrow function\b", re.I), "() => {}"),
    (re.compile(r"\bif else\b", re.I), "if () {\n    \n} else {\n    \n}"),
    (re.compile(r"\btry catch\b", re.I), "try {\n    \n} catch (e) {\n    \n}"),
    (re.compile(r"\bbracket open\b", re.I), "["),
    (re.compile(r"\bbracket close\b", re.I), "]"),
    (re.compile(r"\bcurly open\b", re.I), "{"),
    (re.compile(r"\bcurly close\b", re.I), "}"),
    (re.compile(r"\bparen open\b", re.I), "("),
    (re.compile(r"\bparen close\b", re.I), ")"),
    (re.compile(r"\bnot equals\b", re.I), "!="),
    (re.compile(r"\bstrict equals\b", re.I), "==="),
    (re.compile(r"\bdouble equals\b", re.I), "=="),
    (re.compile(r"\bfat arrow\b", re.I), "=>"),
)

_CASE_CMD_RE = re.compile(
    r"\b(camel case|snake case|kebab case|pascal case)\s+([a-zA-Z0-9]+(?:\s+[a-zA-Z0-9]+){0,4})",
    re.IGNORECASE,
)


def apply_code_dictation(text: str, enabled: bool = True) -> str:
    """Convert spoken developer constructs and identifier casing commands into code."""
    if not enabled or not text:
        return text

    def _repl_case(m: re.Match) -> str:
        style = m.group(1).lower()
        parts = [w for w in m.group(2).strip().split() if w]
        if not parts:
            return m.group(0)
        if style == "camel case":
            return parts[0].lower() + "".join(p.capitalize() for p in parts[1:])
        if style == "pascal case":
            return "".join(p.capitalize() for p in parts)
        if style == "snake case":
            return "_".join(p.lower() for p in parts)
        if style == "kebab case":
            return "-".join(p.lower() for p in parts)
        return m.group(0)

    out = _CASE_CMD_RE.sub(_repl_case, text)
    for pat, repl in _CODE_PATTERNS:
        out = pat.sub(repl, out)
    return out


# ── 3. Optional Voice Symbol / Chat Shortcuts ────────────────────────────────

_VOICE_SYMBOLS: dict[str, str] = {
    "smile emoji": "😊",
    "thumbs up": "👍",
    "heart emoji": "❤️",
    "fire emoji": "🔥",
    "laugh emoji": "😂",
    "check mark": "✓",
    "cross mark": "✗",
    "arrow right": "→",
    "arrow left": "←",
    "bullet point": "•",
    "copyright symbol": "©",
    "degree symbol": "°",
}
_SYMBOL_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(_VOICE_SYMBOLS, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def apply_voice_symbols(text: str, enabled: bool = False) -> str:
    """Replace spoken symbol/emoji shortcuts when explicitly enabled by the user."""
    if not enabled or not text:
        return text
    return _SYMBOL_RE.sub(lambda m: _VOICE_SYMBOLS[m.group(1).lower()], text)


# ── 4. Long-Form Sliding Rolling-Dictation Buffer ────────────────────────────

class RollingDictationBuffer:
    """Commits completed sentences during 5-10+ minute continuous dictation to keep RAM flat."""

    def __init__(self, max_pending_words: int = 28) -> None:
        self.max_pending_words = max(8, int(max_pending_words))
        self._pending = ""

    def push_chunk(self, text: str) -> list[str]:
        """Add new decoded text and return any ready-to-commit sentences."""
        chunk = (text or "").strip()
        if not chunk:
            return []
        self._pending = f"{self._pending} {chunk}".strip() if self._pending else chunk
        committed: list[str] = []

        # Commit complete sentences ending in . ! ? or Bengali ।
        parts = re.split(r"(?<=[.!?।])\s+", self._pending)
        if len(parts) > 1:
            for sent in parts[:-1]:
                if sent.strip():
                    committed.append(sent.strip())
            self._pending = parts[-1].strip()

        # Also flush if pending exceeds max_pending_words (long run-on speech)
        words = self._pending.split()
        if len(words) >= self.max_pending_words:
            cut = self.max_pending_words - 4
            committed.append(" ".join(words[:cut]))
            self._pending = " ".join(words[cut:])

        return committed

    def flush(self) -> str:
        rem = self._pending.strip()
        self._pending = ""
        return rem


# ── 5. Optional Profanity / Sensitive Word Masking ───────────────────────────

DEFAULT_SENSITIVE_WORDS = ("damn", "hell", "crap", "idiot", "stupid")


def mask_sensitive_words(
    text: str,
    enabled: bool = False,
    custom_words: Iterable[str] = (),
    mask: str = "***",
) -> str:
    """Mask configured sensitive or profane words with '***'."""
    if not enabled or not text:
        return text
    words = [w.strip() for w in (*DEFAULT_SENSITIVE_WORDS, *custom_words) if w and w.strip()]
    if not words:
        return text
    pat = re.compile(r"\b(?:" + "|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True)) + r")\b", re.IGNORECASE | re.UNICODE)
    return pat.sub(mask, text)


# ── 6. Offline Quick Selected-Text Formatter ─────────────────────────────────

def format_selected_text_offline(text: str, command: str) -> str:
    """Apply instant 100% offline text transformations to selected clipboard text."""
    raw = text or ""
    cmd = (command or "").strip().lower()
    if cmd in ("uppercase", "upper", "all caps"):
        return raw.upper()
    if cmd in ("lowercase", "lower"):
        return raw.lower()
    if cmd in ("title case", "title"):
        return raw.title()
    if cmd in ("trim", "trim spaces", "clean spaces"):
        return re.sub(r"[ \t]+", " ", raw).strip()
    if cmd in ("bullet list", "bullets"):
        lines = [ln.strip().lstrip("-*• ") for ln in re.split(r"[\n\r]+|(?<=[.!?।])\s+", raw) if ln.strip()]
        return "\n".join(f"- {ln}" for ln in lines)
    if cmd in ("numbered list", "numbers"):
        lines = [ln.strip().lstrip("-*•0123456789.) ") for ln in re.split(r"[\n\r]+|(?<=[.!?।])\s+", raw) if ln.strip()]
        return "\n".join(f"{i}. {ln}" for i, ln in enumerate(lines, 1))
    return raw
