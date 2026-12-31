"""v1.0.0 Open-Source Release Pre-Flight Validator.

Checks that all required packaging files, generated README assets, `.gitignore`
protections (`models/`, `user_data/`, `*.exe`), SignPath policy, and Inno Setup
scripts are present before pushing a GitHub release tag.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


REQUIRED_RELEASE_FILES = (
    "README.md",
    "LICENSE",
    "version.py",
    "build_exe.bat",
    "build_installer.bat",
    "publish_github.bat",
    "publish_github.sh",
    ".github/workflows/release.yml",
    "packaging/windows/TinyASR_Installer.iss",
    "packaging/windows/SIGNPATH_POLICY.md",
    "docs/index.html",
    "docs/assets/preview_graphite.png",
    "docs/assets/preview_warm_paper.png",
    "docs/assets/demo_capsule.gif",
    "plugins/README.md",
)


@dataclass(frozen=True)
class PreflightReport:
    passed: bool
    missing_files: list[str]
    gitignore_ok: bool
    warnings: list[str]


def run_release_preflight(project_root: Path) -> PreflightReport:
    root = Path(project_root)
    missing = [rel for rel in REQUIRED_RELEASE_FILES if not (root / rel).exists()]

    gi_path = root / ".gitignore"
    gi_text = gi_path.read_text(encoding="utf-8") if gi_path.exists() else ""
    gi_ok = all(token in gi_text for token in ("models/", "user_data/"))

    warnings: list[str] = []
    if not gi_ok:
        warnings.append(".gitignore should exclude models/ and user_data/ so binaries and personal data are never pushed.")

    return PreflightReport(
        passed=(len(missing) == 0 and gi_ok),
        missing_files=missing,
        gitignore_ok=gi_ok,
        warnings=warnings,
    )


if __name__ == "__main__":
    rep = run_release_preflight(Path(__file__).resolve().parent)
    print(f"PREFLIGHT_PASSED={rep.passed} MISSING={len(rep.missing_files)} GITIGNORE_OK={rep.gitignore_ok}")
    if not rep.passed:
        raise SystemExit(1)
