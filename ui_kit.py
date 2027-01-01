"""Small themed widget kit for the Settings window (Tk + Pillow, no extra dependency).

Tk's own buttons, entries and scrollbars cannot draw smooth rounded shapes and do not
follow Windows display scaling. Every widget here is drawn with Pillow at 4x and scaled
down, takes its colours from the active theme, and multiplies its sizes by the DPI scale.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from typing import Any, Callable, Optional, Sequence

from PIL import Image, ImageDraw, ImageTk

_SS = 4


def mix(a: str, b: str, t: float) -> str:
    """Blend hex colour `a` toward `b` by `t` (0..1)."""
    ca = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb))


def luminance(c: str) -> float:
    vals = [int(c[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@lru_cache(maxsize=512)
def rounded_image(w: int, h: int, r: int, fill: str, outline: str, bg: str, line: int = 1) -> Image.Image:
    img = Image.new("RGB", (w * _SS, h * _SS), bg)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(
        [0, 0, w * _SS - 1, h * _SS - 1], radius=r * _SS, fill=fill,
        outline=outline or fill, width=line * _SS,
    )
    return img.resize((w, h), Image.Resampling.LANCZOS)


def render_logo(size: int, top: str = "#2C3240", bottom: str = "#15171C", bar: str = "#F1F3F6",
                cursor: str = "#7FA0DC") -> Image.Image:
    """The app icon: sound bars around a text cursor (voice becomes typing)."""
    big = max(256, size * 4)
    small = size <= 24
    grad = Image.new("RGB", (1, big))
    for y in range(big):
        grad.putpixel((0, y), tuple(int(mix(top, bottom, y / (big - 1))[i:i + 2], 16) for i in (1, 3, 5)))
    mask = Image.new("L", (big, big), 0)
    m = 0 if small else big * 0.03
    ImageDraw.Draw(mask).rounded_rectangle([m, m, big - 1 - m, big - 1 - m], radius=big * 0.235, fill=255)
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    img.paste(grad.resize((big, big)), (0, 0), mask)
    d = ImageDraw.Draw(img)
    if not small:
        d.rounded_rectangle([m, m, big - 1 - m, big - 1 - m], radius=big * 0.235, outline=mix(top, bar, 0.16), width=max(1, big // 110))
    w = big * (0.115 if small else 0.075)
    bars = ((-0.27, 0.28), (0.27, 0.28)) if small else ((-0.29, 0.15), (-0.165, 0.33), (0.165, 0.33), (0.29, 0.15))
    for dx, h in bars:
        x = big * (0.5 + dx)
        d.rounded_rectangle([x - w / 2, big * (0.5 - h / 2), x + w / 2, big * (0.5 + h / 2)], radius=w / 2, fill=bar)
    c, t, b, s = big / 2, big * 0.22, big * 0.78, big * (0.11 if small else 0.085)
    d.rounded_rectangle([c - w / 2, t, c + w / 2, b], radius=w / 2, fill=cursor)
    for y in (t, b - w * 0.8):
        d.rounded_rectangle([c - s, y, c + s, y + w * 0.8], radius=w * 0.4, fill=cursor)
    return img.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=64)
def nav_icon(name: str, size: int, color: str) -> Image.Image:
    """Small line icons for the sidebar, drawn on a 24-unit grid."""
    u = size * 4 / 24
    img = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    w = max(1, round(1.8 * u))

    def path(*pts: tuple[float, float]) -> None:
        d.line([(x * u, y * u) for x, y in pts], fill=color, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse([x * u - w / 2, y * u - w / 2, x * u + w / 2, y * u + w / 2], fill=color)

    def ring(x0: float, y0: float, x1: float, y1: float) -> None:
        d.ellipse([x0 * u, y0 * u, x1 * u, y1 * u], outline=color, width=w)

    if name == "home":
        path((3.5, 11.5), (12, 4), (20.5, 11.5))
        path((6, 10), (6, 20), (18, 20), (18, 10))
    elif name == "languages":
        ring(3, 3, 21, 21)
        ring(8, 3, 16, 21)
        path((4, 12), (20, 12))
    elif name == "tools":
        for x, h in ((4, 2), (8, 5), (12, 8.5), (16, 5), (20, 2)):
            path((x, 12 - h), (x, 12 + h))
    elif name == "rules":
        path((13, 3), (5.5, 13.5), (11.5, 13.5), (10.5, 21), (18.5, 10), (12.5, 10), (13, 3))
    else:
        for y, x in ((6, 15), (12, 8), (18, 13)):
            path((3.5, y), (20.5, y))
            d.ellipse([(x - 2.7) * u, (y - 2.7) * u, (x + 2.7) * u, (y + 2.7) * u], fill=color)
    return img.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=64)
def switch_image(w: int, h: int, on: bool, track: str, knob: str, outline: str, bg: str) -> Image.Image:
    img = Image.new("RGB", (w * _SS, h * _SS), bg)
    d = ImageDraw.Draw(img)
    W, H = w * _SS, h * _SS
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=H // 2, fill=track, outline=outline, width=_SS)
    pad = int(H * 0.17)
    x0 = W - H + pad if on else pad
    d.ellipse([x0, pad, x0 + H - 2 * pad - 1, H - pad - 1], fill=knob)
    return img.resize((w, h), Image.Resampling.LANCZOS)


class Kit:
    """Widget factory bound to one Tk root, palette and DPI scale."""

    def __init__(self, tk: Any, palette: dict[str, str], scale: float = 1.0, bangla: bool = False) -> None:
        self.tk = tk
        self.p = palette
        self.scale = max(1.0, float(scale))
        self.bangla = bangla

    # ── Metrics ─────────────────────────────────────────────────────────────

    def s(self, n: float) -> int:
        return max(1, round(n * self.scale)) if n else 0

    def font(self, size: int = 10, bold: bool = False, mono: bool = False) -> tuple:
        if mono:
            return ("Consolas" if sys.platform == "win32" else "DejaVu Sans Mono", size)
        if sys.platform == "win32":
            if self.bangla:
                return ("Nirmala UI", size, "bold") if bold else ("Nirmala UI", size)
            return ("Segoe UI Semibold" if bold else "Segoe UI", size)
        fam = "Helvetica Neue" if sys.platform == "darwin" else "Inter"
        return (fam, size, "bold") if bold else (fam, size)

    # ── Basic pieces ────────────────────────────────────────────────────────

    def frame(self, parent: Any, bg: Optional[str] = None) -> Any:
        return self.tk.Frame(parent, bg=bg or parent["bg"])

    def label(self, parent: Any, text: str = "", size: int = 10, bold: bool = False,
              fg: Optional[str] = None, wrap: bool = False, **kw: Any) -> Any:
        lbl = self.tk.Label(
            parent, text=text, font=self.font(size, bold), fg=fg or self.p["fg"],
            bg=parent["bg"], anchor="w", justify="left", bd=0, padx=0, pady=0, **kw,
        )
        if wrap:
            lbl.bind("<Configure>", lambda e: lbl.configure(wraplength=e.width) if e.width > 20 else None)
        return lbl

    def card(self, parent: Any, pad: int = 18, gap: int = 14, tint: bool = False) -> Any:
        """A rounded card. Returns the inner frame to put content in."""
        p, r = self.p, self.s(12)
        fill, line = p["card_bg"], p["card_border"]
        if tint:
            fill, line = mix(fill, p["accent"], 0.13), mix(line, p["accent"], 0.30)
        outer = self.tk.Frame(parent, bg=line)
        outer.pack(fill="x", pady=(0, self.s(gap)))
        inner = self.tk.Frame(outer, bg=fill, padx=self.s(pad), pady=self.s(pad - 4))
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        self.round_corners(outer, r, fill, line, parent["bg"])
        return inner

    def round_corners(self, outer: Any, r: int, fill: str, line: str, bg: str) -> list:
        """Overlay four corner images so a square Tk frame looks rounded."""
        full = rounded_image(r * 2 + 2, r * 2 + 2, r, fill, line, bg)
        n = r
        W = full.width
        boxes = {
            (0.0, 0.0, "nw"): (0, 0, n, n), (1.0, 0.0, "ne"): (W - n, 0, W, n),
            (0.0, 1.0, "sw"): (0, W - n, n, W), (1.0, 1.0, "se"): (W - n, W - n, W, W),
        }
        out = []
        for (rx, ry, anchor), box in boxes.items():
            im = ImageTk.PhotoImage(full.crop(box), master=outer)
            lb = self.tk.Label(outer, image=im, bd=0, highlightthickness=0, padx=0, pady=0)
            lb.image = im
            lb.place(relx=rx, rely=ry, anchor=anchor)
            lb.lift()
            out.append((lb, box))
        return out

    def separator(self, parent: Any, pady: int = 10) -> None:
        self.tk.Frame(parent, bg=self.p["card_border"], height=1).pack(fill="x", pady=self.s(pady))

    def button(self, parent: Any, text: str, command: Callable[[], Any], kind: str = "secondary",
               small: bool = False, **kw: Any) -> "Button":
        return Button(self, parent, text, command, kind, small, **kw)

    def switch(self, parent: Any, value: bool, on_change: Callable[[bool], Any]) -> "Switch":
        return Switch(self, parent, value, on_change)

    def entry(self, parent: Any, placeholder: str = "", value: str = "", width: int = 20) -> "Entry":
        return Entry(self, parent, placeholder, value, width)

    def segmented(self, parent: Any, options: Sequence[tuple[Any, str]], value: Any,
                  on_change: Callable[[Any], Any]) -> "Segmented":
        return Segmented(self, parent, options, value, on_change)

    def theme_picker(self, parent: Any, themes: Sequence[tuple[str, dict]], value: str, on_change: Callable[[str], Any]) -> Any:
        """Small previews of each theme; the chosen one has a ring."""
        box = self.frame(parent)
        w, h, r = self.s(112), self.s(66), self.s(9)
        for key, t in themes:
            cell = self.frame(box)
            cell.pack(side="left", padx=(0, self.s(10)))
            on = key == value
            im = Image.new("RGB", (w * 2, h * 2), cell["bg"])
            d = ImageDraw.Draw(im)
            d.rounded_rectangle([1, 1, w * 2 - 2, h * 2 - 2], radius=r * 2, fill=t["win_bg"],
                                outline=self.p["accent"] if on else self.p["card_border"], width=self.s(5 if on else 2))
            x, y, W, H = w * 0.18, h * 0.3, w * 2, h * 2
            d.rounded_rectangle([x, y, W * 0.30, H - y], radius=r, fill=t["sidebar_bg"], outline=t["card_border"])
            d.rounded_rectangle([W * 0.35, y, W - x, H - y], radius=r, fill=t["card_bg"], outline=t["card_border"])
            d.rounded_rectangle([W * 0.41, H * 0.30, W * 0.72, H * 0.37], radius=4, fill=t["fg"])
            d.rounded_rectangle([W * 0.41, H * 0.46, W * 0.80, H * 0.51], radius=3, fill=t["fg_muted"])
            d.rounded_rectangle([W * 0.41, H * 0.61, W * 0.60, H * 0.74], radius=8, fill=t["accent"])
            pic = ImageTk.PhotoImage(im.resize((w, h), Image.Resampling.LANCZOS), master=cell)
            b = self.tk.Label(cell, image=pic, bd=0, bg=cell["bg"], cursor="hand2", takefocus=1)
            b.image = pic
            b.pack()
            name = self.label(cell, t["label"], 9, fg=self.p["fg" if on else "fg_muted"])
            name.configure(anchor="center", cursor="hand2")
            name.pack(fill="x", pady=(self.s(5), 0))
            b.bind("<FocusIn>", lambda e, n=name: n.configure(fg=self.p["accent"]))
            b.bind("<FocusOut>", lambda e, n=name, on=on: n.configure(fg=self.p["fg" if on else "fg_muted"]))
            for widget, evs in ((b, ("<ButtonRelease-1>", "<Return>", "<space>")), (name, ("<ButtonRelease-1>",))):
                for ev in evs:
                    widget.bind(ev, lambda e, key=key: on_change(key))
        return box

    def dropdown(self, parent: Any, options: Sequence[tuple[Any, str]], value: Any,
                 on_change: Callable[[Any], Any], max_chars: int = 34) -> "Button":
        """A button that opens a themed menu; the button shows the current choice."""
        labels = dict(options)
        state = {"v": value}

        def short(t: str) -> str:
            return t if len(t) <= max_chars else t[: max_chars - 1] + "…"

        def pick(v: Any) -> None:
            state["v"] = v
            btn.set_text(short(labels[v]))
            on_change(v)

        def open_menu() -> None:
            m = self.menu(btn)
            for v, lab in options:
                m.add_command(label=("●  " if v == state["v"] else "     ") + lab, command=lambda v=v: pick(v))
            m.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height() + self.s(4))

        btn = Button(self, parent, short(labels.get(value, str(value))), open_menu, "secondary", False, chevron=True)
        return btn

    def menu(self, parent: Any) -> Any:
        p = self.p
        return self.tk.Menu(
            parent, tearoff=0, bg=p["card_bg"], fg=p["fg"], activebackground=p["accent"],
            activeforeground=p["accent_fg"], bd=1, relief="flat", font=self.font(10),
            activeborderwidth=self.s(3),
        )

    def row(self, parent: Any, title: str, desc: str = "") -> Any:
        """A settings row: title and description left, returned frame on the right."""
        line = self.frame(parent)
        line.pack(fill="x", pady=self.s(9))
        right = self.frame(line)
        right.pack(side="right", padx=(self.s(16), 0))
        left = self.frame(line)
        left.pack(side="left", fill="x", expand=True)
        self.label(left, title, wrap=True).pack(fill="x")
        if desc:
            self.label(left, desc, 9, fg=self.p["fg_muted"], wrap=True).pack(fill="x", pady=(self.s(2), 0))
        return right

    def toggle(self, parent: Any, title: str, desc: str, value: bool, on_change: Callable[[bool], Any]) -> "Switch":
        sw = self.switch(self.row(parent, title, desc), value, on_change)
        sw.pack()
        return sw

    def scroll_area(self, parent: Any) -> "ScrollArea":
        return ScrollArea(self, parent)


class Button:
    """Rounded button with hover, pressed, focus and disabled states."""

    def __new__(cls, kit: Kit, parent: Any, *args: Any, **kw: Any) -> Any:
        canvas = kit.tk.Canvas(parent, bd=0, highlightthickness=0, bg=parent["bg"], takefocus=1)
        obj = super().__new__(cls)
        obj.__init__(kit, parent, *args, _canvas=canvas, **kw)
        canvas.button = obj
        canvas.set_text = obj.set_text
        canvas.set_enabled = obj.set_enabled
        canvas.invoke = obj.invoke
        canvas.set_kind = obj.set_kind
        return canvas

    def __init__(self, kit: Kit, parent: Any, text: str, command: Callable[[], Any], kind: str = "secondary",
                 small: bool = False, chevron: bool = False, min_width: int = 0, align: str = "center", icon: str = "",
                 _canvas: Any = None) -> None:
        self.kit, self.c, self.text, self.command = kit, _canvas, text, command
        self.kind, self.small, self.chevron = kind, small, chevron
        self.min_width, self.align, self.icon = min_width, align, icon
        self.enabled, self.hover, self.down, self.focused = True, False, False, False
        c = self.c
        c.configure(cursor="hand2")
        c.bind("<Enter>", lambda e: self._set(hover=True))
        c.bind("<Leave>", lambda e: self._set(hover=False, down=False))
        c.bind("<ButtonPress-1>", lambda e: self._set(down=True))
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<FocusIn>", lambda e: self._set(focused=True))
        c.bind("<FocusOut>", lambda e: self._set(focused=False))
        c.bind("<Return>", lambda e: self.invoke())
        c.bind("<space>", lambda e: self.invoke())
        self._measure()
        self.draw()

    def _measure(self) -> None:
        from tkinter import font as tkfont

        k = self.kit
        self.fnt = k.font(9 if self.small else 10, self.kind == "primary")
        f = tkfont.Font(root=self.c, font=self.fnt)
        padx = k.s(10 if self.small else 14)
        self.h = f.metrics("linespace") + k.s(9 if self.small else (17 if self.icon else 13))
        self.w = max(k.s(self.min_width), f.measure(self.text) + 2 * padx + (k.s(16) if self.chevron else 0))
        self.padx = padx
        self.c.configure(width=self.w, height=self.h)

    def _colors(self) -> tuple[str, str, str]:
        p, bg = self.kit.p, self.c["bg"]
        if self.kind == "primary":
            fill, fg, line = p["accent"], p["accent_fg"], p["accent"]
        elif self.kind == "danger":
            fill, fg, line = p["btn_bg"], p["danger"], p["btn_bg"]
        elif self.kind == "ghost":
            fill, fg, line = bg, p["fg_muted"], bg
        elif self.kind == "selected":
            fill, fg, line = p["accent_soft"], p["fg"], p["accent_soft"]
        else:
            fill, fg, line = p["btn_bg"], p["fg"], mix(p["btn_bg"], p["fg"], 0.10)
        if not self.enabled:
            return mix(fill, bg, 0.5), mix(fg, bg, 0.55), mix(line, bg, 0.5)
        if self.down:
            fill = mix(fill, p["fg"], 0.16)
        elif self.hover:
            fill = mix(fill, p["fg"], 0.08)
            fg = p["fg"] if self.kind == "ghost" else fg
        if self.focused:
            line = p["accent"] if self.kind != "primary" else p["fg"]
        return fill, fg, line

    def draw(self) -> None:
        k, c = self.kit, self.c
        fill, fg, line = self._colors()
        c.delete("all")
        self.img = ImageTk.PhotoImage(rounded_image(self.w, self.h, k.s(9), fill, line, c["bg"]), master=c)
        c.create_image(0, 0, anchor="nw", image=self.img)
        cy = self.h // 2
        if self.icon:
            tint = k.p["fg"] if self.kind == "selected" else fg
            self.icon_img = ImageTk.PhotoImage(nav_icon(self.icon, k.s(17), tint), master=c)
            c.create_image(self.padx, cy, anchor="w", image=self.icon_img)
            c.create_text(self.padx + k.s(28), cy, text=self.text, fill=fg, font=self.fnt, anchor="w")
        elif self.align == "left" or self.chevron:
            c.create_text(self.padx, cy, text=self.text, fill=fg, font=self.fnt, anchor="w")
        else:
            c.create_text(self.w // 2, cy, text=self.text, fill=fg, font=self.fnt)
        if self.chevron:
            x, a = self.w - self.padx - k.s(4), k.s(4)
            c.create_line(x - a, cy - a // 2, x, cy + a // 2, x + a, cy - a // 2, fill=k.p["fg_muted"], width=k.s(1.5))

    def _set(self, **kw: Any) -> None:
        for key, v in kw.items():
            setattr(self, key, v)
        if self.c.winfo_exists():
            self.draw()

    def _release(self, e: Any) -> None:
        was = self.down
        self._set(down=False)
        if was and 0 <= e.x <= self.w and 0 <= e.y <= self.h:
            self.invoke()

    def invoke(self) -> None:
        if self.enabled:
            self.command()

    def set_text(self, text: str) -> None:
        self.text = text
        self._measure()
        self.draw()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self._measure()
        self.draw()

    def set_enabled(self, on: bool) -> None:
        self.enabled = bool(on)
        self.c.configure(cursor="hand2" if on else "arrow")
        self.draw()


class Switch:
    """On/off switch that flips in place, so the page never has to redraw or jump."""

    def __new__(cls, kit: Kit, parent: Any, value: bool, on_change: Callable[[bool], Any]) -> Any:
        w, h = kit.s(40), kit.s(22)
        c = kit.tk.Canvas(parent, width=w, height=h, bd=0, highlightthickness=0, bg=parent["bg"],
                          cursor="hand2", takefocus=1)
        c.value, c.focused = bool(value), False
        p = kit.p

        def draw() -> None:
            on = c.value
            track = p["switch_on"] if on else p["input_bg"]
            knob = p["switch_knob"] if on else p["fg_muted"]
            line = p["fg"] if c.focused else (track if on else p["fg_subtle"])
            c.img = ImageTk.PhotoImage(switch_image(w, h, on, track, knob, line, c["bg"]), master=c)
            c.delete("all")
            c.create_image(0, 0, anchor="nw", image=c.img)

        def flip(_e: Any = None) -> None:
            c.value = not c.value
            draw()
            on_change(c.value)

        def focus(v: bool) -> None:
            c.focused = v
            if c.winfo_exists():
                draw()

        def set_value(v: bool) -> None:
            c.value = bool(v)
            draw()

        c.bind("<ButtonRelease-1>", flip)
        c.bind("<space>", flip)
        c.bind("<Return>", flip)
        c.bind("<FocusIn>", lambda e: focus(True))
        c.bind("<FocusOut>", lambda e: focus(False))
        c.flip, c.set_value = flip, set_value
        draw()
        return c


class Entry:
    """Text field with a real placeholder (never saved as a value) and a focus ring."""

    def __new__(cls, kit: Kit, parent: Any, placeholder: str, value: str, width: int) -> Any:
        p = kit.p
        r = kit.s(7)
        line = mix(p["card_border"], p["fg"], 0.12)
        box = kit.tk.Frame(parent, bg=line)
        inner = kit.tk.Frame(box, bg=p["input_bg"])
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        ent = kit.tk.Entry(
            inner, width=width, bg=p["input_bg"], fg=p["fg"], insertbackground=p["fg"], bd=0,
            highlightthickness=0, relief="flat", font=kit.font(10),
            selectbackground=p["accent"], selectforeground=p["accent_fg"],
        )
        ent.pack(fill="x", expand=True, padx=kit.s(10), pady=kit.s(7))
        hint = kit.tk.Label(inner, text=placeholder, font=kit.font(10), fg=p["fg_subtle"], bg=p["input_bg"],
                            bd=0, padx=0, pady=0, cursor="xterm")
        hint.bind("<Button-1>", lambda e: ent.focus_set())
        corners = kit.round_corners(box, r, p["input_bg"], line, parent["bg"])

        def paint(color: str) -> None:
            box.configure(bg=color)
            full = rounded_image(r * 2 + 2, r * 2 + 2, r, p["input_bg"], color, parent["bg"])
            for lb, b in corners:
                lb.image = ImageTk.PhotoImage(full.crop(b), master=box)
                lb.configure(image=lb.image)

        def sync(_e: Any = None) -> None:
            if ent.get():
                hint.place_forget()
            else:
                hint.place(x=kit.s(11), rely=0.5, anchor="w")

        ent.insert(0, value)
        sync()
        ent.bind("<KeyRelease>", sync, add="+")
        ent.bind("<FocusIn>", lambda e: paint(p["accent"] if p["accent"] != p["fg"] else p["fg_muted"]), add="+")
        ent.bind("<FocusOut>", lambda e: (sync(), paint(line)), add="+")
        box.entry = ent
        box.get = lambda: ent.get().strip()

        def set_value(v: str) -> None:
            ent.delete(0, "end")
            ent.insert(0, v)
            sync()

        box.set = set_value
        return box


class Segmented:
    """A group of choices where exactly one is selected."""

    def __new__(cls, kit: Kit, parent: Any, options: Sequence[tuple[Any, str]], value: Any,
                on_change: Callable[[Any], Any]) -> Any:
        from tkinter import font as tkfont

        p = kit.p
        fnt = kit.font(10)
        f = tkfont.Font(root=parent, font=fnt)
        widths = [f.measure(lab) + kit.s(24) for _, lab in options]
        h = f.metrics("linespace") + kit.s(13)
        pad = kit.s(3)
        W = sum(widths) + 2 * pad
        c = kit.tk.Canvas(parent, width=W, height=h, bd=0, highlightthickness=0, bg=parent["bg"],
                          cursor="hand2", takefocus=1)
        c.value, c.hover, c.focused = value, None, False
        track = p["input_bg"]
        light = int(p["win_bg"][1:3], 16) > 128
        pick = p["card_bg"] if light else mix(p["btn_bg"], p["fg"], 0.10)

        def draw() -> None:
            c.delete("all")
            line = p["accent"] if c.focused else mix(p["card_border"], p["fg"], 0.06)
            c.bgimg = ImageTk.PhotoImage(rounded_image(W, h, kit.s(8), track, line, c["bg"]), master=c)
            c.create_image(0, 0, anchor="nw", image=c.bgimg)
            x = pad
            for (v, lab), w in zip(options, widths):
                sel = v == c.value
                if sel:
                    c.selimg = ImageTk.PhotoImage(
                        rounded_image(w, h - 2 * pad, kit.s(6), pick, mix(pick, p["fg"], 0.12), track), master=c)
                    c.create_image(x, pad, anchor="nw", image=c.selimg)
                fg = p["fg"] if sel else (p["fg"] if c.hover == v else p["fg_muted"])
                c.create_text(x + w // 2, h // 2, text=lab, fill=fg, font=fnt)
                x += w

        def at(ex: int) -> Any:
            x = pad
            for (v, _), w in zip(options, widths):
                if x <= ex < x + w:
                    return v
                x += w
            return None

        def choose(v: Any) -> None:
            if v is None or v == c.value:
                return
            c.value = v
            draw()
            on_change(v)

        def step(d: int) -> None:
            vals = [v for v, _ in options]
            i = vals.index(c.value) if c.value in vals else 0
            choose(vals[max(0, min(len(vals) - 1, i + d))])

        def setattr_draw(name: str, v: Any) -> None:
            if getattr(c, name) != v:
                setattr(c, name, v)
                if c.winfo_exists():
                    draw()

        c.bind("<ButtonRelease-1>", lambda e: choose(at(e.x)))
        c.bind("<Motion>", lambda e: setattr_draw("hover", at(e.x)))
        c.bind("<Leave>", lambda e: setattr_draw("hover", None))
        c.bind("<Left>", lambda e: step(-1))
        c.bind("<Right>", lambda e: step(1))
        c.bind("<FocusIn>", lambda e: setattr_draw("focused", True))
        c.bind("<FocusOut>", lambda e: setattr_draw("focused", False))
        c.choose = choose
        draw()
        return c


class ScrollArea:
    """Vertical scroll area with a slim scrollbar that hides when everything fits."""

    def __init__(self, kit: Kit, parent: Any) -> None:
        self.kit = kit
        bg = parent["bg"]
        self.outer = kit.tk.Frame(parent, bg=bg)
        self.canvas = kit.tk.Canvas(self.outer, bg=bg, highlightthickness=0, bd=0, yscrollincrement=1)
        self.bar = kit.tk.Canvas(self.outer, width=kit.s(10), bg=bg, highlightthickness=0, bd=0)
        self.bar.pack(side="right", fill="y", padx=(0, kit.s(3)), pady=kit.s(6))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = kit.tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self._first, self._last, self._grab, self._hover = 0.0, 1.0, None, False
        self.body.bind("<Configure>", lambda e: self._region())
        self.canvas.bind("<Configure>", self._on_size)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        b = self.bar
        b.bind("<ButtonPress-1>", self._press)
        b.bind("<B1-Motion>", self._drag)
        b.bind("<ButtonRelease-1>", lambda e: setattr(self, "_grab", None))
        b.bind("<Enter>", lambda e: self._set_hover(True))
        b.bind("<Leave>", lambda e: self._set_hover(False))
        b.bind("<Configure>", lambda e: self._draw())

    def _region(self) -> None:
        h = max(self.body.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), h))

    def _on_size(self, e: Any) -> None:
        self.canvas.itemconfig(self._win, width=e.width)
        self._region()

    def _on_scroll(self, first: str, last: str) -> None:
        self._first, self._last = float(first), float(last)
        self._draw()

    def _set_hover(self, v: bool) -> None:
        self._hover = v
        self._draw()

    def _draw(self) -> None:
        b, k = self.bar, self.kit
        b.delete("all")
        if self._last - self._first >= 0.999:
            return
        H, w = b.winfo_height(), k.s(6)
        size = max(k.s(32), int(H * (self._last - self._first)))
        room = H - size
        span = max(1e-6, 1 - (self._last - self._first))
        y = int(room * self._first / span)
        col = mix(k.p["win_bg"], k.p["fg"], 0.38 if self._hover or self._grab is not None else 0.22)
        self._thumb = (y, size, room, span)
        self.img = ImageTk.PhotoImage(rounded_image(w, size, w // 2, col, col, b["bg"]), master=b)
        b.create_image(k.s(2), y, anchor="nw", image=self.img)

    def _press(self, e: Any) -> None:
        if self._last - self._first >= 0.999:
            return
        y, size, _, _ = self._thumb
        self._grab = e.y - y if y <= e.y <= y + size else size // 2
        self._drag(e)

    def _drag(self, e: Any) -> None:
        if self._grab is None:
            return
        _, _, room, span = self._thumb
        self.canvas.yview_moveto(max(0.0, min(1.0, (e.y - self._grab) / max(1, room))) * span)

    def wheel(self, pixels: int) -> None:
        if self._last - self._first < 0.999:
            self.canvas.yview_scroll(pixels, "units")

    @property
    def offset(self) -> float:
        return self.canvas.canvasy(0)

    def restore(self, offset: float) -> None:
        self.canvas.update_idletasks()
        self._region()
        total = max(1, self.body.winfo_reqheight())
        self.canvas.yview_moveto(max(0.0, offset) / max(total, self.canvas.winfo_height()))
