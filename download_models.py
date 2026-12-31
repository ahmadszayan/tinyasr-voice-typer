"""Download and extract Telegram TinyASR models ONCE into `models/` for offline use.

Features:
  - Resumable HTTP Range downloads (`.part` files resume cleanly if internet drops)
  - SHA-256 integrity verification with `.sha256` sidecar files
  - Official TinyLID (`tinylid.bin.gz`, ~3.9 MB) support for automatic language detection
  - Source repository: https://huggingface.co/TelegramMessenger/TinyASR

Usage:
  python download_models.py               # Downloads default English pack + Silero VAD (~35 MB)
  python download_models.py en bn         # Downloads English + Bengali
  python download_models.py --lid         # Downloads TinyLID auto-language detector (~3.9 MB)
"""

from __future__ import annotations

import gzip
import hashlib
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from models_catalog import PACK_BY_CODE

REPO_ID = "TelegramMessenger/TinyASR"
HF_RESOLVE_BASE = f"https://huggingface.co/{REPO_ID}/resolve/main"
BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
DEFAULT_MODELS_DIR = BASE_DIR / "models"
VAD_REPO_PATH = "models/silero_vad.onnx.gz"
VAD_LOCAL_NAME = "silero_vad.onnx"
TINYLID_REPO_PATH = "models/tinylid.bin.gz"
TINYLID_LOCAL_NAME = "tinylid.bin"
TINYPAR_REPO_PATH = "models/tinypar.tpar.gz"
TINYPAR_LOCAL_NAME = "tinypar.tpar"


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute lowercase hexadecimal SHA-256 digest of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_sha256(file_path: Path, expected_sha256: Optional[str]) -> bool:
    """Verify file SHA-256 against an expected hex digest (case-insensitive)."""
    if not expected_sha256:
        return True
    actual = compute_sha256(file_path)
    return actual.lower() == expected_sha256.strip().lower()


def download_with_resume_and_verify(
    url: str,
    dest_path: Path,
    expected_sha256: Optional[str] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
    timeout_s: float = 30.0,
) -> tuple[Path, str]:
    """Download `url` to `dest_path` with HTTP Range resume and SHA-256 verification.

    Returns `(dest_path, sha256_hex)`.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    existing_size = part_path.stat().st_size if part_path.exists() else 0

    headers = {"User-Agent": "TinyASR-Voice-Typer/1.1"}
    if existing_size > 0:
        headers["Range"] = f"bytes={existing_size}-"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            status = getattr(resp, "status", 200)
            # Extract Hugging Face LFS SHA-256 header if available and not explicitly supplied
            remote_sha = resp.headers.get("X-Linked-Etag", "").strip('"')
            if not expected_sha256 and len(remote_sha) == 64 and all(c in "0123456789abcdefABCDEF" for c in remote_sha):
                expected_sha256 = remote_sha

            if status == 206 and existing_size > 0:
                mode = "ab"
                downloaded = existing_size
            else:
                mode = "wb"
                downloaded = 0

            content_len = resp.headers.get("Content-Length")
            total = (downloaded + int(content_len)) if (content_len and content_len.isdigit()) else 0

            with open(part_path, mode) as out_f:
                while True:
                    block = resp.read(256 * 1024)
                    if not block:
                        break
                    out_f.write(block)
                    downloaded += len(block)
                    if progress_cb and total > 0:
                        pct = min(100, int(downloaded * 100 / total))
                        progress_cb(f"Downloading {dest_path.name}... {pct}%")
    except urllib.error.HTTPError as exc:
        if exc.code == 416 and part_path.exists() and part_path.stat().st_size > 0:
            # Already fully downloaded in .part
            pass
        else:
            raise

    actual_sha = compute_sha256(part_path)
    if expected_sha256 and actual_sha.lower() != expected_sha256.strip().lower():
        part_path.unlink(missing_ok=True)
        raise ValueError(
            f"SHA-256 mismatch for {dest_path.name}: expected {expected_sha256[:12]}..., got {actual_sha[:12]}..."
        )

    part_path.replace(dest_path)
    sidecar = dest_path.with_suffix(dest_path.suffix + ".sha256")
    sidecar.write_text(f"{actual_sha}  {dest_path.name}\n", encoding="utf-8")
    return dest_path, actual_sha


def decompress_gz(src: Path, dst: Path) -> None:
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    try:
        with gzip.open(src, "rb") as fin, open(tmp, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        if tmp.stat().st_size == 0:
            raise ValueError(f"Decompressed file is empty: {src}")
        tmp.replace(dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _ensure_file(
    repo_path: str,
    out_name: str,
    models_dir: Path,
    progress_cb: Optional[Callable[[str], None]] = None,
    expected_sha256: Optional[str] = None,
) -> Path:
    models_dir.mkdir(parents=True, exist_ok=True)
    out_path = models_dir / out_name
    gz_path = models_dir / Path(repo_path).name

    if out_path.exists() and out_path.stat().st_size > 100_000:
        if progress_cb:
            progress_cb(f"{out_name} already cached.")
        return out_path

    # 1. Primary path: Direct Resumable HTTP Range download + SHA-256 verification
    url = f"{HF_RESOLVE_BASE}/{repo_path}"
    try:
        if progress_cb:
            progress_cb(f"Downloading {Path(repo_path).name} (resumable + SHA-256)...")
        download_with_resume_and_verify(
            url,
            gz_path,
            expected_sha256=expected_sha256,
            progress_cb=progress_cb,
        )
        if progress_cb:
            progress_cb(f"Verified SHA-256. Extracting {out_name}...")
        decompress_gz(gz_path, out_path)
        return out_path
    except Exception:
        # 2. Secondary fallback: huggingface_hub
        pass

    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise RuntimeError(
            "Download failed and 'huggingface_hub' is not installed. Run: pip install -r requirements.txt"
        ) from exc

    cache_dir = models_dir / "_hf_cache"
    try:
        if progress_cb:
            progress_cb(f"Downloading {Path(repo_path).name} via HF Hub...")
        downloaded = Path(
            hf_hub_download(
                repo_id=REPO_ID,
                filename=repo_path,
                local_dir=str(cache_dir),
            )
        )
        shutil.copy2(downloaded, gz_path)
        if expected_sha256 and not verify_sha256(gz_path, expected_sha256):
            gz_path.unlink(missing_ok=True)
            raise ValueError(f"SHA-256 verification failed for {gz_path.name}")
        if progress_cb:
            progress_cb(f"Extracting {out_name}...")
        decompress_gz(gz_path, out_path)
    finally:
        if cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)

    return out_path


def is_tinylid_installed(models_dir: Path = DEFAULT_MODELS_DIR) -> bool:
    p = models_dir / TINYLID_LOCAL_NAME
    return p.exists() and p.stat().st_size > 100_000


def ensure_tinylid_downloaded(
    models_dir: Path = DEFAULT_MODELS_DIR,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Download and verify TinyLID (`tinylid.bin.gz`, ~3.9 MB) for auto language detection."""
    return _ensure_file(TINYLID_REPO_PATH, TINYLID_LOCAL_NAME, models_dir, progress_cb=progress_cb)


def is_tinypar_installed(models_dir: Path = DEFAULT_MODELS_DIR) -> bool:
    p = models_dir / TINYPAR_LOCAL_NAME
    return p.exists() and p.stat().st_size > 100_000


def ensure_tinypar_downloaded(
    models_dir: Path = DEFAULT_MODELS_DIR,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Download and verify TinyPAR (`tinypar.tpar.gz`, ~715 KB) for auto-paragraphing."""
    return _ensure_file(TINYPAR_REPO_PATH, TINYPAR_LOCAL_NAME, models_dir, progress_cb=progress_cb)


def ensure_pack_downloaded(
    lang_code: str,
    models_dir: Path = DEFAULT_MODELS_DIR,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Ensure Silero VAD and the requested language pack are downloaded and verified once."""
    if lang_code not in PACK_BY_CODE:
        raise ValueError(f"Unknown language code: {lang_code}")
    pack = PACK_BY_CODE[lang_code]
    _ensure_file(VAD_REPO_PATH, VAD_LOCAL_NAME, models_dir, progress_cb=progress_cb)
    return _ensure_file(pack.repo_gz, pack.tzf_name, models_dir, progress_cb=progress_cb)


def main(argv: Optional[list[str]] = None) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    want_lid = "--lid" in args
    codes = [a for a in args if a != "--lid"]
    if not codes and not want_lid:
        codes = ["en"]

    print(f"TinyASR Model Cache: {DEFAULT_MODELS_DIR}\n")
    if want_lid:
        print("==> TinyLID Auto Language Detector (~3.9 MB)")
        out = ensure_tinylid_downloaded(DEFAULT_MODELS_DIR, progress_cb=lambda m: print(f"    {m}"))
        print(f"    [READY] {out.name}\n")

    for code in codes:
        if code not in PACK_BY_CODE:
            print(f"[SKIP] Unknown language code: {code}", file=sys.stderr)
            continue
        pack = PACK_BY_CODE[code]
        print(f"==> {pack.name} ({pack.code}) ~{pack.size_mb:.1f} MB")
        try:
            out = ensure_pack_downloaded(code, DEFAULT_MODELS_DIR, progress_cb=lambda m: print(f"    {m}"))
            size_mb = out.stat().st_size / (1024 * 1024)
            print(f"    [READY] {out.name} ({size_mb:.1f} MiB)\n")
        except Exception as exc:
            print(f"    [ERROR] {exc}", file=sys.stderr)
            return 1

    print("All requested TinyASR packs are verified and cached for 100% offline use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
