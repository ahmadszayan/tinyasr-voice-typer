"""First-Run Skippable Quick Feature Tour (5-Section Guided Walkthrough).

Shows new users where every feature lives across the simplified 5-section
sidebar (Home, Languages, Tools, Smart Rules, Settings) immediately after
installation, with a prominent Skip button and Replay option.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TourStep:
    step_num: int
    section_key: str
    title_en: str
    title_bn: str
    body_en: str
    body_bn: str
    highlights_en: tuple[str, ...]
    highlights_bn: tuple[str, ...]


QUICK_TOUR_STEPS: tuple[TourStep, ...] = (
    TourStep(
        step_num=1,
        section_key="home",
        title_en="1. Home — Quick Start & Local Stats",
        title_bn="১. Home — কুইক স্টার্ট ও লোকাল স্ট্যাটস",
        body_en="Start dictating anywhere with Alt+V, switch Quick Profiles (Raw / Chat / Email / Code), and track your offline WPM & minutes saved.",
        body_bn="Alt+V চেপে যেকোনো অ্যাপে ভয়েসে লিখুন, কুইক প্রোফাইল (Raw / Chat / Email / Code) বদলান এবং কত সময় বাঁচলো তা দেখুন।",
        highlights_en=(
            "Floating capsule never steals cursor focus",
            "100% offline words & time-saved counter",
            "Soft update banner when a new GitHub release arrives",
        ),
        highlights_bn=(
            "ফ্লোটিং ক্যাপসুল কখনো কার্সর ফোকাস নষ্ট করে না",
            "১০০% অফলাইন স্পিড ও টাইম-সেভড কাউন্টার",
            "নতুন ভার্সন এলে হালকা আপডেট ব্যানার",
        ),
    ),
    TourStep(
        step_num=2,
        section_key="languages",
        title_en="2. Languages — 74 Offline Languages & Auto-Detect",
        title_bn="২. Languages — ৭৪টি অফলাইন ভাষা ও অটো-ডিটেক্ট",
        body_en="Pin your daily languages (like English + Bengali), download TinyASR models once with SHA-256 verification, or enable TinyLID live auto-switching.",
        body_bn="ইংরেজি, বাংলাসহ ৭৪টি ভাষার মডেল একবার ডাউনলোড করে পিন করুন, অথবা TinyLID দিয়ে কথা বলার সাথে সাথে ভাষা অটো-সুইচ করুন।",
        highlights_en=(
            "Switch pinned languages anytime with Alt+L",
            "Banglish / Code-Switch smart punctuation built in",
            "Per-app automatic language memory",
        ),
        highlights_bn=(
            "Alt+L চেপে পিন করা ভাষা বদলান",
            "বাংলা-ইংরেজি মিক্সড স্মার্ট ক্যাপিটালাইজেশন ও দাঁড়ি",
            "অ্যাপ অনুযায়ী অটো ভাষা সুইচ",
        ),
    ),
    TourStep(
        step_num=3,
        section_key="tools",
        title_en="3. Tools — Audio Drop-Zone, Meeting Notes & Templates",
        title_bn="৩. Tools — অডিও ড্রপ-জোন, মিটিং নোট ও টেমপ্লেট",
        body_en="Drop WhatsApp .ogg/.mp3/.wav files, capture Live Meeting Captions, export .srt/.vtt subtitles or Markdown Action Items, and 1-click paste Pinned Templates.",
        body_bn="ভয়েস নোট ট্রান্সক্রাইব, লাইভ মিটিং ক্যাপশন, .srt/.vtt সাবটাইটেল, অফলাইন অ্যাকশন-আইটেম সামারি এবং ১-ক্লিক পিন্ড টেমপ্লেট এখানেই পাবেন।",
        highlights_en=(
            "Offline Meeting Summary & Action-Item Markdown export",
            "Clipboard Ring (last 15 dictations) + Pinned Templates",
            "In-app '+ Pin Template' editor (no JSON editing)",
        ),
        highlights_bn=(
            "অফলাইন মিটিং সামারি ও অ্যাকশন-আইটেম এক্সপোর্ট",
            "ক্লিপবোর্ড রিং ও ভয়েস টেমপ্লেট পেস্ট",
            "ইন-অ্যাপ '+ Pin Template' বাটন",
        ),
    ),
    TourStep(
        step_num=4,
        section_key="rules",
        title_en="4. Smart Rules — Voice Macros, Lexicon & Cleaning",
        title_bn="৪. Smart Rules — ভয়েস ম্যাক্রো, ডিকশনারি ও ক্লিনিং",
        body_en="Launch apps by voice ('open calculator', 'lock screen'), add custom macros in-app, clean filler words safely, and teach TinyASR your custom names.",
        body_bn="ভয়েসেই অ্যাপ খুলুন ('open calculator', 'স্ক্রিন লক করো'), কাস্টম ম্যাক্রো যোগ করুন, ফিলার ওয়ার্ড ক্লিন করুন এবং নিজের নাম/শব্দ শেখান।",
        highlights_en=(
            "In-app '+ Add Macro' editor (100% TinyASR-only, zero extra AI)",
            "Context-safe Filler-Word Cleaner + Personal Lexicon",
            "Free Selected-Text Voice Edit",
        ),
        highlights_bn=(
            "ইন-অ্যাপ '+ Add Macro' এডিটর (আলাদা AI ছাড়াই)",
            "ফিলার-ওয়ার্ড ক্লিনার ও পার্সোনাল লেক্সিকন",
            "ফ্রি সিলেক্টেড-টেক্সট ভয়েস এডিট",
        ),
    ),
    TourStep(
        step_num=5,
        section_key="settings",
        title_en="5. Settings — Mic Calibration, Hands-Free & Backup",
        title_bn="৫. Settings — মাইক ক্যালিব্রেশন, হ্যান্ডস-ফ্রি ও ব্যাকআপ",
        body_en="Run the 5-second Mic Noise Calibration, enable Hands-Free Auto-Pause, auto-sync Dark/Light OS themes, and back up everything in 1 click.",
        body_bn="৫-সেকেন্ডে রুমের নয়েজ মেপে মাইক ক্যালিব্রেট করুন, হ্যান্ডস-ফ্রি মোড ও সিস্টেম ডার্ক/লাইট থিম অটো-সিঙ্ক চালু করুন এবং ১ ক্লিকে ব্যাকআপ নিন।",
        highlights_en=(
            "5-second ambient noise calibration for fan/AC rooms",
            "Auto-sync Graphite (Dark) & Warm Paper (Light)",
            "1-click .tinyasr-backup Export/Restore & Portable USB mode",
        ),
        highlights_bn=(
            "ফ্যান/এসির শব্দের জন্য ৫-সেকেন্ড মাইক ক্যালিব্রেশন",
            "সিস্টেম অনুযায়ী Graphite ও Warm Paper অটো-সিঙ্ক",
            "১-ক্লিক ব্যাকআপ/রিস্টোর ও পোর্টেবল USB মোড",
        ),
    ),
)


def get_tour_steps(ui_lang: str = "en") -> list[dict]:
    """Return localized tour step payloads for the UI or preview."""
    bn = (ui_lang or "en").lower().startswith("bn")
    out: list[dict] = []
    for s in QUICK_TOUR_STEPS:
        out.append(
            {
                "step": s.step_num,
                "section": s.section_key,
                "title": s.title_bn if bn else s.title_en,
                "body": s.body_bn if bn else s.body_en,
                "highlights": list(s.highlights_bn if bn else s.highlights_en),
            }
        )
    return out
