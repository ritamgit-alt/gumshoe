"""Draw the DEV cover image (1000x420): a noir title card and a trace card
under a magnifying glass.

    python scripts/make_cover.py

Drawn at 2x and scaled down, so edges stay crisp. Only macOS system fonts.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, S = 1000, 420, 2
OUT = Path(__file__).resolve().parent.parent / "assets" / "cover.png"
SUP = "/System/Library/Fonts/Supplemental/"
SYS = "/System/Library/Fonts/"

BG_TOP, BG_BOTTOM = (12, 15, 26), (22, 20, 34)
PAPER = (244, 238, 226)
MUTED = (150, 154, 172)
AMBER = (240, 178, 64)
CARD, CARD_LINE = (17, 21, 38), (44, 50, 78)
VIOLET, PINK, TEAL, RED = (124, 98, 255), (226, 76, 160), (62, 196, 170), (239, 74, 74)


def f(path: str, size: float, index: int = 0) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, int(size * S), index=index)


def p(*v: float) -> tuple[int, ...]:
    return tuple(int(x * S) for x in v)


def spaced(d: ImageDraw.ImageDraw, xy, text, font, fill, track: float) -> float:
    """Letter-spaced text; returns the end x (in 1x units)."""
    x, y = xy
    for ch in text:
        d.text(p(x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) / S + track
    return x - track


def background() -> Image.Image:
    img = Image.new("RGB", p(W, H))
    d = ImageDraw.Draw(img)
    for y in range(H * S):
        t = y / (H * S)
        d.line([(0, y), (W * S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)))
    # A warm spotlight from the upper left, like a desk lamp.
    glow = Image.new("L", p(W, H), 0)
    ImageDraw.Draw(glow).ellipse(p(-260, -300, 560, 380), fill=120)
    glow = glow.filter(ImageFilter.GaussianBlur(110 * S))
    img = Image.composite(Image.new("RGB", img.size, (70, 52, 30)), img, glow)
    # Venetian-blind light across the right half: the noir cliché, kept faint.
    blinds = Image.new("L", p(W, H), 0)
    bd = ImageDraw.Draw(blinds)
    for i in range(14):
        y0 = -120 + i * 44
        bd.polygon(p(430, y0, W + 80, y0 - 150, W + 80, y0 - 130, 430, y0 + 20), fill=26)
    blinds = blinds.filter(ImageFilter.GaussianBlur(6 * S))
    img = Image.composite(Image.new("RGB", img.size, (120, 110, 150)), img, blinds)
    # Film grain.
    rng = random.Random(7)
    noise = Image.frombytes("L", img.size, bytes(rng.randrange(0, 256) for _ in range(img.size[0] * img.size[1])))
    noise = noise.point(lambda v: 128 + (v - 128) // 9)
    return Image.blend(img, Image.merge("RGB", (noise,) * 3), 0.06)


def title_block(img: Image.Image) -> None:
    d = ImageDraw.Draw(img)
    x = 56
    # Event label.
    lab = f(SYS + "Avenir Next.ttc", 11.5, 2)
    end = spaced(d, (x + 14, 55), "SENTRY AGENT TRACING CHALLENGE", lab, AMBER, 1.6)
    d.rounded_rectangle(p(x, 48, end + 14, 73), radius=13 * S, outline=AMBER, width=int(1.2 * S))
    # Title.
    d.text(p(x - 2, 66), "GUMSHOE", font=f(SUP + "Futura.ttc", 106, 4), fill=PAPER)
    d.rectangle(p(x, 196, x + 56, 199), fill=AMBER)
    # Headline.
    it = f(SUP + "Didot.ttc", 32, 1)
    d.text(p(x, 212), "The detective agent that", font=it, fill=PAPER)
    d.text(p(x, 251), "never arrested anyone.", font=it, fill=PAPER)
    # Subline.
    d.text(p(x, 306), "What the traces showed, and the bugs they caught.",
           font=f(SYS + "Avenir Next.ttc", 15, 5), fill=MUTED)
    # Footer facts.
    mono = f(SYS + "Menlo.ttc", 11.5)
    fx = x
    for i, chip in enumerate(["qwen3:8b · local", "invoke_agent", "chat", "execute_tool"]):
        w = mono.getlength(chip) / S
        d.rounded_rectangle(p(fx, 348, fx + w + 18, 370), radius=6 * S, fill=(30, 34, 54),
                            outline=(52, 58, 88), width=S)
        d.text(p(fx + 9, 352), chip, font=mono, fill=(196, 200, 220) if i == 0 else MUTED)
        fx += w + 26


ROWS = [  # depth, label, start, width (0..1 of the timeline), colour, error
    (0, "gumshoe.case", 0.00, 1.00, AMBER, False),
    (1, "invoke_agent Detective", 0.01, 0.98, VIOLET, False),
    (2, "chat", 0.01, 0.10, PINK, False),
    (2, "execute_tool inspect_room", 0.11, 0.02, TEAL, False),
    (2, "chat", 0.13, 0.12, PINK, False),
    (2, "execute_tool send_to_lab", 0.25, 0.10, TEAL, False),
    (3, "invoke_agent Forensics Lab", 0.255, 0.09, VIOLET, False),
    (2, "chat", 0.36, 0.16, PINK, False),
    (2, "execute_tool accuse", 0.52, 0.02, RED, True),
    (2, "chat", 0.55, 0.12, PINK, False),
    (2, "execute_tool accuse", 0.67, 0.02, RED, True),
    (2, "chat", 0.70, 0.14, PINK, False),
    (2, "execute_tool accuse", 0.84, 0.02, RED, True),
]
CX0, CY0, CX1, CY1 = 548, 44, 958, 380      # card
TL0, TL1 = 760, 942                         # timeline x-range
ROW0, ROWH = 92, 20.5


def trace_card(img: Image.Image) -> None:
    # Soft shadow.
    sh = Image.new("L", img.size, 0)
    ImageDraw.Draw(sh).rounded_rectangle(p(CX0 + 6, CY0 + 14, CX1 + 6, CY1 + 18), radius=20 * S, fill=170)
    sh = sh.filter(ImageFilter.GaussianBlur(16 * S))
    img.paste(Image.new("RGB", img.size, (4, 5, 10)), (0, 0), sh)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(p(CX0, CY0, CX1, CY1), radius=18 * S, fill=CARD, outline=CARD_LINE, width=S)
    # Header.
    for i, c in enumerate([(239, 94, 90), (240, 178, 64), (84, 196, 120)]):
        d.ellipse(p(CX0 + 18 + i * 16, CY0 + 17, CX0 + 28 + i * 16, CY0 + 27), fill=c)
    mono = f(SYS + "Menlo.ttc", 11)
    d.text(p(CX0 + 76, CY0 + 14), "trace · case 0007: The Final Toast", font=mono, fill=MUTED)
    d.line(p(CX0, CY0 + 38, CX1, CY0 + 38), fill=CARD_LINE, width=S)
    # Grid lines.
    for k in range(5):
        gx = TL0 + (TL1 - TL0) * k / 4
        d.line(p(gx, ROW0 - 6, gx, CY1 - 14), fill=(30, 35, 58), width=S)
    # Rows.
    small = f(SYS + "Menlo.ttc", 10.5)
    for r, (depth, label, start, width, col, err) in enumerate(ROWS):
        y = ROW0 + r * ROWH
        lx = CX0 + 18 + depth * 13
        if depth:
            d.line(p(lx - 8, y + 2, lx - 8, y + 8, lx - 3, y + 8), fill=(70, 76, 108), width=S)
        d.text(p(lx, y), label, font=small, fill=(232, 120, 120) if err else (205, 208, 226))
        bx0 = TL0 + (TL1 - TL0) * start
        bx1 = max(bx0 + 5, bx0 + (TL1 - TL0) * width)
        d.rounded_rectangle(p(bx0, y + 2, bx1, y + 12), radius=3 * S, fill=col)
        if err:
            d.text(p(bx1 + 5, y - 1), "✕", font=f(SYS + "Menlo.ttc", 10.5, 1), fill=RED)


def magnifier(img: Image.Image) -> None:
    """A lens over the failed accuse calls, showing them enlarged."""
    cx, cy, r, zoom = 876, 300, 60, 1.35
    src_r = r / zoom
    box = p(cx - src_r, cy - src_r, cx + src_r, cy + src_r)
    lens = img.crop(box).resize(p(2 * r, 2 * r), Image.LANCZOS)
    lens = Image.blend(lens, Image.new("RGB", lens.size, (40, 44, 70)), 0.12)
    mask = Image.new("L", lens.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, *lens.size), fill=255)
    # Handle first, so the rim sits on top of it.
    d = ImageDraw.Draw(img)
    a = math.radians(40)
    hx0, hy0 = cx + (r + 4) * math.cos(a), cy + (r + 4) * math.sin(a)
    hx1, hy1 = cx + (r + 70) * math.cos(a), cy + (r + 70) * math.sin(a)
    d.line(p(hx0, hy0, hx1, hy1), fill=(52, 34, 22), width=int(17 * S))
    d.line(p(hx0, hy0, hx1, hy1), fill=(92, 60, 36), width=int(12 * S))
    img.paste(lens, p(cx - r, cy - r), mask)
    # Glass sheen.
    sheen = Image.new("L", img.size, 0)
    ImageDraw.Draw(sheen).ellipse(p(cx - r * 0.75, cy - r * 0.85, cx + r * 0.15, cy - r * 0.2), fill=18)
    sheen = sheen.filter(ImageFilter.GaussianBlur(8 * S))
    img.paste(Image.new("RGB", img.size, (255, 255, 255)), (0, 0), sheen)
    d = ImageDraw.Draw(img)
    d.ellipse(p(cx - r - 5, cy - r - 5, cx + r + 5, cy + r + 5), outline=(120, 86, 34), width=int(9 * S))
    d.ellipse(p(cx - r - 5, cy - r - 5, cx + r + 5, cy + r + 5), outline=AMBER, width=int(3.5 * S))


def main() -> None:
    img = background()
    title_block(img)
    trace_card(img)
    magnifier(img)
    img = img.resize((W, H), Image.LANCZOS)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, optimize=True)
    print(OUT)


if __name__ == "__main__":
    main()
