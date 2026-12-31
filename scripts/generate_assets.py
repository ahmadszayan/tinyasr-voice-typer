"""Automated Light/Dark Screenshot & Demo GIF Generator (Pillow-Only).

Generates crisp README & GitHub Pages visuals strictly matching TinyASR's
muted Graphite (Dark) and Warm Paper (Light) architectural palettes.
"""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


THEMES = {
    "graphite": {
        "bg": (28, 30, 34),
        "card": (38, 41, 47),
        "border": (60, 65, 74),
        "fg": (235, 238, 243),
        "muted": (152, 160, 173),
        "accent": (96, 138, 196),
    },
    "warm_paper": {
        "bg": (246, 243, 238),
        "card": (255, 253, 250),
        "border": (219, 212, 202),
        "fg": (42, 40, 38),
        "muted": (118, 112, 104),
        "accent": (88, 120, 168),
    },
}


def _render_preview_png(out_path: Path, theme_key: str) -> Path:
    t = THEMES[theme_key]
    img = Image.new("RGB", (800, 460), t["bg"])
    d = ImageDraw.Draw(img)

    # Left 5-section sidebar
    d.rounded_rectangle([24, 24, 190, 436], radius=12, fill=t["card"], outline=t["border"], width=1)
    d.text((42, 44), "TinyASR", fill=t["fg"])
    for idx, name in enumerate(("Home", "Languages", "Tools", "Smart Rules", "Settings")):
        y = 92 + idx * 46
        if idx == 0:
            d.rounded_rectangle([36, y - 6, 178, y + 26], radius=8, fill=t["accent"])
            d.text((50, y + 2), name, fill=(255, 255, 255))
        else:
            d.text((50, y + 2), name, fill=t["muted"])

    # Main content cards
    d.rounded_rectangle([212, 24, 776, 156], radius=12, fill=t["card"], outline=t["border"], width=1)
    d.text((234, 46), "100% Offline Voice Typing  |  74 Languages  |  CPU-Only", fill=t["fg"])
    d.text((234, 78), "Press Alt+V anywhere  •  Banglish Code-Switch  •  Voice Macros", fill=t["muted"])
    d.rounded_rectangle([234, 108, 344, 136], radius=8, fill=t["accent"])
    d.text((254, 116), "Start Dictating", fill=(255, 255, 255))

    # Local Stats card
    d.rounded_rectangle([212, 176, 776, 290], radius=12, fill=t["card"], outline=t["border"], width=1)
    d.text((234, 196), "Local Offline Speed & Time-Saved Stats", fill=t["fg"])
    for idx, (lbl, val) in enumerate((("Words Dictated", "4,820"), ("Avg Speed", "132 WPM"), ("Time Saved", "84 min"))):
        x = 234 + idx * 176
        d.text((x, 226), lbl, fill=t["muted"])
        d.text((x, 248), val, fill=t["fg"])

    # Floating capsule bar preview
    d.rounded_rectangle([280, 340, 680, 404], radius=32, fill=t["card"], outline=t["accent"], width=2)
    d.ellipse([300, 360, 324, 384], fill=t["accent"])
    d.text((342, 365), "Listening (EN / BN)  •  Alt+V to stop", fill=t["fg"])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path


def _render_demo_gif(out_path: Path) -> Path:
    t = THEMES["graphite"]
    frames: list[Image.Image] = []
    bars = [6, 14, 22, 16, 10, 20, 12, 8]
    for step in range(8):
        img = Image.new("RGB", (440, 110), t["bg"])
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([20, 22, 420, 88], radius=32, fill=t["card"], outline=t["accent"], width=2)
        d.ellipse([40, 43, 64, 67], fill=t["accent"])
        for i in range(6):
            h = bars[(step + i) % len(bars)]
            x = 84 + i * 10
            d.rounded_rectangle([x, 55 - h // 2, x + 5, 55 + h // 2], radius=2, fill=t["accent"])
        d.text((160, 48), "TinyASR Offline  •  EN / BN", fill=t["fg"])
        frames.append(img)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(out_path, save_all=True, append_images=frames[1:], duration=160, loop=0)
    return out_path


def generate_all_assets(docs_assets_dir: Path) -> list[Path]:
    docs_assets_dir = Path(docs_assets_dir)
    return [
        _render_preview_png(docs_assets_dir / "preview_graphite.png", "graphite"),
        _render_preview_png(docs_assets_dir / "preview_warm_paper.png", "warm_paper"),
        _render_demo_gif(docs_assets_dir / "demo_capsule.gif"),
    ]


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    created = generate_all_assets(root / "docs" / "assets")
    for p in created:
        print(f"GENERATED: {p}")
