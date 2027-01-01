"""Local Spelling Memory & Personal Lexicon (100% offline, stored in user_data/memory.json).

Features:
  - Learns exact and fuzzy spelling corrections across ALL languages.
  - Stores Personal Lexicon (your name, email, brand names, technical terms)
    so they are spelled accurately regardless of active speech language.
  - Automatically strips private Personal Lexicon items and email/phone PII
    before generating an opt-in community contribution payload.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Optional

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{7,}\d")


_BN = r"\w\u0980-\u09FF"
_BN_SUFFIX = r"(?:টি|টা|গুলো|গুলি|দের|রা|কে|তে|য়ের|য়ে|ের|ে|র|য়|ও|ই)?"


def whole_word_pattern(phrase: str) -> "re.Pattern[str]":
    """Match a saved word only as a whole word, never inside another one (গু must not change গুবলেট).

    A Bangla word may still carry a common ending: a rule for রহিম also covers রহিমের.
    """
    if phrase.isascii():
        return re.compile(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", re.IGNORECASE)
    return re.compile(rf"(?<![{_BN}])" + re.escape(phrase) + rf"(?={_BN_SUFFIX}(?![{_BN}]))", re.IGNORECASE)


@dataclass
class MemoryStore:
    path: Path
    corrections: dict[str, dict[str, Any]] = field(default_factory=dict)
    personal_lexicon: dict[str, str] = field(default_factory=dict)
    # personal_lexicon maps spoken alias/mishearing -> exact spelling (e.g. "my email" -> "you@mail.com", "রাফিন" -> "Rafin")

    def __post_init__(self) -> None:
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data.get("corrections"), dict):
                self.corrections = data["corrections"]
            if isinstance(data.get("personal_lexicon"), dict):
                self.personal_lexicon = data["personal_lexicon"]
        except Exception:
            pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "corrections": self.corrections,
            "personal_lexicon": self.personal_lexicon,
        }
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def teach_correction(self, wrong: str, right: str, lang: str = "any") -> None:
        w = wrong.strip()
        r = right.strip()
        if not w or not r or w == r:
            return
        key = w.lower()
        existing = self.corrections.get(key)
        hits = int(existing.get("hits", 0)) + 1 if isinstance(existing, dict) else 1
        self.corrections[key] = {
            "wrong": w,
            "right": r,
            "lang": lang,
            "hits": hits,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self.save()

    def remove_correction(self, wrong: str) -> None:
        self.corrections.pop(wrong.strip().lower(), None)
        self.save()

    def teach_personal_term(self, spoken_alias: str, exact_value: str) -> None:
        alias = spoken_alias.strip()
        val = exact_value.strip()
        if not alias or not val:
            return
        self.personal_lexicon[alias] = val
        self.save()

    def remove_personal_term(self, spoken_alias: str) -> None:
        self.personal_lexicon.pop(spoken_alias.strip(), None)
        self.save()

    def apply(self, text: str, lang_code: str = "en", fuzzy_threshold: float = 0.86) -> str:
        """Apply Personal Lexicon + Spelling Corrections (exact + fuzzy token match)."""
        if not text:
            return text
        out = text

        # 1. Personal Lexicon first (cross-language: works in ANY active speech model)
        lex_pairs = sorted(self.personal_lexicon.items(), key=lambda kv: len(kv[0]), reverse=True)
        for alias, exact in lex_pairs:
            pat = whole_word_pattern(alias)
            out = pat.sub(lambda _: exact, out)

        # 2. Exact phrase/word corrections (longest first)
        corr_items = sorted(self.corrections.values(), key=lambda d: len(str(d.get("wrong", ""))), reverse=True)
        for item in corr_items:
            c_lang = item.get("lang", "any")
            if c_lang not in ("any", lang_code):
                continue
            w = str(item.get("wrong", ""))
            r = str(item.get("right", ""))
            if not w or not r:
                continue
            pat = whole_word_pattern(w)
            out = pat.sub(lambda _: r, out)

        # 3. Lightweight fuzzy single-word correction for minor ASR misspellings
        single_word_rules = [
            item
            for item in corr_items
            if " " not in str(item.get("wrong", ""))
            and len(str(item.get("wrong", ""))) >= 4
            and item.get("lang", "any") in ("any", lang_code)
        ]
        if single_word_rules:
            tokens = re.split(r"(\s+)", out)
            for idx, tok in enumerate(tokens):
                clean_tok = tok.strip(".,!?;:।\"'()")
                if len(clean_tok) < 4 or not clean_tok.isascii():  # in Bangla a near match is usually another real word
                    continue
                low_tok = clean_tok.lower()
                best_right: Optional[str] = None
                best_score = fuzzy_threshold
                for item in single_word_rules:
                    w_low = str(item["wrong"]).lower()
                    if w_low == low_tok:
                        continue
                    score = SequenceMatcher(None, low_tok, w_low).ratio()
                    if score >= best_score:
                        best_score = score
                        best_right = str(item["right"])
                if best_right:
                    tokens[idx] = tok.replace(clean_tok, best_right, 1)
            out = "".join(tokens)

        return out

    def export_anonymized_community_payload(self) -> list[dict[str, str]]:
        """Export ONLY non-private general spelling corrections (auto-strips PII & personal lexicon)."""
        private_values = {v.lower() for v in self.personal_lexicon.values()}
        private_keys = {k.lower() for k in self.personal_lexicon.keys()}
        safe_items: list[dict[str, str]] = []
        for item in self.corrections.values():
            w = str(item.get("wrong", "")).strip()
            r = str(item.get("right", "")).strip()
            if not w or not r:
                continue
            # Strip personal lexicon terms, emails, and phone numbers
            if w.lower() in private_keys or r.lower() in private_values:
                continue
            if EMAIL_RE.search(w) or EMAIL_RE.search(r) or PHONE_RE.search(w) or PHONE_RE.search(r):
                continue
            safe_items.append({"wrong": w, "right": r, "lang": str(item.get("lang", "any"))})
        return safe_items
