# TinyASR Voice Typer

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-5878A8.svg)](LICENSE)
[![Platforms: Windows | macOS | Linux](https://img.shields.io/badge/Platforms-Windows%20%7C%20macOS%20%7C%20Linux-3C414A.svg)](#installation)
[![Offline: 100% Local CPU](https://img.shields.io/badge/Privacy-100%25%20Offline%20CPU-4A5568.svg)](#features)
[![Languages: 74](https://img.shields.io/badge/Languages-74%20Official%20TinyASR-608AC4.svg)](#5-section-feature-map)

**100% offline, CPU-only, focus-safe floating voice-typing studio powered by Telegram's TinyASR.**  
Supports all **74 official TinyASR languages** (including English, Bengali + Banglish code-switching, Hindi, Arabic, Spanish, French, German, and more) with zero cloud APIs, zero GPU requirements, and zero subscriptions.

<p align="center">
  <img src="docs/assets/hero_banner.jpg" alt="TinyASR Voice Typer — 100% Offline, CPU-Only, 74 Languages" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/studio_themes.jpg" alt="TinyASR Graphite Dark & Warm Paper Light Themes" width="100%" />
</p>

## 1-Click Installation

- **Windows Installer Wizard (Recommended — Windows 10/11, 64-bit / x64):** Download **`TinyASR_Voice_Typer_Setup.exe`** from Releases for a standard Next → Next install with Desktop & Start Menu shortcuts.
- **Windows 1-Click Portable `.exe` (Windows 10/11, 64-bit / x64):** Download **`TinyASR_Voice_Typer.exe`** from Releases and double-click — native `tinyasr` Rust engine is bundled inside.
- **Chrome / Edge / Brave Companion Extension:** Download **`TinyASR_Browser_Extension.zip`** from Releases, unzip it, open `chrome://extensions`, enable **Developer mode**, and click **Load unpacked**. It can start and stop dictation, switch language, tidy selected text (spaces, lists, letter case) and show a mic button on Google Docs, Gmail and Notion. *(Want 1-click Chrome Web Store install? You can help sponsor the one-time \$5 Google Chrome Web Store developer registration fee below!)*
- **macOS**: Download the `.dmg` or the portable bundle from Releases, or run `./install_macos.sh`.
- **Linux (X11 / Wayland)**: Run `./install_linux.sh` or download the portable bundle from Releases.

### বাংলায় কুইক স্টার্ট (Quick Start in Bengali)
1. `TinyASR_Voice_Typer.exe` ডাবল-ক্লিক করে চালু করুন (প্রথমবার ৫-ধাপের স্কিপযোগ্য **Quick Tour** দেখাবে)।
2. যেকোনো অ্যাপে (Word, Chrome, WhatsApp, VS Code) কার্সর রেখে **`Alt+V`** চাপুন আর কথা বলুন।
3. **`Alt+L`** চেপে ইংরেজি ও বাংলা (বা আপনার পিন করা ৭৪টি ভাষার যেকোনোটি) তাৎক্ষণিক বদলান।

## 5-Section Feature Map

| Section | What You Can Do |
|---|---|
| **Home** | Start/stop dictation, switch Quick Profiles (`Raw / Chat / Email / Code`), view offline WPM & time-saved stats, replay Quick Feature Tour, and see soft GitHub update notices. |
| **Languages** | Pin & download any of 74 TinyASR models (resumable + SHA-256 verified), enable TinyLID live auto-switching, per-app language memory, and Banglish/Code-Switch smart punctuation. |
| **Tools** | Audio Drop-Zone (`.ogg/.mp3/.wav/.flac`), Batch Audio Folder Transcriber, Live Meeting Captions (`[You]` vs `[Remote]`), YouTube 42-char `.srt/.vtt` export, offline Action-Item Markdown summary, Daily Scratchpad, Obsidian/Logseq Vault sync, and Clipboard Ring + `+ Pin Template`. |
| **Smart Rules** | Offline Voice Macros & Chained Workflows (`open calculator`, `morning setup`), Voice Cursor Editing (`delete last word`, `select all`), Safe CLI commands (`git status`, `run tests`), EN/BN Number & Currency formatting, Developer Code mode, Context-Safe Filler Cleaner, Multi-Language Lexicon Packs, and `plugins/` loader. |
| **Settings** | 5-second Mic Noise Calibration, Hands-Free Auto-Pause & Wake-Word, Push-to-Mute HUD, Audio Clipping & Auto-Reconnect Watchdog, OS Dark/Light auto-sync (5 muted themes), Mini-Dot capsule mode, Incognito mode, RAM auto-unload timer, Localhost `127.0.0.1` REST bridge, and Encrypted `.tinyasr-enc` Backup/Restore. |

## Performance Benchmarks (CPU-Only)

| Metric | Result |
|---|---|
| Warm start latency (in-process `tinyasr.Model`) | **< 5 ms** |
| Single-file Windows `.exe` size (lean build) | **~57.3 MiB** |
| Model size per language (`.tzf`) | **~35–40 MB** |
| Cloud / API calls during dictation | **0 (100% Offline)** |

## Publishing Your Own Release on GitHub

1. Verify release readiness: `python release_preflight.py`
2. Run **`publish_github.bat`** (Windows) or **`./publish_github.sh`** (macOS/Linux) to push `main` + tag `v1.0.0`.
3. GitHub Actions (`.github/workflows/release.yml`) automatically builds `TinyASR_Voice_Typer.exe`, `TinyASR_Setup.exe`, macOS `.dmg`, Linux AppImage, and optional SignPath.io code signing.

## Support the Project

TinyASR Voice Typer is **100% free, open-source, and offline**. If it saves you time, you can support ongoing development:

- **Patreon (Monthly or One-Time Shop):** [patreon.com/c/AhmadSZayan](https://www.patreon.com/c/AhmadSZayan)
- **Crypto — USDT / USDC (Solana network):** `5JDd65yG8raPRbSA6i6mv22oVxaMwNwZegfuRTcn3bDx` *(Solana network only · Min \$1.00)*
- **Sponsor the Chrome Web Store Listing (\$5 one-time fee):** Publishing `TinyASR_Browser_Extension.zip` directly on the official Chrome Web Store requires a one-time \$5 Google developer registration fee. If you'd like to sponsor this \$5 fee via Patreon or Solana USDT/USDC, the extension will be published to the Chrome Web Store for 1-click installation.

<details>
<summary>More crypto options (EVM, BTC, LTC)</summary>

- **ETH / Base / Polygon / BSC (USDT, USDC, ETH):** `0xb5bafc4150a48183a74e9d1bcfbb4f24f6196cc1`
- **Bitcoin (BTC):** `1NapNaZypdjv368Jm3MdCPKZuzVN8jZEk3`
- **Litecoin (LTC):** `Lb2h8VL32B1rCsQjDjiS2GytVww8RftTPL`

</details>

## Author & Connect

Built by **Ahmad Saqalain Zayan** — [LinkedIn](https://www.linkedin.com/in/ahmadszayan/) · [Guru](https://www.guru.com/freelancers/ahmad-s-zayan) · [Fiverr](https://www.fiverr.com/ahmadszayan?public_mode=true)

## License

Apache-2.0 — see [LICENSE](LICENSE). Built on Telegram's Apache-2.0 [TinyASR](https://huggingface.co/TelegramMessenger/TinyASR).
