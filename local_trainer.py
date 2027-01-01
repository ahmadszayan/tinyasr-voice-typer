"""Local Training Data Collector, Bilingual Fine-Tuning Exporter & Opt-In GitHub Contributor.

Privacy-First Design:
  - ALL audio clips and corrected transcripts stay 100% LOCAL under `user_data/training/`.
  - Nothing is ever sent online unless the user explicitly checks the Consent Form
    and clicks 'Contribute to GitHub' to share anonymized text corrections.
  - Exports standard JSONL + 16 kHz mono WAV format compatible with TelegramMessenger/TinyASR
    float32 fine-tuning recipes.
"""

from __future__ import annotations

import json
import threading
import zipfile
import urllib.parse
import uuid
import wave
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from memory_store import EMAIL_RE, PHONE_RE, MemoryStore
from version import APP_VERSION, GITHUB_REPO


class LocalTrainer:
    MAX_BYTES = 30 * 32000  # 30 seconds of 16 kHz audio; longer clips are not useful for training

    def __init__(self, base_dir: Path, memory: MemoryStore) -> None:
        self.training_dir = base_dir / "user_data" / "training"
        self.clips_dir = self.training_dir / "clips"
        self.manifest_path = self.training_dir / "manifest.jsonl"
        self.memory = memory
        self._lock = threading.RLock()

    # ── Recordings for training: one clip with the full text spoken in it ────

    def _rows(self) -> list[dict[str, Any]]:
        rows = []
        if self.manifest_path.exists():
            for line in self.manifest_path.read_text(encoding="utf-8").splitlines():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        return rows

    def _write(self, rows: list[dict[str, Any]]) -> None:
        self.training_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(self.manifest_path)

    def add_clip(self, pcm16: bytes, heard: str, lang: str) -> Optional[str]:
        """Save one whole dictation. It counts for training only after the user checks its text."""
        if not heard.strip() or not 16000 <= len(pcm16) <= self.MAX_BYTES:
            return None
        cid = uuid.uuid4().hex[:12]
        with self._lock:
            self.clips_dir.mkdir(parents=True, exist_ok=True)
            with wave.open(str(self.clips_dir / f"{cid}.wav"), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(pcm16)
            self._write(self._rows() + [{
                "id": cid, "timestamp": datetime.now(timezone.utc).isoformat(), "audio": f"clips/{cid}.wav",
                "raw_asr": heard.strip(), "text": heard.strip(), "lang": lang,
                "seconds": round(len(pcm16) / 32000, 2), "reviewed": False,
            }])
        return cid

    def clips(self) -> list[dict[str, Any]]:
        """Saved recordings, newest first. Older entries without a matching recording are left out."""
        return [r for r in reversed(self._rows()) if "reviewed" in r and (self.training_dir / str(r.get("audio"))).is_file()]

    def review_clip(self, cid: str, text: str) -> None:
        with self._lock:
            rows = self._rows()
            for r in rows:
                if r.get("id") == cid and text.strip():
                    r["text"], r["reviewed"] = text.strip(), True
            self._write(rows)

    def delete_clip(self, cid: str) -> None:
        with self._lock:
            rows = self._rows()
            for r in rows:
                if r.get("id") == cid and "reviewed" in r:
                    (self.clips_dir / f"{cid}.wav").unlink(missing_ok=True)
            self._write([r for r in rows if r.get("id") != cid])

    def export_training_zip(self, out: Path) -> int:
        """Write the checked recordings and their text to one file. Nothing is sent anywhere."""
        ready = [r for r in self.clips() if r["reviewed"]]
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            keys = ("audio", "text", "raw_asr", "lang", "seconds")
            z.writestr("manifest.jsonl", "".join(json.dumps({k: r[k] for k in keys}, ensure_ascii=False) + "\n" for r in ready))
            for r in ready:
                z.write(self.training_dir / r["audio"], r["audio"])
        return len(ready)

    def record_training_sample(
        self,
        raw_asr: str,
        corrected_text: str,
        primary_lang: str,
        secondary_lang: Optional[str] = None,
        pcm16_bytes: Optional[bytes] = None,
        save_audio: bool = False,
    ) -> dict[str, Any]:
        """Save a local training sample and immediately update local spelling memory."""
        self.training_dir.mkdir(parents=True, exist_ok=True)
        sample_id = uuid.uuid4().hex[:12]
        audio_rel = None

        if save_audio and pcm16_bytes:
            self.clips_dir.mkdir(parents=True, exist_ok=True)
            wav_path = self.clips_dir / f"{sample_id}.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(pcm16_bytes)
            audio_rel = f"clips/{sample_id}.wav"

        entry = {
            "id": sample_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "audio": audio_rel,
            "raw_asr": raw_asr.strip(),
            "text": corrected_text.strip(),
            "lang": primary_lang,
            "secondary_lang": secondary_lang,
            "bilingual": bool(secondary_lang),
        }
        with open(self.manifest_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

        # Instant zero-GPU local learning: teach word-level diff into Spelling Memory
        self._learn_word_diffs(raw_asr, corrected_text, lang="any" if secondary_lang else primary_lang)
        return entry

    def _learn_word_diffs(self, raw: str, corrected: str, lang: str) -> None:
        raw_words = raw.strip().split()
        corr_words = corrected.strip().split()
        if len(raw_words) == len(corr_words):
            for rw, cw in zip(raw_words, corr_words):
                if rw.lower() != cw.lower() and len(rw) >= 2:
                    self.memory.teach_correction(rw, cw, lang=lang)
        elif raw.strip() != corrected.strip() and len(raw.strip()) <= 60:
            self.memory.teach_correction(raw.strip(), corrected.strip(), lang=lang)

    def get_stats(self) -> dict[str, int]:
        samples = 0
        bilingual = 0
        if self.manifest_path.exists():
            for line in self.manifest_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    samples += 1
                    if obj.get("bilingual"):
                        bilingual += 1
                except Exception:
                    pass
        return {
            "samples": samples,
            "bilingual_samples": bilingual,
            "corrections": len(self.memory.corrections),
            "personal_terms": len(self.memory.personal_lexicon),
        }

    def build_github_contribution_url(
        self,
        *,
        consent_given: bool,
        include_corrections: bool = True,
        include_bilingual: bool = True,
        repo: str = GITHUB_REPO,
    ) -> str:
        """Build a pre-filled GitHub Issue URL with ONLY anonymized, user-consented training data."""
        if not consent_given:
            raise PermissionError("Explicit user consent is required before sharing any training data.")

        payload: dict[str, Any] = {
            "app_version": APP_VERSION,
            "consent": "CC0-1.0 / Apache-2.0 Voluntary Anonymized Contribution",
            "corrections": self.memory.export_anonymized_community_payload() if include_corrections else [],
            "bilingual_pairs": [],
        }

        if include_bilingual and self.manifest_path.exists():
            for line in self.manifest_path.read_text(encoding="utf-8").splitlines()[-25:]:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    if not obj.get("bilingual"):
                        continue
                    raw_s, txt_s = str(obj.get("raw_asr", "")), str(obj.get("text", ""))
                    if EMAIL_RE.search(txt_s) or PHONE_RE.search(txt_s):
                        continue
                    payload["bilingual_pairs"].append(
                        {
                            "langs": [obj.get("lang"), obj.get("secondary_lang")],
                            "raw": raw_s,
                            "corrected": txt_s,
                        }
                    )
                except Exception:
                    pass

        body = (
            "### Voluntary Community Training Contribution\n"
            "- [x] I explicitly consent to share these anonymized spelling/bilingual pairs to improve TinyASR Voice Typer.\n"
            "- Personal lexicon terms, emails, and phone numbers were automatically stripped locally.\n\n"
            "```json\n"
            + json.dumps(payload, indent=2, ensure_ascii=False)[:4000]
            + "\n```\n"
        )
        params = urllib.parse.urlencode(
            {
                "title": f"[Community Data] Anonymized corrections ({len(payload['corrections'])} rules)",
                "labels": "community-training-data",
                "body": body,
            }
        )
        return f"https://github.com/{repo}/issues/new?{params}"

    def open_github_contribution(
        self,
        *,
        consent_given: bool,
        include_corrections: bool = True,
        include_bilingual: bool = True,
        repo: str = GITHUB_REPO,
    ) -> str:
        url = self.build_github_contribution_url(
            consent_given=consent_given,
            include_corrections=include_corrections,
            include_bilingual=include_bilingual,
            repo=repo,
        )
        webbrowser.open(url)
        return url
