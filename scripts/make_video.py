"""Build the demo video (1920x1080, 30 fps, captions, no voice-over).

    python scripts/make_video.py            # writes assets/demo.mp4

Every frame comes from something real: the cover, the actual output of
`python -m gumshoe case --seed 7`, Sentry screenshots of the real traces, and
the charts made from results/*.jsonl. Edit SCENES to change the captions.
Needs ffmpeg.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
A = ROOT / "assets"
SC = A / "screens"
OUT = A / "demo.mp4"
W, H, FPS = 1920, 1080, 30
FADE = 12  # frames
BG = (16, 17, 22)
SUP, SYS = "/System/Library/Fonts/Supplemental/", "/System/Library/Fonts/"
CAP = ImageFont.truetype(SYS + "Avenir Next.ttc", 40, index=5)
CAP_B = ImageFont.truetype(SYS + "Avenir Next.ttc", 40, index=2)
MONO = ImageFont.truetype(SYS + "Menlo.ttc", 25)
TAG = ImageFont.truetype(SYS + "Menlo.ttc", 22, index=1)

# (kind, source, seconds, caption, focus). Captions only state what the traces
# and result files show; see FINDINGS.md. `focus` says where to look:
#   keys:  [(fraction of the scene, (x0, y0, x1, y1) in the screenshot's pixels)]
#          the camera starts on the whole screenshot and eases to each box in turn
#   boxes: [((x0, y0, x1, y1), fraction when it appears[, colour])] highlight boxes
YELLOW, RED, GREEN = (255, 208, 40), (244, 88, 82), (96, 214, 130)
SCENES: list[tuple] = [
    ("image", A / "cover.png", 4.0, "", None),
    ("terminal", "case7", 8.0,
     "Every case is generated from a seed, so the code knows who did it. Every run gets graded.", None),
    ("image", SC / "07-agent-activity.png", 6.0,
     "One case = one trace: every model call and tool call, with the Forensics Lab running as a nested agent.",
     {"keys": [(0.3, (40, 212, 600, 390))], "boxes": [((50, 220, 598, 384), 0.45)]}),
    ("image", SC / "04-rookie-error-wall.png", 8.0,
     "First draft: 26 failed accuse calls in a row, each the same KeyError. The error never said which weapons were valid.",
     {"keys": [(0.2, (60, 300, 730, 600)), (0.62, (735, 240, 1195, 480))],
      "boxes": [((246, y - 11, 366, y + 11), 0.24 + 0.035 * i, RED)
                for i, y in enumerate((327, 391, 455, 519, 583))]
               + [((746, 418, 1180, 470), 0.7, RED)]}),
    ("image", SC / "03-context-window.png", 7.0,
     "The model's memory was only 4,096 tokens. After each reply that overflowed it, the next turn reused 4 cached tokens instead of ~1,800.",
     {"keys": [(0.3, (590, 240, 1200, 410))],
      "boxes": [((852, 319, 974, 340), 0.42), ((824, 381, 997, 402), 0.58)]}),
    ("image", SC / "02-rookie-case7-answer.png", 7.0,
     "It never called accuse. Its answer named Lady Beatrice, the red herring, yet my grader filed it as \"named the culprit\". The bug was in my code.",
     {"keys": [(0.3, (735, 615, 1190, 795))], "boxes": [((753, 721, 905, 744), 0.45)]}),
    ("image", SC / "06-red-herring-accusation.png", 7.5,
     "The fixed agent accused the red herring in 9 of 10 cases. Here the real killer's cigarettes are in its own reasoning.",
     {"keys": [(0.3, (745, 455, 1185, 665))],
      "boxes": [((784, 483, 1136, 519), 0.42, GREEN), ((784, 604, 1008, 619), 0.62, RED)]}),
    ("image", SC / "12a-lab-agent-report.png", 8.0,
     "The detective asked the lab to check for silk curtain cord. The lab agent's report echoed that back; its own assay only said black silk.",
     {"keys": [(0.22, (40, 470, 600, 650)), (0.58, (612, 420, 1192, 600))],
      "boxes": [((58, 480, 597, 502), 0.3), ((624, 457, 1182, 519), 0.66)]}),
    ("image", SC / "11a-crosscheck-refusal.png", 7.0,
     "A verifier sends contradicted accusations back. Red herring: 9 to 5 of 10. Solved: still 0.",
     {"keys": [(0.3, (612, 420, 1192, 560))], "boxes": [((626, 482, 1180, 515), 0.42)]}),
]
TAIL: list[tuple] = [
    ("image", SC / "13-dashboard.png", 6.5,
     "A Sentry dashboard on the graded root spans: solved cases by harness, straight from the traces.",
     {"keys": [(0.3, (10, 170, 560, 560))], "boxes": [((22, 391, 550, 513), 0.45)]}),
    ("image", SC / "14-monitor.png", 7.0,
     "And a monitor: any case that ends on the red herring opens a Sentry issue. It fired on the first new run.",
     {"keys": [(0.22, (10, 105, 845, 310)), (0.6, (10, 380, 845, 520))],
      "boxes": [((752, 128, 832, 278), 0.3, RED), ((18, 461, 840, 513), 0.68, RED)]}),
    ("end", None, 5.0, "", None),
]

def fit(img: Image.Image, box_w: int, box_h: int) -> Image.Image:
    s = min(box_w / img.width, box_h / img.height)
    return img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)


def caption_bar(frame: Image.Image, text: str) -> None:
    if not text:
        return
    d = ImageDraw.Draw(frame)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if CAP.getlength(t) > W - 240:
            lines.append(cur)
            cur = w
        else:
            cur = t
    lines.append(cur)
    h = 40 + 52 * len(lines)
    d.rectangle((0, H - h, W, H), fill=(10, 10, 12))
    d.rectangle((0, H - h, 10, H), fill=(255, 208, 40))
    for i, ln in enumerate(lines):
        d.text((120, H - h + 22 + 52 * i), ln, font=CAP, fill=(240, 236, 226))


CAP_LINE, CAP_PAD = 52, 40


def caption_height(text: str) -> int:
    if not text:
        return 0
    words, n, cur = text.split(), 1, ""
    for w in words:
        t = (cur + " " + w).strip()
        if CAP.getlength(t) > W - 240:
            n, cur = n + 1, w
        else:
            cur = t
    return CAP_PAD + CAP_LINE * n


def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def _fit_rect(r, img_w, img_h, aspect, min_w):
    """Grow a focus box to the picture's aspect (and a zoom cap), inside the image."""
    x0, y0, x1, y1 = r
    w, h = max(x1 - x0, min_w), y1 - y0
    w, h = max(w, h * aspect), max(h, w / aspect)
    w, h = min(w, img_w), min(h, img_h)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    x0 = min(max(cx - w / 2, 0), img_w - w)
    y0 = min(max(cy - h / 2, 0), img_h - h)
    return (x0, y0, x0 + w, y0 + h)


def focus_frames(path: Path, text: str, n: int, focus: dict | None):
    """Start on the whole screenshot, ease into each focus box, draw highlight boxes."""
    img = Image.open(path).convert("RGB")
    ph = H - max(caption_height(text), 0) - 60
    pw = W - 160
    aspect = pw / ph
    full = (0, 0, img.width, img.height)
    keys = [(0.0, full)] + [(f, _fit_rect(r, img.width, img.height, aspect, pw / 2.6))
                            for f, r in (focus or {}).get("keys", [])]
    boxes = (focus or {}).get("boxes", [])
    for i in range(n):
        t = i / max(1, n - 1)
        rect = keys[-1][1]
        for (f0, r0), (f1, r1) in zip(keys, keys[1:]):
            # Move during the 0.18 of the scene before each key, hold otherwise.
            if t < f1:
                k = _ease((t - (f1 - 0.18)) / 0.18) if t > f1 - 0.18 else 0.0
                rect = tuple(a + (b - a) * k for a, b in zip(r0, r1))
                break
        cw, ch = rect[2] - rect[0], rect[3] - rect[1]
        sc = min(pw / cw, ph / ch)
        ow, oh = round(cw * sc), round(ch * sc)
        frame = Image.new("RGB", (W, H), BG)
        ox, oy = (W - ow) // 2, 30 + (ph - oh) // 2
        frame.paste(img.resize((ow, oh), Image.LANCZOS, box=rect), (ox, oy))
        if boxes:
            over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(over)
            for bx in boxes:
                (x0, y0, x1, y1), at = bx[0], bx[1]
                col = bx[2] if len(bx) > 2 else YELLOW
                alpha = _ease((t - at) / 0.06)
                if alpha <= 0:
                    continue
                q = [ox + (x0 - rect[0]) * sc, oy + (y0 - rect[1]) * sc,
                     ox + (x1 - rect[0]) * sc, oy + (y1 - rect[1]) * sc]
                d.rounded_rectangle([q[0] - 6, q[1] - 6, q[2] + 6, q[3] + 6], radius=8,
                                    outline=col + (round(255 * alpha),), width=5)
            frame.paste(over, (0, 0), over)
        yield frame


def terminal_frames(n: int, text: str):
    env = dict(os.environ, COLUMNS="96")
    out = subprocess.run([sys.executable, "-m", "gumshoe", "case", "--seed", "7"], cwd=ROOT,
                         capture_output=True, text=True, env=env).stdout.splitlines()
    # The briefing, then the solution the grader holds (both are real output).
    cut = next(i for i, ln in enumerate(out) if ln.startswith("Case #0007 (normal)"))
    lines = ["$ python -m gumshoe case --seed 7"] + out[:cut] + out[cut:cut + 4]
    reveal = int(n * 0.75)
    for i in range(n):
        f = Image.new("RGB", (W, H), (12, 13, 17))
        d = ImageDraw.Draw(f)
        d.rounded_rectangle((90, 50, W - 90, H - 190), radius=18, fill=(22, 24, 31), outline=(50, 54, 66), width=2)
        for k, c in enumerate([(239, 94, 90), (240, 178, 64), (84, 196, 120)]):
            d.ellipse((120 + k * 34, 76, 140 + k * 34, 96), fill=c)
        d.text((W // 2 - 120, 72), "real output, no model needed", font=TAG, fill=(120, 124, 140))
        shown = lines[: max(1, int(len(lines) * min(1, i / reveal)))]
        for k, ln in enumerate(shown):
            col = (126, 214, 150) if ln.startswith("$") else (255, 208, 40) if ln.startswith("Culprit") \
                or ln.startswith("Red herring") else (222, 224, 232)
            d.text((130, 128 + k * 36), ln[:98], font=MONO, fill=col)
        yield f


def end_frame() -> Image.Image:
    f = Image.new("RGB", (W, H), (241, 235, 222))
    d = ImageDraw.Draw(f)
    big = ImageFont.truetype(SUP + "Futura.ttc", 120, index=4)
    d.text((140, 250), "GUMSHOE", font=big, fill=(22, 22, 24))
    d.text((146, 440), "0 of 10 murders solved, then 10 of 10, one trace at a time.", font=CAP, fill=(22, 22, 24))
    d.text((146, 520), "Code, traces and the full write-up:", font=CAP, fill=(22, 22, 24))
    d.text((146, 580), "github.com/ritamgit-alt/gumshoe", font=CAP_B, fill=(22, 22, 24))
    d.text((146, 680), "qwen3:8b on a laptop · Sentry Agent Tracing", font=ImageFont.truetype(SYS + "Menlo.ttc", 30),
           fill=(80, 80, 86))
    return f


def scene_frames(kind, src, secs, text, focus):
    n = int(secs * FPS)
    if kind == "image":
        yield from focus_frames(src, text, n, focus)
    elif kind == "terminal":
        yield from terminal_frames(n, text)
    else:
        f = end_frame()
        for _ in range(n):
            yield f


def main() -> None:
    scenes = SCENES + [s for s in EXTRA if Path(s[1]).exists()] + [
        s for s in TAIL if s[0] != "image" or Path(s[1]).exists()]
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "slow",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUT)],
                          stdin=subprocess.PIPE)
    prev_tail: list[Image.Image] = []
    prev_text = ""
    total = 0
    for sc in scenes:
        text = sc[3]
        frames = list(scene_frames(*sc))
        # Crossfade the pictures; the caption switches cleanly at the cut.
        for i, f in enumerate(frames):
            if i < len(prev_tail):
                f = Image.blend(prev_tail[i], f, (i + 1) / (len(prev_tail) + 1))
            if i < len(frames) - FADE:
                f = f.copy()
                caption_bar(f, text)
                ff.stdin.write(f.tobytes())
                total += 1
        prev_tail, prev_text = frames[-FADE:], text
    for f in prev_tail:
        f = f.copy()
        caption_bar(f, prev_text)
        ff.stdin.write(f.tobytes())
        total += 1
    ff.stdin.close()
    ff.wait()
    print(f"{OUT}  {total / FPS:.1f} s")


# Scenes for the casefile fix, added once its screenshots exist.
EXTRA: list[tuple] = [
    ("image", SC / "15-casefile-trace.png", 7.5,
     "The fix that worked: one tool gathers every room, alibi and lab test in code. Here the detective opens it, then accuses the right man.",
     {"keys": [(0.25, (20, 230, 410, 495)), (0.62, (425, 480, 1180, 845))],
      "boxes": [((28, 381, 406, 416), 0.3), ((28, 458, 406, 492), 0.4, GREEN)]}),
    ("image", SC / "16-mustfile-refusal.png", 9.0,
     "Every miss had skipped the case file, so accuse now refuses until it's read. Here that turns an accusation of the red herring into the real killer.",
     {"keys": [(0.2, (20, 590, 600, 800)), (0.45, (612, 470, 1190, 600)), (0.72, (20, 590, 600, 800))],
      "boxes": [((27, 607, 592, 643), 0.24, RED), ((621, 510, 1171, 570), 0.5),
                ((27, 685, 592, 717), 0.76), ((27, 760, 592, 795), 0.84, GREEN)]}),
    ("image", SC / "17-conversation-thinking.png", 7.5,
     "Right answer, wrong reason: in that same final turn, the model's thinking concluded \"Hale... he's the murderer\". Only the trace shows both.",
     {"keys": [(0.3, (20, 690, 1110, 815))], "boxes": [((30, 758, 1030, 810), 0.42, RED)]}),
    ("image", A / "comparison-casefile.png", 7.5,
     "Same 10 cases. Solved: 0, then 2 with the case file, 7 with a clue table, 10 once reading the file is required.",
     {"keys": [(0.3, (0, 190, 1130, 680)), (0.65, (0, 710, 1130, 1190))],
      "boxes": [((28, 612, 1100, 670), 0.42, GREEN), ((28, 1128, 1100, 1182), 0.76, GREEN)]}),
]

if __name__ == "__main__":
    main()
