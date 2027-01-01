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
        section_key='home',
        title_en='Press the shortcut and speak',
        title_bn='শর্টকাট চেপে কথা বলুন',
        body_en='Put the cursor in any app, press Alt+V and talk. Press it again and the text is typed for you.',
        body_bn='যেকোনো অ্যাপে কার্সর রেখে Alt+V চাপুন, কথা বলুন। আবার চাপলেই লেখা বসে যাবে।',
        highlights_en=('The capsule never takes the cursor away', 'Right-click the capsule for languages and settings', 'Drag it to a screen edge to tuck it away'),
        highlights_bn=('ক্যাপসুল কখনো কার্সর সরিয়ে দেয় না', 'ক্যাপসুলে রাইট-ক্লিক করলে ভাষা ও সেটিংস পাবেন', 'স্ক্রিনের কিনারায় টেনে নিলে লুকিয়ে থাকবে'),
    ),
    TourStep(
        step_num=2,
        section_key='languages',
        title_en='74 languages, all offline',
        title_bn='৭৪টি ভাষা, সবই অফলাইন',
        body_en='Download a language once and it works without internet from then on.',
        body_bn='একটা ভাষা একবার ডাউনলোড করলে এরপর ইন্টারনেট ছাড়াই চলবে।',
        highlights_en=('Pin the languages you use and switch with Alt+L', 'Automatic detection picks between pinned languages', 'Remove any language you no longer need'),
        highlights_bn=('যেগুলো লাগে পিন করুন, Alt+L চেপে বদলান', 'পিন করা ভাষাগুলোর মধ্যে নিজেই চিনে নিতে পারে', 'যেটা লাগে না মুছে ফেলা যায়'),
    ),
    TourStep(
        step_num=3,
        section_key='tools',
        title_en='Recordings, templates and history',
        title_bn='রেকর্ডিং, টেমপ্লেট ও হিস্ট্রি',
        body_en='Turn voice notes into text, keep text you use often, and find anything you dictated before.',
        body_bn='ভয়েস নোট থেকে লেখা বের করুন, বারবার লাগে এমন লেখা রাখুন, আগের লেখাও খুঁজে পাবেন।',
        highlights_en=('Subtitles with real timings (.srt and .vtt)', 'Say “paste template” and a name to insert it', 'Live captions for meetings, saved as notes'),
        highlights_bn=('আসল সময় মিলিয়ে সাবটাইটেল (.srt ও .vtt)', '“টেমপ্লেট” আর নাম বললেই লেখা বসবে', 'মিটিংয়ে লাইভ ক্যাপশন, পরে নোট হিসেবে সেভ'),
    ),
    TourStep(
        step_num=4,
        section_key='rules',
        title_en='Teach it your words',
        title_bn='আপনার শব্দগুলো শেখান',
        body_en='Add your name, email and corrections once. They come out right in every language.',
        body_bn='নাম, ইমেইল আর বানান একবার শিখিয়ে দিন। সব ভাষাতেই ঠিক আসবে।',
        highlights_en=('Edit by voice: “delete last word”, “select all”', 'Open apps and sites with your own phrases', 'Use a different language in each app'),
        highlights_bn=('কথায় এডিট: “শেষ শব্দ মুছো”, “সব সিলেক্ট করো”', 'নিজের বাক্য দিয়ে অ্যাপ বা সাইট খুলুন', 'একেক অ্যাপে একেক ভাষা'),
    ),
    TourStep(
        step_num=5,
        section_key='settings',
        title_en='Make it fit you',
        title_bn='নিজের মতো সাজিয়ে নিন',
        body_en='Change the shortcuts, microphone, theme and capsule size in Settings.',
        body_bn='সেটিংস থেকে শর্টকাট, মাইক্রোফোন, থিম আর ক্যাপসুলের আকার বদলান।',
        highlights_en=('Tune the microphone to your room in five seconds', 'Hands-free mode starts when you speak', 'Back up your settings and words to one file'),
        highlights_bn=('পাঁচ সেকেন্ডে ঘরের শব্দ মেপে মাইক ঠিক করুন', 'হ্যান্ডস-ফ্রি মোডে কথা বললেই শুরু হবে', 'সেটিংস আর শব্দ একটা ফাইলে ব্যাকআপ রাখুন'),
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
