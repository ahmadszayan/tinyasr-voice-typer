"""Multi-User / Work-vs-Personal Workspace Profile Switcher (100% Local).

Isolates voice macros, pinned clipboard templates, and personal lexicon per
workspace profile (e.g. 'Personal', 'Work', or custom profiles) under
`user_data/profiles/<slug>/` so office and personal data never mix.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


DEFAULT_PROFILES = ("Personal", "Work")


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", (name or "").strip().lower()).strip("_")
    return slug or "personal"


@dataclass(frozen=True)
class WorkspaceProfile:
    name: str
    slug: str
    data_dir: Path


class WorkspaceProfileManager:
    """Manages isolated local profiles (Personal, Work, Custom) for 1-click switching."""

    def __init__(self, user_data_dir: Path) -> None:
        self.root_dir = Path(user_data_dir)
        self.profiles_dir = self.root_dir / "profiles"
        self.meta_path = self.profiles_dir / "profiles.json"
        self._names: list[str] = list(DEFAULT_PROFILES)
        self._active: str = "Personal"
        self._load()

    def _load(self) -> None:
        if self.meta_path.exists():
            try:
                raw = json.loads(self.meta_path.read_text(encoding="utf-8"))
                names = [str(n).strip() for n in raw.get("profiles", []) if str(n).strip()]
                if names:
                    self._names = names
                act = str(raw.get("active", self._names[0]))
                self._active = act if act in self._names else self._names[0]
            except Exception:
                pass
        self._ensure_dir(self._active)

    def _save(self) -> None:
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        payload = {"active": self._active, "profiles": self._names}
        self.meta_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def _ensure_dir(self, name: str) -> Path:
        d = self.profiles_dir / _slugify(name)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_profiles(self) -> list[WorkspaceProfile]:
        return [WorkspaceProfile(n, _slugify(n), self.profiles_dir / _slugify(n)) for n in self._names]

    def active_profile(self) -> WorkspaceProfile:
        return WorkspaceProfile(self._active, _slugify(self._active), self._ensure_dir(self._active))

    def create_profile(self, name: str) -> WorkspaceProfile:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("Profile name cannot be empty.")
        if clean not in self._names:
            self._names.append(clean)
        d = self._ensure_dir(clean)
        self._save()
        return WorkspaceProfile(clean, _slugify(clean), d)

    def switch_profile(self, name: str) -> WorkspaceProfile:
        clean = (name or "").strip()
        for n in self._names:
            if n.lower() == clean.lower():
                self._active = n
                d = self._ensure_dir(n)
                self._save()
                return WorkspaceProfile(n, _slugify(n), d)
        raise KeyError(f"Profile not found: {name}")
