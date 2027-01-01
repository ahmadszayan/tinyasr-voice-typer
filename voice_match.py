"""Matches a spoken command to a known phrase, allowing for small recognition mistakes.

"Open calculators." still means "open calculator", but a normal sentence that only
contains a command ("I need to open calculator later") never matches.
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import webbrowser
from difflib import SequenceMatcher
from typing import Iterable, Optional

_PUNCT_RE = re.compile(r"[^\w\s\u0980-\u09FF]+|[।॥]", re.UNICODE)
_POLITE = {"please", "hey", "ok", "okay", "the", "a", "my", "প্লিজ", "প্লীজ", "একটু", "দয়া", "করে", "আমার", "পিসিতে", "পিসির", "কম্পিউটারে"}
_OPEN_EN = {"open", "launch", "start", "run"}
# Longest first, so "ওপেন করো" is removed before "করো" could be mistaken for a name.
_OPEN_BN = sorted(
    ("খোলো", "খুলো", "খোল", "খুল", "খোলেন", "খুলেন", "খুলুন", "খুলে দাও", "খুলে দেন", "খুলে দিন", "ওপেন করো", "ওপেন কর",
     "ওপেন করেন", "ওপেন করুন", "ওপেন", "চালু করো", "চালু কর", "চালু করেন", "চালু করুন",
     "রান করো", "রান কর", "রান করেন", "রান করুন", "চালাও", "চালান"),
    key=len, reverse=True)


def normalize(text: str) -> str:
    # Bangla letters with a dot can be stored in two ways; use one.
    text = (text or "").replace("\u09af\u09bc", "\u09df").replace("\u09a1\u09bc", "\u09dc").replace("\u09a2\u09bc", "\u09dd")
    return " ".join(_PUNCT_RE.sub(" ", text.lower()).split())


def _core(text: str) -> str:
    words = [w for w in normalize(text).split() if w not in _POLITE]
    return " ".join(words)


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _score(heard: str, phrase: str) -> float:
    if heard == phrase:
        return 1.0
    a, b = heard.split(), phrase.split()
    joined = _ratio("".join(a), "".join(b))
    if len(a) != len(b):  # "note pad" for "notepad"
        return joined if joined >= 0.96 else 0.0
    for x, y in zip(a, b):
        # Short words such as "up" and "all" carry the meaning, so they must be exact.
        if x != y and (min(len(x), len(y)) < 4 or _ratio(x, y) < 0.75):
            return 0.0
    return joined


def best_match(utterance: str, phrases: Iterable[str], threshold: float = 0.86) -> Optional[str]:
    """Return the phrase that was meant, or None when nothing is close or two are equally close."""
    exact = normalize(utterance)
    heard = _core(utterance)
    if not heard:
        return None
    scored = []
    for p in phrases:
        if normalize(p) == exact:
            return p
        scored.append((_score(heard, _core(p)), p))
    scored.sort(key=lambda s: -s[0])
    if not scored or scored[0][0] < threshold:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.03:
        return None
    return scored[0][1]


def spoken_open_target(utterance: str) -> Optional[str]:
    """'Open Chrome please' -> 'chrome', 'ক্রোম খুলে দাও' -> 'ক্রোম'. None for anything longer."""
    text = normalize(utterance)
    words = [w for w in text.split() if w not in _POLITE]
    if 2 <= len(words) <= 5 and words[0] in _OPEN_EN:
        return " ".join(words[1:])
    text = " ".join(words)
    for verb in _OPEN_BN:
        if text.endswith(" " + verb) and len(text.split()) <= 5:
            return text[: -len(verb)].strip()
        if verb.startswith("ওপেন") and text.startswith(verb + " ") and len(text.split()) <= 5:
            return text[len(verb):].strip()
    return None


# Bangla and everyday names for apps whose Start menu name differs.
_ALIASES = {
    "ক্রোম": "google chrome", "chrome": "google chrome", "গুগল ক্রোম": "google chrome", "এজ": "microsoft edge", "edge": "microsoft edge",
    "ফায়ারফক্স": "firefox", "ওয়ার্ড": "word", "এক্সেল": "excel", "পাওয়ারপয়েন্ট": "powerpoint", "সেটিংস": "settings", "সেটিং": "settings",
    "ক্যামেরা": "camera", "হোয়াটসঅ্যাপ": "whatsapp", "হোয়াটসঅ্যাপ": "whatsapp", "টেলিগ্রাম": "telegram", "ভিএস কোড": "visual studio code",
    "vs code": "visual studio code", "ফটোশপ": "photoshop", "ব্লেন্ডার": "blender", "ক্যালকুলেটর": "calculator", "নোটপ্যাড": "notepad",
    "ফাইল": "file explorer", "ফাইলস": "file explorer", "files": "file explorer", "explorer": "file explorer", "পেইন্ট": "paint",
    "টার্মিনাল": "terminal", "ইউটিউব": "youtube", "ফেসবুক": "facebook", "জিমেইল": "gmail", "গুগল": "google", "মেসেঞ্জার": "messenger",
    "কমান্ড প্রম্পট": "command prompt", "কমান্ড প্রম্প্ট": "command prompt", "cmd": "command prompt", "পাওয়ারশেল": "windows powershell",
    "powershell": "windows powershell", "টাস্ক ম্যানেজার": "task manager", "কন্ট্রোল প্যানেল": "control panel", "স্নিপিং টুল": "snipping tool",
    "চ্যাটজিপিটি": "chatgpt", "ক্লড": "claude", "গিটহাব": "github",
}
_SITES = {
    "youtube": "https://www.youtube.com", "facebook": "https://www.facebook.com", "gmail": "https://mail.google.com",
    "google": "https://www.google.com", "whatsapp": "https://web.whatsapp.com", "messenger": "https://www.messenger.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai", "github": "https://github.com", "linkedin": "https://www.linkedin.com",
}
_SITE_NAMES = {"youtube": "YouTube", "whatsapp": "WhatsApp", "chatgpt": "ChatGPT", "github": "GitHub", "linkedin": "LinkedIn"}
_SKIP_APPS = re.compile(r"uninstall|remove|readme|help|manual|documentation|website", re.IGNORECASE)


def open_installed_app(app_id: str) -> None:
    """Open an app from Windows' own app list by its id."""
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id], shell=False)


class AppLauncher:
    """Opens installed Windows apps and a few common sites by name. Only ever runs what Windows itself lists."""

    def __init__(self, apps: Optional[dict[str, str]] = None) -> None:
        self._apps: dict[str, str] = {}
        self._names: dict[str, str] = {}
        if apps is not None:
            self._set(apps)

    def _set(self, apps: dict[str, str]) -> None:
        kept = {n: i for n, i in apps.items() if n and i and not _SKIP_APPS.search(n)}
        self._names = {normalize(n): n for n in kept}
        self._apps = {normalize(n): i for n, i in kept.items()}

    def choices(self, typed: str, actions: Iterable[tuple[str, str]] = (), limit: int = 6) -> list[tuple[str, str, str]]:
        """Things a command can do, as (label, kind, target), best fit for what was typed first."""
        everything = [(self._names[n], "installed_app", i) for n, i in self._apps.items()]
        everything += [(_SITE_NAMES.get(n, n.title()), "open_url", u) for n, u in _SITES.items() if n not in self._apps]
        everything += [(label, "builtin", target) for target, label in actions]
        q = normalize(typed)
        if not q:
            first = ("google chrome", "command prompt", "file explorer", "settings", "youtube", "whatsapp")
            return sorted((c for c in everything if normalize(c[0]) in first), key=lambda c: first.index(normalize(c[0])))[:limit]
        alias = best_match(q, _ALIASES)
        q = normalize(_ALIASES[alias]) if alias else q

        def rank(label: str) -> float:
            n = normalize(label)
            if n == q:
                return 4
            if n.startswith(q):
                return 3
            if any(w.startswith(q) for w in n.split()):
                return 2
            if q in n:
                return 1
            close = _ratio(q, n)
            return close if close >= 0.75 else 0

        ranked = sorted(((rank(c[0]), c) for c in everything), key=lambda r: (-r[0], len(r[1][0])))
        return [c for r, c in ranked if r > 0][:limit]

    def load_in_background(self) -> None:
        if sys.platform == "win32":
            threading.Thread(target=self._load, daemon=True, name="StartApps").start()

    def _load(self) -> None:
        cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }"
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "replace")
            self._set(dict(line.split("\t", 1) for line in out.splitlines() if "\t" in line))
        except Exception:
            pass

    def find(self, utterance: str) -> Optional[tuple[str, str]]:
        """Return (name, app id or https address) for 'open <something known>'."""
        said = spoken_open_target(utterance)
        if not said:
            return None
        alias = best_match(said, _ALIASES)
        name = normalize(_ALIASES[alias]) if alias else said
        hit = best_match(name, self._apps)
        if hit is None and len(name) >= 4:
            # "word" for "Microsoft Word", but only when a single app fits.
            fits = [a for a in self._apps if a.startswith(name + " ") or a.endswith(" " + name)]
            hit = fits[0] if len(fits) == 1 else None
        if hit is not None:
            return hit, self._apps[hit]
        site = best_match(name, _SITES)
        return (site, _SITES[site]) if site else None

    def try_open(self, utterance: str) -> Optional[str]:
        found = self.find(utterance)
        if found is None:
            return None
        name, target = found
        if target.startswith("https://"):
            webbrowser.open(target)
        else:
            open_installed_app(target)
        return name
