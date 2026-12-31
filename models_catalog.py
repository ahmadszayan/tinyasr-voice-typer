"""Complete Official Telegram TinyASR Language Pack Catalog (38 packs, 70+ languages).

Source repository: https://huggingface.co/TelegramMessenger/TinyASR/tree/main/models
Each pack is downloaded ONCE into `models/` and reused 100% offline permanently.
Default global release language is English (`en`); users can install or remove any pack.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True)
class LanguagePack:
    code: str            # Runtime language code passed to TinyASR Session
    short: str           # Short badge shown on capsule (e.g. EN, BN, HI)
    name: str            # English display name
    native_name: str     # Native script name
    repo_gz: str         # Exact path inside TelegramMessenger/TinyASR
    tzf_name: str        # Extracted local filename in models/
    size_mb: float       # Download size in MB from Hugging Face
    default_pinned: bool = False


LANGUAGE_CATALOG: tuple[LanguagePack, ...] = (
    # English default (best English accuracy pack)
    LanguagePack("en", "EN", "English", "English", "models/en-ru-uk.tzf.gz", "en-ru-uk.tzf", 33.4, default_pinned=True),
    # Dedicated & Regional Packs (exact verified filenames from TelegramMessenger/TinyASR)
    LanguagePack("bn", "BN", "Bengali", "বাংলা", "models/bn.tzf.gz", "bn.tzf", 35.8),
    LanguagePack("es", "ES", "Spanish", "Español", "models/en-es-it-pt.tzf.gz", "en-es-it-pt.tzf", 32.2),
    LanguagePack("it", "IT", "Italian", "Italiano", "models/en-es-it-pt.tzf.gz", "en-es-it-pt.tzf", 32.2),
    LanguagePack("pt", "PT", "Portuguese", "Português", "models/en-es-it-pt.tzf.gz", "en-es-it-pt.tzf", 32.2),
    LanguagePack("fr", "FR", "French", "Français", "models/fr-de.tzf.gz", "fr-de.tzf", 32.3),
    LanguagePack("de", "DE", "German", "Deutsch", "models/fr-de.tzf.gz", "fr-de.tzf", 32.3),
    LanguagePack("ru", "RU", "Russian", "Русский", "models/en-ru-uk.tzf.gz", "en-ru-uk.tzf", 33.4),
    LanguagePack("uk", "UK", "Ukrainian", "Українська", "models/en-ru-uk.tzf.gz", "en-ru-uk.tzf", 33.4),
    LanguagePack("hi", "HI", "Hindi", "हिन्दी", "models/hi-mr-ur.tzf.gz", "hi-mr-ur.tzf", 31.8),
    LanguagePack("mr", "MR", "Marathi", "मराठी", "models/hi-mr-ur.tzf.gz", "hi-mr-ur.tzf", 31.8),
    LanguagePack("ur", "UR", "Urdu", "اردو", "models/hi-mr-ur.tzf.gz", "hi-mr-ur.tzf", 31.8),
    LanguagePack("ar", "AR", "Arabic", "العربية", "models/ar.tzf.gz", "ar.tzf", 31.3),
    LanguagePack("zh", "ZH", "Chinese (Mandarin)", "中文", "models/zh.tzf.gz", "zh.tzf", 37.2),
    LanguagePack("yue", "YUE", "Cantonese", "粵語", "models/yue.tzf.gz", "yue.tzf", 39.7),
    LanguagePack("ja", "JA", "Japanese", "日本語", "models/ja.tzf.gz", "ja.tzf", 38.8),
    LanguagePack("ko", "KO", "Korean", "한국어", "models/ko.tzf.gz", "ko.tzf", 37.8),
    LanguagePack("tr", "TR", "Turkish", "Türkçe", "models/tr-az.tzf.gz", "tr-az.tzf", 31.3),
    LanguagePack("az", "AZ", "Azerbaijani", "Azərbaycan", "models/tr-az.tzf.gz", "tr-az.tzf", 31.3),
    LanguagePack("id", "ID", "Indonesian", "Bahasa Indonesia", "models/id-ms.tzf.gz", "id-ms.tzf", 31.3),
    LanguagePack("ms", "MS", "Malay", "Bahasa Melayu", "models/id-ms.tzf.gz", "id-ms.tzf", 31.3),
    LanguagePack("vi", "VI", "Vietnamese", "Tiếng Việt", "models/vi.tzf.gz", "vi.tzf", 36.8),
    LanguagePack("th", "TH", "Thai", "ไทย", "models/th-lo.tzf.gz", "th-lo.tzf", 36.8),
    LanguagePack("lo", "LO", "Lao", "ລາວ", "models/th-lo.tzf.gz", "th-lo.tzf", 36.8),
    LanguagePack("fa", "FA", "Persian (Farsi)", "فارسی", "models/fa.tzf.gz", "fa.tzf", 35.8),
    LanguagePack("he", "HE", "Hebrew", "עברית", "models/he.tzf.gz", "he.tzf", 37.8),
    LanguagePack("pl", "PL", "Polish", "Polski", "models/pl-cs-sk.tzf.gz", "pl-cs-sk.tzf", 31.8),
    LanguagePack("cs", "CS", "Czech", "Čeština", "models/pl-cs-sk.tzf.gz", "pl-cs-sk.tzf", 31.8),
    LanguagePack("sk", "SK", "Slovak", "Slovenčina", "models/pl-cs-sk.tzf.gz", "pl-cs-sk.tzf", 31.8),
    LanguagePack("nl", "NL", "Dutch", "Nederlands", "models/nl-sv-no-da-is-af.tzf.gz", "nl-sv-no-da-is-af.tzf", 38.3),
    LanguagePack("sv", "SV", "Swedish", "Svenska", "models/nl-sv-no-da-is-af.tzf.gz", "nl-sv-no-da-is-af.tzf", 38.3),
    LanguagePack("no", "NO", "Norwegian", "Norsk", "models/nl-sv-no-da-is-af.tzf.gz", "nl-sv-no-da-is-af.tzf", 38.3),
    LanguagePack("da", "DA", "Danish", "Dansk", "models/nl-sv-no-da-is-af.tzf.gz", "nl-sv-no-da-is-af.tzf", 38.3),
    LanguagePack("is", "IS", "Icelandic", "Íslenska", "models/nl-sv-no-da-is-af.tzf.gz", "nl-sv-no-da-is-af.tzf", 38.3),
    LanguagePack("af", "AF", "Afrikaans", "Afrikaans", "models/nl-sv-no-da-is-af.tzf.gz", "nl-sv-no-da-is-af.tzf", 38.3),
    LanguagePack("el", "EL", "Greek", "Ελληνικά", "models/el.tzf.gz", "el.tzf", 35.8),
    LanguagePack("hu", "HU", "Hungarian", "Magyar", "models/hu-fi-et.tzf.gz", "hu-fi-et.tzf", 37.8),
    LanguagePack("fi", "FI", "Finnish", "Suomi", "models/hu-fi-et.tzf.gz", "hu-fi-et.tzf", 37.8),
    LanguagePack("et", "ET", "Estonian", "Eesti", "models/hu-fi-et.tzf.gz", "hu-fi-et.tzf", 37.8),
    LanguagePack("ro", "RO", "Romanian", "Română", "models/ro-sq.tzf.gz", "ro-sq.tzf", 36.8),
    LanguagePack("sq", "SQ", "Albanian", "Shqip", "models/ro-sq.tzf.gz", "ro-sq.tzf", 36.8),
    LanguagePack("bg", "BG", "Bulgarian", "Български", "models/bg-sr-hr-bs-sl-mk.tzf.gz", "bg-sr-hr-bs-sl-mk.tzf", 36.8),
    LanguagePack("sr", "SR", "Serbian", "Српски", "models/bg-sr-hr-bs-sl-mk.tzf.gz", "bg-sr-hr-bs-sl-mk.tzf", 36.8),
    LanguagePack("hr", "HR", "Croatian", "Hrvatski", "models/bg-sr-hr-bs-sl-mk.tzf.gz", "bg-sr-hr-bs-sl-mk.tzf", 36.8),
    LanguagePack("bs", "BS", "Bosnian", "Bosanski", "models/bg-sr-hr-bs-sl-mk.tzf.gz", "bg-sr-hr-bs-sl-mk.tzf", 36.8),
    LanguagePack("sl", "SL", "Slovenian", "Slovenščina", "models/bg-sr-hr-bs-sl-mk.tzf.gz", "bg-sr-hr-bs-sl-mk.tzf", 36.8),
    LanguagePack("mk", "MK", "Macedonian", "Македонски", "models/bg-sr-hr-bs-sl-mk.tzf.gz", "bg-sr-hr-bs-sl-mk.tzf", 36.8),
    LanguagePack("be", "BE", "Belarusian", "Беларуская", "models/be.tzf.gz", "be.tzf", 36.8),
    LanguagePack("lt", "LT", "Lithuanian", "Lietuvių", "models/lt-lv.tzf.gz", "lt-lv.tzf", 36.8),
    LanguagePack("lv", "LV", "Latvian", "Latviešu", "models/lt-lv.tzf.gz", "lt-lv.tzf", 36.8),
    LanguagePack("ta", "TA", "Tamil", "தமிழ்", "models/ta-te-kn-ml.tzf.gz", "ta-te-kn-ml.tzf", 38.7),
    LanguagePack("te", "TE", "Telugu", "తెలుగు", "models/ta-te-kn-ml.tzf.gz", "ta-te-kn-ml.tzf", 38.7),
    LanguagePack("kn", "KN", "Kannada", "ಕನ್ನಡ", "models/ta-te-kn-ml.tzf.gz", "ta-te-kn-ml.tzf", 38.7),
    LanguagePack("ml", "ML", "Malayalam", "മലയാളം", "models/ta-te-kn-ml.tzf.gz", "ta-te-kn-ml.tzf", 38.7),
    LanguagePack("gu", "GU", "Gujarati", "ગુજરાતી", "models/gu-bn-pa-si-or-as.tzf.gz", "gu-bn-pa-si-or-as.tzf", 38.3),
    LanguagePack("pa", "PA", "Punjabi", "ਪੰਜਾਬੀ", "models/gu-bn-pa-si-or-as.tzf.gz", "gu-bn-pa-si-or-as.tzf", 38.3),
    LanguagePack("si", "SI", "Sinhala", "සිංහල", "models/gu-bn-pa-si-or-as.tzf.gz", "gu-bn-pa-si-or-as.tzf", 38.3),
    LanguagePack("or", "OR", "Odia", "ଓଡ଼ିଆ", "models/gu-bn-pa-si-or-as.tzf.gz", "gu-bn-pa-si-or-as.tzf", 38.3),
    LanguagePack("as", "AS", "Assamese", "অসমীয়া", "models/gu-bn-pa-si-or-as.tzf.gz", "gu-bn-pa-si-or-as.tzf", 38.3),
    LanguagePack("km", "KM", "Khmer", "ខ្មែរ", "models/en-km.tzf.gz", "en-km.tzf", 30.1),
    LanguagePack("my", "MY", "Burmese", "မြန်မာ", "models/my.tzf.gz", "my.tzf", 35.8),
    LanguagePack("am", "AM", "Amharic", "አማርኛ", "models/am.tzf.gz", "am.tzf", 36.7),
    LanguagePack("ka", "KA", "Georgian", "ქართული", "models/ka-hy.tzf.gz", "ka-hy.tzf", 36.8),
    LanguagePack("hy", "HY", "Armenian", "Հայերեն", "models/ka-hy.tzf.gz", "ka-hy.tzf", 36.8),
    LanguagePack("kk", "KK", "Kazakh", "Қазақша", "models/kk-ky.tzf.gz", "kk-ky.tzf", 37.8),
    LanguagePack("ky", "KY", "Kyrgyz", "Кыргызча", "models/kk-ky.tzf.gz", "kk-ky.tzf", 37.8),
    LanguagePack("uz", "UZ", "Uzbek", "Oʻzbek", "models/uz.tzf.gz", "uz.tzf", 34.2),
    LanguagePack("tg", "TG", "Tajik", "Тоҷикӣ", "models/tg.tzf.gz", "tg.tzf", 36.7),
    LanguagePack("tk", "TK", "Turkmen", "Türkmen", "models/tk.tzf.gz", "tk.tzf", 36.8),
    LanguagePack("tt", "TT", "Tatar", "Татарча", "models/tt-ba.tzf.gz", "tt-ba.tzf", 37.8),
    LanguagePack("ba", "BA", "Bashkir", "Башҡортса", "models/tt-ba.tzf.gz", "tt-ba.tzf", 37.8),
    LanguagePack("mn", "MN", "Mongolian", "Монгол", "models/mn.tzf.gz", "mn.tzf", 36.7),
    LanguagePack("ku-Sorani", "KU", "Kurdish (Sorani)", "کوردیی ناوەندی", "models/ku.tzf.gz", "ku.tzf", 36.8),
    LanguagePack("ku-Kurmanji", "KM", "Kurdish (Kurmanji)", "Kurmancî", "models/ku.tzf.gz", "ku.tzf", 36.8),
)

PACK_BY_CODE: dict[str, LanguagePack] = {p.code: p for p in LANGUAGE_CATALOG}


def get_pack(code: str) -> LanguagePack:
    return PACK_BY_CODE.get(code, PACK_BY_CODE["en"])


def search_packs(query: str) -> list[LanguagePack]:
    q = query.strip().lower()
    if not q:
        return list(LANGUAGE_CATALOG)
    return [
        p
        for p in LANGUAGE_CATALOG
        if q in p.code.lower() or q in p.name.lower() or q in p.native_name.lower() or q in p.short.lower()
    ]


def is_pack_installed(code: str, models_dir: Path) -> bool:
    pack = PACK_BY_CODE.get(code)
    if not pack:
        return False
    vad_ok = (models_dir / "silero_vad.onnx").exists()
    tzf_ok = (models_dir / pack.tzf_name).exists()
    gz_ok = (models_dir / Path(pack.repo_gz).name).exists()
    return vad_ok and (tzf_ok or gz_ok)


def list_installed_codes(models_dir: Path) -> list[str]:
    return [p.code for p in LANGUAGE_CATALOG if is_pack_installed(p.code, models_dir)]


def delete_pack_files(
    code: str,
    models_dir: Path,
    protected_codes: Optional[Iterable[str]] = None,
) -> bool:
    """Delete a pack's local files ONLY if no protected pack shares the same archive."""
    pack = PACK_BY_CODE.get(code)
    if not pack:
        return False
    if protected_codes:
        for other_code in protected_codes:
            if other_code != code and other_code in PACK_BY_CODE:
                if PACK_BY_CODE[other_code].tzf_name == pack.tzf_name:
                    return False
    tzf = models_dir / pack.tzf_name
    gz = models_dir / Path(pack.repo_gz).name
    removed = False
    for path in (tzf, gz):
        if path.exists():
            path.unlink(missing_ok=True)
            removed = True
    return removed
