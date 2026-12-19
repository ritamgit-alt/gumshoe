"""Draw the DEV cover image (1000x420) as a detective's corkboard.

    python scripts/make_cover.py

Everything is drawn with small imperfections on purpose (wobbly lines,
rotated cards, paper grain, tape, a coffee ring) so it reads as a desk, not a
template.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

W, H, S = 1000, 420, 2
OUT = Path(__file__).resolve().parent.parent / "assets" / "cover.png"
SUP = "/System/Library/Fonts/Supplemental/"
SYS = "/System/Library/Fonts/"
rng = random.Random(1937)

INK = (32, 34, 44)
PENCIL = (70, 72, 80)
RED = (178, 34, 38)
BLUE_LINE = (150, 180, 220)


def font(path: str, size: float, index: int = 0) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, int(size * S), index=index)


TYPE = lambda s: font(SYS + "Supplemental/AmericanTypewriter.ttc" if False else SUP + "AmericanTypewriter.ttc", s)  # noqa: E731
TYPE_B = lambda s: font(SUP + "AmericanTypewriter.ttc", s, 2)  # noqa: E731
HAND = lambda s: font(SUP + "Bradley Hand Bold.ttf", s)  # noqa: E731
MARKER = lambda s: font(SYS + "MarkerFelt.ttc", s, 1)  # noqa: E731
STAMP = lambda s: font(SUP + "DIN Condensed Bold.ttf", s)  # noqa: E731


# ---------------------------------------------------------------- helpers

def inked(base: Image.Image) -> ImageDraw.ImageDraw:
    """A drawing surface whose semi-transparent ink blends onto `base` when
    committed (Pillow overwrites alpha when drawing straight onto RGBA)."""
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.commit = lambda: base.alpha_composite(layer)  # type: ignore[attr-defined]
    return draw


def noise_layer(size: tuple[int, int], amount: int, seed: int) -> Image.Image:
    r = random.Random(seed)
    small = Image.new("L", (size[0] // 3, size[1] // 3))
    small.putdata([128 + r.randint(-amount, amount) for _ in range(small.width * small.height)])
    return small.resize(size, Image.BILINEAR)


def grain(img: Image.Image, amount: int, seed: int) -> Image.Image:
    n = noise_layer(img.size, amount, seed).convert("RGB")
    return ImageChops.overlay(img.convert("RGB"), n).convert("RGBA") if img.mode == "RGBA" else ImageChops.overlay(img, n)


def wobble(points: list[tuple[float, float]], amp: float = 1.2, step: float = 10) -> list[tuple[float, float]]:
    out = []
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        n = max(2, int(math.hypot(x2 - x1, y2 - y1) / (step * S)))
        for i in range(n):
            t = i / n
            out.append((x1 + (x2 - x1) * t + rng.uniform(-amp, amp) * S,
                        y1 + (y2 - y1) * t + rng.uniform(-amp, amp) * S))
    out.append(points[-1])
    return out


def hand_line(d: ImageDraw.ImageDraw, pts, fill, width=2.0, amp=1.0):
    d.line(wobble([(x * S, y * S) for x, y in pts], amp), fill=fill, width=int(width * S), joint="curve")


def hand_rect(d, x0, y0, x1, y1, fill, width=1.6, amp=0.9):
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        ext = rng.uniform(1, 4)
        ax, ay = a
        bx, by = b
        dx, dy = (bx - ax), (by - ay)
        ln = math.hypot(dx, dy) or 1
        hand_line(d, [(ax - dx / ln * ext, ay - dy / ln * ext), (bx + dx / ln * ext, by + dy / ln * ext)],
                  fill, width, amp)


def paste_rotated(base: Image.Image, layer: Image.Image, center: tuple[float, float], angle: float,
                  shadow: bool = True) -> None:
    rot = layer.rotate(angle, expand=True, resample=Image.BICUBIC)
    x = int(center[0] * S - rot.width / 2)
    y = int(center[1] * S - rot.height / 2)
    if shadow:
        sh = Image.new("RGBA", rot.size, (0, 0, 0, 0))
        sh.putalpha(rot.split()[3].point(lambda a: int(a * 0.45)))
        sh = sh.filter(ImageFilter.GaussianBlur(5 * S))
        base.alpha_composite(sh, (x + 4 * S, y + 6 * S))
    base.alpha_composite(rot, (x, y))


def card(w: int, h: int, color: tuple[int, int, int], seed: int, torn_bottom: bool = False) -> Image.Image:
    c = Image.new("RGBA", (w * S, h * S), color + (255,))
    c = grain(c, 10, seed)
    if torn_bottom:
        mask = Image.new("L", c.size, 255)
        md = ImageDraw.Draw(mask)
        pts = [(0, c.height)]
        x = 0
        r = random.Random(seed)
        while x < c.width:
            pts.append((x, c.height - r.randint(2, 9) * S))
            x += r.randint(4, 12) * S
        pts += [(c.width, c.height)]
        md.polygon(pts, fill=0)
        c.putalpha(mask)
    return c


def tape(w: int, h: int, seed: int) -> Image.Image:
    t = Image.new("RGBA", (w * S, h * S), (232, 222, 190, 175))
    mask = Image.new("L", t.size, 0)
    md = ImageDraw.Draw(mask)
    r = random.Random(seed)
    left = [(r.randint(0, 3) * S, y) for y in range(0, t.height + 1, 3 * S)]
    right = [(t.width - r.randint(0, 3) * S, y) for y in range(t.height, -1, -3 * S)]
    md.polygon(left + right, fill=175)
    t.putalpha(mask)
    return t


def pin(d: ImageDraw.ImageDraw, x: float, y: float, color=(196, 40, 40)) -> None:
    d.ellipse([(x - 7) * S, (y - 7) * S, (x + 9) * S, (y + 9) * S], fill=(0, 0, 0, 70))
    d.ellipse([(x - 7) * S, (y - 8) * S, (x + 7) * S, (y + 6) * S], fill=color + (255,))
    d.ellipse([(x - 3) * S, (y - 5) * S, (x + 1) * S, (y - 1) * S], fill=(255, 255, 255, 150))


def string(d: ImageDraw.ImageDraw, a, b, sag=14) -> None:
    (x1, y1), (x2, y2) = a, b
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + sag
    pts = [((1 - t) ** 2 * x1 + 2 * (1 - t) * t * mx + t ** 2 * x2,
            (1 - t) ** 2 * y1 + 2 * (1 - t) * t * my + t ** 2 * y2) for t in [i / 40 for i in range(41)]]
    d.line([(x * S, (y + 2) * S) for x, y in pts], fill=(0, 0, 0, 60), width=3 * S)
    d.line([(x * S, y * S) for x, y in pts], fill=(170, 24, 30, 255), width=int(2.8 * S))


# ---------------------------------------------------------------- cork

img = Image.new("RGBA", (W * S, H * S), (150, 108, 68, 255))
cd = ImageDraw.Draw(img)
for _ in range(9000):
    x, y = rng.randint(0, W * S), rng.randint(0, H * S)
    r = rng.choice([1, 1, 2, 2, 3]) * S / 2
    tone = rng.choice([(118, 82, 48), (176, 132, 88), (98, 66, 38), (188, 146, 100)])
    cd.ellipse([x - r, y - r, x + r, y + r], fill=tone + (rng.randint(90, 200),))
img = img.filter(ImageFilter.GaussianBlur(0.6 * S))
img = grain(img, 18, 3)
# vignette
vig = Image.new("L", img.size, 0)
ImageDraw.Draw(vig).ellipse([-120 * S, -160 * S, (W + 120) * S, (H + 160) * S], fill=255)
vig = vig.filter(ImageFilter.GaussianBlur(90 * S))
dark = Image.new("RGBA", img.size, (28, 18, 10, 255))
img = Image.composite(img, dark, vig)

# coffee ring, under everything
ring = Image.new("RGBA", img.size, (0, 0, 0, 0))
rd = ImageDraw.Draw(ring)
cx, cy, rr = 470, 360, 50
for i in range(14):
    a0 = rng.uniform(0, 360)
    rd.arc([(cx - rr - i * 0.15) * S, (cy - rr) * S, (cx + rr) * S, (cy + rr + i * 0.1) * S],
           a0, a0 + rng.uniform(120, 300), fill=(84, 48, 20, 40), width=int(rng.uniform(1, 3) * S))
img.alpha_composite(ring.filter(ImageFilter.GaussianBlur(1.2 * S)))

# ---------------------------------------------------------------- the case file (left)

folder = card(420, 330, (214, 182, 122), 11)
fd = inked(folder)
fd.rectangle([0, 0, folder.width, 26 * S], fill=(200, 166, 104, 255))           # folder tab band
fd.text((22 * S, 5 * S), "COUNTY CONSTABULARY  ·  HOMICIDE", font=TYPE(12), fill=INK + (200,))
fd.text((22 * S, 38 * S), "CASE FILE No. 0107", font=TYPE_B(17), fill=INK + (235,))
fd.text((22 * S, 62 * S), "Agent: ............ DETECTIVE (LLM)", font=TYPE(12.5), fill=INK + (215,))
fd.text((22 * S, 80 * S), "Status: ........... see trace", font=TYPE(12.5), fill=INK + (215,))
fd.commit()

# rubber stamp title, distressed
stamp = Image.new("RGBA", (380 * S, 120 * S), (0, 0, 0, 0))
sd = ImageDraw.Draw(stamp)
sd.rounded_rectangle([6 * S, 6 * S, 374 * S, 114 * S], radius=6 * S, outline=RED + (255,), width=5 * S)
sd.text((190 * S, 63 * S), "GUMSHOE", font=STAMP(104), fill=RED + (255,), anchor="mm")
holes = noise_layer(stamp.size, 90, 5).point(lambda v: 0 if v < 92 else 255)
stamp.putalpha(ImageChops.multiply(stamp.split()[3], holes.filter(ImageFilter.GaussianBlur(0.8 * S))))
stamp = stamp.rotate(-4, expand=True, resample=Image.BICUBIC)
folder.alpha_composite(stamp, (14 * S, 100 * S))

fd = inked(folder)
fd.text((26 * S, 236 * S), "every case has an answer key,", font=HAND(21), fill=(28, 40, 96, 235))
fd.text((26 * S, 264 * S), "so every trace gets graded.", font=HAND(21), fill=(28, 40, 96, 235))
hand_line(fd, [(28, 292), (150, 294), (262, 290)], (28, 40, 96, 200), width=2.2, amp=0.8)
fd.commit()
paste_rotated(img, folder, (236, 214), 2.4)
img.alpha_composite(tape(70, 22, 1).rotate(-28, expand=True), (26 * S, 46 * S))
img.alpha_composite(tape(70, 22, 2).rotate(24, expand=True), (382 * S, 32 * S))

# ---------------------------------------------------------------- suspect cards (right)

suspects = [
    ("Lady Ashworth", "keycard: ballroom 9:00", (560, 78), -5, (0, -38)),
    ("Mrs. Pike", "Turkish cigs.", (742, 104), 4, (52, -34)),
    ("Col. Vance", "alibi: conservatory", (896, 196), -3, (0, -38)),
]
pins = []
for name, note, (x, y), ang, (px, py) in suspects:
    c = card(150, 92, (246, 243, 232), hash(name) & 0xFF)
    cdraw = inked(c)
    for ly in range(30, 92, 15):
        cdraw.line([(6 * S, ly * S), (144 * S, ly * S)], fill=BLUE_LINE + (150,), width=S)
    cdraw.line([(6 * S, 22 * S), (144 * S, 22 * S)], fill=(220, 120, 120, 170), width=S)
    cdraw.text((10 * S, 26 * S), name, font=HAND(19), fill=INK + (240,))
    cdraw.text((10 * S, 58 * S), note, font=HAND(12.5), fill=PENCIL + (230,))
    cdraw.commit()
    paste_rotated(img, c, (x, y), ang)
    pins.append((x + px, y + py))

# the torn trace printout
strip = card(250, 150, (250, 250, 246), 77, torn_bottom=True)
hl = inked(strip)  # highlighter first, under the pencil
hl.rectangle([138 * S, (26 + 6 * 15 - 3) * S, 242 * S, (26 + 6 * 15 + 11) * S], fill=(250, 226, 50, 120))
hl.commit()
sd = inked(strip)
sd.text((10 * S, 7 * S), "trace 2339c0ff…  (printed)", font=TYPE(10.5), fill=PENCIL + (220,))
rows = [(0, 250, "case 0007"), (6, 240, "invoke_agent Detective"), (8, 30, "chat"), (44, 20, "inspect_room"),
        (68, 34, "chat"), (106, 18, "keycard_log"), (128, 96, "chat  (3,006 tok)")]
for i, (x0, w, label) in enumerate(rows):
    y = 26 + i * 15
    hand_rect(sd, 12 + x0, y, 12 + x0 + w * 0.9, y + 9, PENCIL + (230,), width=1.3, amp=0.5)
    f = TYPE(8.5)
    tw = sd.textlength(label, font=f) / S
    right = 12 + x0 + w * 0.9 + 4
    tx = right if right + tw < 244 else 16 + x0
    sd.text((tx * S, (y - 1) * S), label, font=f, fill=PENCIL + (210,))
sd.commit()
paste_rotated(img, strip, (650, 300), -2.5)
img.alpha_composite(tape(60, 20, 3).rotate(8, expand=True), (612 * S, 212 * S))

d = inked(img)
# red marker: circle the culprit, annotate the printout
mx, my = 742, 108
circle = []
for i in range(56):
    t = i / 50 * 2 * math.pi
    circle.append(((mx + 86 * math.cos(t) * (1 + 0.04 * math.sin(3 * t))) * S,
                   (my + 54 * math.sin(t) * (1 + 0.05 * math.cos(2 * t))) * S))
d.line(circle, fill=RED + (215,), width=int(3.2 * S), joint="curve")
d.text((806 * S, 300 * S), "knew it was her...", font=MARKER(19), fill=RED + (230,))
d.text((806 * S, 326 * S), "never called accuse()", font=MARKER(19), fill=RED + (230,))
hand_line(d, [(800, 318), (786, 330), (772, 338)], RED + (220,), width=2.6, amp=0.6)
hand_line(d, [(772, 338), (776, 328)], RED + (220,), width=2.6, amp=0.4)
hand_line(d, [(772, 338), (783, 340)], RED + (220,), width=2.6, amp=0.4)

# string between suspects, then the pins on top
string(d, pins[0], pins[1], 18)
string(d, pins[1], pins[2], 22)
string(d, pins[1], (744, 238), 8)
for p in pins + [(744, 238)]:
    pin(d, *p)

d.commit()

# sticky note with the hashtag
note = card(150, 74, (247, 223, 96), 9)
nd = inked(note)
nd.text((10 * S, 12 * S), "#sentrychallenge", font=HAND(17), fill=INK + (230,))
nd.text((10 * S, 40 * S), "agent tracing", font=HAND(15), fill=PENCIL + (220,))
nd.commit()
paste_rotated(img, note, (920, 384), 5)

img = img.convert("RGB").resize((W, H), Image.LANCZOS)
OUT.parent.mkdir(exist_ok=True)
img.save(OUT, quality=95)
print(OUT)
