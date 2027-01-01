"""Banglish / Bengali-English Code-Switch Smart Punctuation & Tech Casing.

Improves mixed Bengali + English dictation (e.g., "আজকে github-এ python api
আপডেট করেছি") by normalizing common technical terms/brands while preserving
Bengali sentence-ending dari (`।`) vs English period (`.`) based on script balance.
"""

from __future__ import annotations

import re


_TECH_CANONICAL: dict[str, str] = {
    "github": "GitHub",
    "gitlab": "GitLab",
    "vscode": "VS Code",
    "vs code": "VS Code",
    "python": "Python",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "react": "React",
    "nextjs": "Next.js",
    "nodejs": "Node.js",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "linux": "Linux",
    "windows": "Windows",
    "macos": "macOS",
    "whatsapp": "WhatsApp",
    "youtube": "YouTube",
    "google": "Google",
    "gmail": "Gmail",
    "excel": "Excel",
    "powerpoint": "PowerPoint",
    "api": "API",
    "sql": "SQL",
    "json": "JSON",
    "html": "HTML",
    "css": "CSS",
    "csv": "CSV",
    "pdf": "PDF",
    "url": "URL",
    "http": "HTTP",
    "https": "HTTPS",
    "cpu": "CPU",
    "gpu": "GPU",
    "ram": "RAM",
    "ssd": "SSD",
    "usb": "USB",
    "wifi": "Wi-Fi",
    "wi-fi": "Wi-Fi",
    "ai": "AI",
    "ui": "UI",
    "ux": "UX",
    "cli": "CLI",
    "sdk": "SDK",
    "ssh": "SSH",
    "vpn": "VPN",
    "tinyasr": "TinyASR",
}

# Sort longest first so multi-word phrases like "vs code" match before single tokens
_TECH_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(k) for k in sorted(_TECH_CANONICAL, key=len, reverse=True)) + r")(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_BN_CHAR_RE = re.compile(r"[\u0980-\u09FF]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")


def format_code_switch_text(text: str, lang_code: str = "bn") -> str:
    """Apply canonical tech capitalization and script-aware ending punctuation."""
    raw = (text or "").strip()
    if not raw:
        return raw

    # Normalize technical terms & brands cleanly even when attached to Bengali suffixes (e.g. github-এ)
    out = _TECH_PATTERN.sub(lambda m: _TECH_CANONICAL[m.group(1).lower()], raw)

    # The engine can end a Bengali sentence with both marks ("।."); keep a single dari.
    out = re.sub(r"।(?:\s*[।.])+", "।", out)

    bn_count = len(_BN_CHAR_RE.findall(out))
    en_count = len(_LATIN_CHAR_RE.findall(out))

    # Fix trailing punctuation for mixed Bengali-English sentences
    if bn_count > 0 and bn_count >= en_count:
        # Bengali-dominant sentence: convert trailing ASCII period (not part of acronym/decimal) to dari `।`
        if out.endswith(".") and not out.endswith("...") and not re.search(r"[A-Za-z0-9]\.$", out):
            out = out[:-1] + "।"
        elif out.endswith(".") and not out.endswith("...") and bn_count >= 4:
            # e.g. "আজকে নতুন API আপডেট করেছি." -> replace trailing "." with "।"
            out = out[:-1] + "।"
    elif en_count > 0 and bn_count == 0 and lang_code == "en":
        if out.endswith("।"):
            out = out[:-1] + "."

    return out
