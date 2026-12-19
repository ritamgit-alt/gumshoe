"""Draw the DEV cover image (1000x420): a flat, print-style layout around a
real Sentry screenshot from the project.

    python scripts/make_cover.py

Flat colours, a hard offset shadow, a highlighter swipe, masking tape and a
rubber stamp. Drawn at 2x and scaled down. Only macOS system fonts.
"""

from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H, S = 1000, 420, 2
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "cover.png"
SHOT = ROOT / "assets" / "screens" / "04-rookie-error-wall.png"
SUP = "/System/Library/Fonts/Supplemental/"
SYS = "/System/Library/Fonts/"

PAPER = (241, 235, 222)
INK = (22, 22, 24)
YELLOW = (255, 208, 40)
RED = (200, 36, 36)
rng = random.Random(1937)


def f(path: str, size: float, index: int = 0) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, int(size * S), index=index)


def p(*v: float) -> tuple[int, ...]:
    return tuple(int(x * S) for x in v)


def paper() -> Image.Image:
    img = Image.new("RGB", p(W, H), PAPER)
    noise = Image.effect_noise(p(W, H), 40).point(lambda v: 128 + (v - 128) // 6)
    return Image.blend(img, Image.merge("RGB", (noise,) * 3), 0.05)


def highlight(img: Image.Image, x0: float, y0: float, x1: float, y1: float) -> Image.Image:
    """A marker swipe: slightly tilted, ragged edges, multiplied onto the page."""
    layer = Image.new("RGB", img.size, (255, 255, 255))
    n = 14
    top = [(x0 + i * (x1 - x0) / n, y0 + rng.uniform(-1.5, 1.5) - i * 0.3) for i in range(n + 1)]
    bot = [(x1 - i * (x1 - x0) / n, y1 + rng.uniform(-1.5, 1.5) - (n - i) * 0.3) for i in range(n + 1)]
    pts = top + [(x1 + 5, (y0 + y1) / 2 - 3)] + bot + [(x0 - 4, (y0 + y1) / 2 + 2)]
    ImageDraw.Draw(layer).polygon([(x * S, y * S) for x, y in pts], fill=YELLOW)
    layer = layer.filter(ImageFilter.GaussianBlur(0.6 * S))
    return ImageChops.multiply(img, layer)


def text_block(img: Image.Image) -> Image.Image:
    x = 50
    head = f(SUP + "Futura.ttc", 68, 4)
    # Highlighter first, so the ink sits on top of it.
    img = highlight(img, x - 6, 216, x + head.getlength("ANYONE.") / S + 8, 262)
    d = ImageDraw.Draw(img)

    d.text(p(x, 40), "CASE FILE  /  SENTRY AGENT TRACING CHALLENGE",
           font=f(SYS + "Menlo.ttc", 11.5, 1), fill=INK)
    d.line(p(x, 60, 512, 60), fill=INK, width=int(1.5 * S))

    for t, y in [("MY AGENT", 70), ("NEVER ARRESTED", 134), ("ANYONE.", 198)]:
        d.text(p(x - 2, y), t, font=head, fill=INK)

    it = f(SUP + "Georgia Italic.ttf", 18.5)
    d.text(p(x, 286), "What Sentry's traces showed me, and the", font=it, fill=INK)
    d.text(p(x, 311), "bugs they caught in my own code.", font=it, fill=INK)

    d.line(p(x, 362, 512, 362), fill=INK, width=S)
    d.text(p(x, 371), "GUMSHOE", font=f(SYS + "Menlo.ttc", 11, 1), fill=INK)
    d.text(p(x + 66, 371), "a detective agent  ·  qwen3:8b on a laptop",
           font=f(SYS + "Menlo.ttc", 11), fill=(80, 80, 86))
    return img


def screenshot_card(img: Image.Image) -> None:
    # The detail panel from a real trace: a failed accuse call, its KeyError,
    # and the arguments that caused it.
    shot = Image.open(SHOT).convert("RGB").crop((728, 228, 1194, 722))
    cw = 350
    shot = shot.resize((cw * S, round(shot.height * cw / shot.width) * S), Image.LANCZOS)
    shot = ImageOps.expand(shot, border=2 * S, fill=INK)
    # Hard offset shadow, no blur.
    card = Image.new("RGBA", (shot.width + 10 * S, shot.height + 10 * S), (0, 0, 0, 0))
    ImageDraw.Draw(card).rectangle((10 * S, 10 * S, card.width, card.height), fill=INK + (255,))
    card.paste(shot, (0, 0))
    card = card.rotate(2.2, resample=Image.BICUBIC, expand=True)
    img.paste(card, p(588, 22), card)
    # A strip of masking tape on the top edge.
    tape = Image.new("RGBA", p(96, 26), (232, 222, 186, 215))
    tape = tape.rotate(-6, resample=Image.BICUBIC, expand=True)
    img.paste(tape, p(722, 10), tape)


def stamp(img: Image.Image) -> None:
    """A red rubber stamp with uneven ink."""
    sw, sh = 250, 76
    layer = Image.new("L", p(sw, sh), 0)
    d = ImageDraw.Draw(layer)
    d.rectangle(p(4, 4, sw - 4, sh - 4), outline=255, width=int(4.5 * S))
    d.rectangle(p(11, 11, sw - 11, sh - 11), outline=255, width=int(1.5 * S))
    font = f(SUP + "Futura.ttc", 42, 4)
    d.text(p((sw - font.getlength("UNSOLVED") / S) / 2, 9), "UNSOLVED", font=font, fill=255)
    speck = Image.effect_noise(layer.size, 60).filter(ImageFilter.GaussianBlur(0.5 * S))
    speck = speck.point(lambda v: 0 if v < 104 else 255)
    layer = Image.composite(layer, Image.new("L", layer.size, 0), speck)
    layer = layer.point(lambda v: int(v * 0.96)).rotate(-9, resample=Image.BICUBIC, expand=True)
    img.paste(Image.new("RGB", layer.size, RED), p(546, 250), layer)


def main() -> None:
    img = text_block(paper())
    screenshot_card(img)
    stamp(img)
    img.resize((W, H), Image.LANCZOS).save(OUT, optimize=True)
    print(OUT)


if __name__ == "__main__":
    main()
