"""Post-processing pipeline for dictated text:
  1. Voice Commands (new line, new paragraph, undo last)
  2. Context-Safe Filler-Word Cleaner (optional — removes hesitations without hurting meaning)
  3. Personal Lexicon & Spelling Memory (cross-language exact + fuzzy corrections)
  4. Custom Text Snippets & Word Corrections
  5. Quick Dictation Profiles (raw / chat / email / code)
  6. TinyPAR Auto-Paragraphing (optional for long dictations)
  7. 100% Free TinyASR-Only Selected-Text Voice Edit (zero API / zero LLM required)
  8. Optional Local LLM Polish via Ollama (100% offline, opt-in)
"""

from __future__ import annotations

from code_switch import format_code_switch_text
from dictation_enhancers import (
    apply_code_dictation,
    apply_voice_symbols,
    format_spoken_numbers_and_currency,
    mask_sensitive_words,
)

import json
import re
import urllib.request
from dataclasses import dataclass
from typing import Mapping, Optional

from memory_store import MemoryStore


@dataclass(frozen=True)
class ProcessedResult:
    text: str
    action: str = "type"  # "type" | "undo" | "noop"


UNDO_TRIGGERS = {
    "undo last",
    "delete last",
    "scratch that",
    "মুছে ফেলো",
    "শেষেরটা মুছো",
}

INLINE_COMMANDS: tuple[tuple[str, str], ...] = (
    ("new paragraph", "\n\n"),
    ("নতুন প্যারাগ্রাফ", "\n\n"),
    ("new line", "\n"),
    ("নতুন লাইন", "\n"),
)


def apply_voice_commands(text: str, enabled: bool = True) -> ProcessedResult:
    cleaned = text.strip()
    if not cleaned:
        return ProcessedResult("", "noop")
    if not enabled:
        return ProcessedResult(cleaned, "type")

    lowered = cleaned.lower().strip(" .!?,।")
    if lowered in UNDO_TRIGGERS:
        return ProcessedResult("", "undo")

    out = cleaned
    for trigger, replacement in INLINE_COMMANDS:
        pattern = re.compile(r"\s*\b" + re.escape(trigger) + r"\b\s*", re.IGNORECASE)
        out = pattern.sub(replacement, out)
    return ProcessedResult(out, "type")


# ---------------------------------------------------------------------------
# Context-Safe Filler-Word Cleaner (Zero False Positives on Real Meaning)
# ---------------------------------------------------------------------------

# Pure hesitation sounds — safe to remove anywhere as standalone tokens
_PURE_EN_FILLERS = re.compile(r"(?<!\w)(?:uh+|um+|umm+|erm+|hmm+)(?!\w)[,]*\s*", re.IGNORECASE)
_PURE_BN_FILLERS = re.compile(r"(?:^|(?<=\s))(?:হুম+|হুঁ+|উম+|আহ+)(?=\s|$|[,।!?])[,]*\s*")

# Context-sensitive fillers: ONLY stripped when unmistakably used as a hesitation
# (at start followed by comma/pause, surrounded by commas, or repeated twice),
# so real sentences like "এটার মানে কী?", "আমি আর কি করব?", or "I like this" stay 100% intact!
_CTX_BN_START_COMMA = re.compile(r"^(?:মানে|ইয়া|ইয়ে|আর কি|আসলে)\s*,\s*")
_CTX_BN_COMMA_WRAPPED = re.compile(r",\s*(?:মানে|ইয়া|ইয়ে|আর কি|আসলে)\s*,")
_CTX_BN_REPEATED = re.compile(r"(?:^|(?<=\s))(মানে|ইয়া|ইয়ে)\s+\1(?=\s|$|[,।])")
_CTX_BN_TRAIL_HESITATION = re.compile(r",\s*(?:আর কি|ইয়া|ইয়ে)\s*([।!?]?)$")

_CTX_EN_START_COMMA = re.compile(r"^(?:like|you know|basically|literally)\s*,\s*", re.IGNORECASE)
_CTX_EN_COMMA_WRAPPED = re.compile(r",\s*(?:like|you know|i mean)\s*,", re.IGNORECASE)


def clean_filler_words(text: str, lang_code: str = "en", enabled: bool = True) -> str:
    """Remove spoken hesitation fillers while strictly preserving meaningful words."""
    if not enabled or not text:
        return text

    out = text
    # 1. Always safe pure hesitation sounds
    out = _PURE_EN_FILLERS.sub("", out)
    out = _PURE_BN_FILLERS.sub("", out)

    # 2. Context-guarded Bengali & English discourse fillers
    for _ in range(2):
        out = _CTX_BN_START_COMMA.sub("", out)
        out = _CTX_EN_START_COMMA.sub("", out)
    out = _CTX_BN_COMMA_WRAPPED.sub(",", out)
    out = _CTX_EN_COMMA_WRAPPED.sub(",", out)
    out = _CTX_BN_REPEATED.sub("", out)
    out = _CTX_BN_TRAIL_HESITATION.sub(r"\1", out)

    # Normalize stray punctuation / double spaces left after stripping
    out = re.sub(r"^[,;\s]+", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    return out


# ---------------------------------------------------------------------------
# Snippets & Smart Auto-Formatting
# ---------------------------------------------------------------------------

def apply_snippets(text: str, snippets: Mapping[str, str]) -> str:
    if not text or not snippets:
        return text
    out = text
    pairs = sorted(
        ((str(k).strip(), str(v)) for k, v in snippets.items() if str(k).strip()),
        key=lambda kv: len(kv[0]),
        reverse=True,
    )
    for trigger, replacement in pairs:
        if trigger.isascii():
            pat = re.compile(r"(?<!\w)" + re.escape(trigger) + r"(?!\w)", re.IGNORECASE)
        else:
            pat = re.compile(re.escape(trigger), re.IGNORECASE)
        out = pat.sub(lambda _: replacement, out)
    return out


def smart_auto_format(text: str, lang_code: str = "en", enabled: bool = True) -> str:
    if not enabled or not text:
        return text
    lines = text.split("\n")
    formatted_lines: list[str] = []
    for line in lines:
        s = re.sub(r"[ \t]{2,}", " ", line).strip()
        s = re.sub(r"\s+([,.!?;:।])", r"\1", s)
        if s and s[0].isascii() and s[0].isalpha():
            s = s[0].upper() + s[1:]
        s = re.sub(r"([.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
        formatted_lines.append(s)
    return "\n".join(formatted_lines)


# ---------------------------------------------------------------------------
# TinyPAR Auto-Paragraphing (Long Dictation Segmentation)
# ---------------------------------------------------------------------------

_PARAGRAPH_TRANSITIONS = re.compile(
    r"^(?:However|Also|Next|Finally|Meanwhile|In addition|On the other hand|তাছাড়া|এছাড়াও|অন্যদিকে|সবশেষে|তবে)\b",
    re.IGNORECASE,
)


def apply_tinypar_paragraphs(text: str, enabled: bool = False, max_sentences_per_para: int = 3) -> str:
    """Group long multi-sentence dictation into clean paragraphs (TinyPAR-compatible)."""
    if not enabled or not text or "\n\n" in text:
        return text

    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s.strip()]
    if len(sentences) <= max_sentences_per_para:
        return text

    paragraphs: list[str] = []
    current: list[str] = []
    for sent in sentences:
        if current and (len(current) >= max_sentences_per_para or _PARAGRAPH_TRANSITIONS.match(sent)):
            paragraphs.append(" ".join(current))
            current = [sent]
        else:
            current.append(sent)
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


# ---------------------------------------------------------------------------
# Quick Dictation Profiles (raw / chat / email / code)
# ---------------------------------------------------------------------------

def _to_camel_case(phrase: str) -> str:
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", phrase.strip()) if w]
    if not words:
        return phrase
    return words[0].lower() + "".join(w.capitalize() for w in words[1:])


def _to_snake_case(phrase: str) -> str:
    words = [w.lower() for w in re.split(r"[^a-zA-Z0-9]+", phrase.strip()) if w]
    return "_".join(words) if words else phrase


def apply_dictation_profile(text: str, profile: str = "chat", lang_code: str = "en") -> str:
    """Shape dictated output for Raw, Chat, Email, or Code contexts."""
    if not text:
        return text
    prof = (profile or "chat").lower()

    if prof == "raw":
        return text

    if prof == "code":
        out = text
        out = re.sub(
            r"\bcamel\s+case\s+([a-zA-Z0-9 ]{2,40})",
            lambda m: _to_camel_case(m.group(1)),
            out,
            flags=re.IGNORECASE,
        )
        out = re.sub(
            r"\bsnake\s+case\s+([a-zA-Z0-9 ]{2,40})",
            lambda m: _to_snake_case(m.group(1)),
            out,
            flags=re.IGNORECASE,
        )
        code_tokens = (
            (r"\bfat arrow\b|\barrow function\b", "=>"),
            (r"\bopen paren\b", "("),
            (r"\bclose paren\b", ")"),
            (r"\bopen bracket\b", "["),
            (r"\bclose bracket\b", "]"),
            (r"\bopen brace\b", "{"),
            (r"\bclose brace\b", "}"),
            (r"\bsemicolon\b", ";"),
        )
        for pat, sym in code_tokens:
            out = re.sub(pat, sym, out, flags=re.IGNORECASE)
        return re.sub(r"[ \t]{2,}", " ", out).strip()

    if prof == "email":
        out = smart_auto_format(text, lang_code=lang_code, enabled=True)
        out = apply_tinypar_paragraphs(out, enabled=True, max_sentences_per_para=3)
        if out and out[-1] not in ".!?।":
            out += "।" if lang_code == "bn" else "."
        return out

    # Default 'chat': keep short 1-line messages crisp without forcing a stiff trailing period
    return text


# ---------------------------------------------------------------------------
# 100% Free TinyASR-Only Selected-Text Voice Edit (Zero API / Zero LLM Needed)
# ---------------------------------------------------------------------------

def apply_selected_text_voice_edit(
    selected_text: str,
    spoken_instruction: str,
    *,
    lang_code: str = "en",
    memory: Optional[MemoryStore] = None,
) -> tuple[str, str]:
    """Edit currently selected text using 100% offline deterministic rules powered by TinyASR.

    Returns `(new_text, action_label)`. Requires NO API key and NO external LLM.
    """
    cmd = spoken_instruction.strip()
    low = cmd.lower().strip(" .!?,।")

    if not selected_text:
        return cmd, "inserted"

    # 1. Replace selected text directly with newly spoken text
    for prefix in ("replace with ", "change to ", "মুছে লেখো ", "বদলে লেখো "):
        if low.startswith(prefix):
            replacement = cmd[len(prefix) :].strip()
            return replacement, "replaced"

    # 2. Case transformations
    if low in ("uppercase", "all caps", "make uppercase", "বড় হাতের করো", "বড় হাতের করো"):
        return selected_text.upper(), "uppercase"
    if low in ("lowercase", "make lowercase", "ছোট হাতের করো"):
        return selected_text.lower(), "lowercase"
    if low in ("title case", "capitalize words", "টাইটেল কেস"):
        return selected_text.title(), "title_case"

    # 3. Bullet list formatting
    if low in ("bullet list", "make bullets", "বুলেট করো", "তালিকা করো"):
        parts = [p.strip() for p in re.split(r"[\n]+|(?<=[.!?।])\s+", selected_text.strip()) if p.strip()]
        return "\n".join(f"- {p}" for p in parts), "bullet_list"

    # 4. Offline Spelling & Formatting Fix (uses Personal Lexicon + Memory + Smart Format)
    if low in ("fix spelling", "fix formatting", "clean up", "বানান ঠিক করো", "পরিষ্কার করো"):
        fixed = selected_text
        if memory is not None:
            fixed = memory.apply(fixed, lang_code=lang_code)
        fixed = smart_auto_format(fixed, lang_code=lang_code, enabled=True)
        return fixed, "spelling_fixed"

    # 5. Remove extra spaces / join lines
    if low in ("remove extra spaces", "single line", "এক লাইনে করো"):
        return re.sub(r"\s+", " ", selected_text).strip(), "cleaned_spaces"

    # Default: replace selection with the newly dictated speech
    return cmd, "replaced"


# ---------------------------------------------------------------------------
# Optional Local LLM Polish (Ollama — 100% offline, opt-in)
# ---------------------------------------------------------------------------

def polish_with_ollama(
    text: str,
    lang_code: str,
    url: str = "http://127.0.0.1:11434",
    model: str = "llama3.2:1b",
    timeout_s: float = 3.5,
) -> str:
    if not text.strip():
        return text
    endpoint = url.rstrip("/") + "/api/generate"
    prompt = (
        f"Fix punctuation, spacing, and obvious speech-recognition typos in the following {lang_code} "
        "dictation. Keep the exact same language and meaning. Return ONLY the corrected text with no quotes "
        f"or commentary.\n\n{text}"
    )
    payload = json.dumps(
        {"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0.1}}
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            polished = str(data.get("response", "")).strip()
            return polished if polished else text
    except Exception:
        return text


def process_dictated_text(
    raw_text: str,
    *,
    lang_code: str = "en",
    voice_commands: bool = True,
    filler_cleaner: bool = False,
    memory: Optional[MemoryStore] = None,
    snippets: Optional[Mapping[str, str]] = None,
    smart_format: bool = True,
    profile: str = "chat",
    tinypar_enabled: bool = False,
    number_formatting: bool = True,
    voice_symbols: bool = False,
    profanity_masking: bool = False,
    ollama_enabled: bool = False,
    ollama_url: str = "http://127.0.0.1:11434",
    ollama_model: str = "llama3.2:1b",
) -> ProcessedResult:
    if profile == "raw":
        return ProcessedResult(raw_text.strip(), "type" if raw_text.strip() else "noop")

    res = apply_voice_commands(raw_text, enabled=voice_commands)
    if res.action != "type":
        return res
    text = res.text
    if filler_cleaner:
        text = clean_filler_words(text, lang_code=lang_code, enabled=True)
    if memory is not None:
        text = memory.apply(text, lang_code=lang_code)
    text = apply_snippets(text, snippets or {})
    text = smart_auto_format(text, lang_code=lang_code, enabled=smart_format)
    if smart_format:
        text = format_code_switch_text(text, lang_code=lang_code)
    if number_formatting:
        text = format_spoken_numbers_and_currency(text, enabled=True)
    if profile == 'code':
        text = apply_code_dictation(text, enabled=True)
    if voice_symbols:
        text = apply_voice_symbols(text, enabled=True)
    if profanity_masking:
        text = mask_sensitive_words(text, enabled=True)
    text = apply_dictation_profile(text, profile=profile, lang_code=lang_code)
    if tinypar_enabled:
        text = apply_tinypar_paragraphs(text, enabled=True)
    if ollama_enabled and text.strip():
        text = polish_with_ollama(text, lang_code=lang_code, url=ollama_url, model=ollama_model)
    return ProcessedResult(text, "type" if text else "noop")
