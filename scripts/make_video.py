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

# (kind, source, seconds, caption). Captions only state what the traces and
# result files show; see FINDINGS.md.
SCENES: list[tuple[str, object, float, str]] = [
    ("image", A / "cover.png", 4.0, ""),
    ("terminal", "case7", 8.0,
     "Every case is generated from a seed, so the code knows who did it. Every run gets graded."),
    ("image", SC / "07-agent-activity.png", 6.0,
     "One case = one trace: the Detective's model calls and tool calls, with the Forensics Lab nested inside."),
    ("image", SC / "04-rookie-error-wall.png", 6.5,
     "First draft: 26 failed accuse calls in a row. Every one a KeyError, retried with new wording."),
    ("image", SC / "03-context-window.png", 6.0,
     "Cache Read: 4. A 4,096-token window overflowed mid-thought. The token counts gave it away."),
    ("image", SC / "02-rookie-case7-answer.png", 6.5,
     "It never called accuse. And Sentry filed this run as \"named the killer\": my grader's bug, caught in the span."),
    ("image", SC / "06-red-herring-accusation.png", 7.0,
     "The fixed agent accused the red herring 9 times in 10, with the real killer's cigarettes in its own reasoning."),
    ("image", SC / "12a-lab-agent-report.png", 6.0,
     "The lab sub-agent echoed the detective's leading question. One span down, the bench said: black silk."),
    ("image", SC / "11a-crosscheck-refusal.png", 6.0,
     "A verifier sent contradicted accusations back. Red herring went from 9 to 5 of 10. Solved: still 0."),
]
TAIL: list[tuple[str, object, float, str]] = [
    ("image", SC / "13-dashboard.png", 6.5,
     "A Sentry dashboard built on the graded root spans: outcome by harness, straight from the traces."),
    ("image", SC / "14-monitor.png", 5.5,
     "And a monitor: any case that ends on the red herring opens a Sentry issue. It fired on the first new run."),
    ("end", None, 5.0, ""),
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


def still(path: Path, text: str) -> Image.Image:
    frame = Image.new("RGB", (W, H), BG)
    img = Image.open(path).convert("RGB")
    cap_h = 150 if text else 0
    img = fit(img, W - 160, H - cap_h - 90)
    frame.paste(img, ((W - img.width) // 2, (H - cap_h - img.height) // 2 + 10))
    caption_bar(frame, text)
    return frame


def push_in(base: Image.Image, n: int, zoom: float = 1.035):
    """Slow push-in on a still: crop a shrinking centred box and scale it back."""
    for i in range(n):
        z = 1 + (zoom - 1) * i / max(1, n - 1)
        cw, ch = W / z, H / z
        x0, y0 = (W - cw) / 2, (H - ch) / 2 * 0.6
        yield base.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))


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
        caption_bar(f, text)
        yield f


def end_frame() -> Image.Image:
    f = Image.new("RGB", (W, H), (241, 235, 222))
    d = ImageDraw.Draw(f)
    big = ImageFont.truetype(SUP + "Futura.ttc", 120, index=4)
    d.text((140, 300), "GUMSHOE", font=big, fill=(22, 22, 24))
    d.text((146, 470), "Code, traces and the full write-up:", font=CAP, fill=(22, 22, 24))
    d.text((146, 540), "github.com/ritamgit-alt/gumshoe", font=CAP_B, fill=(22, 22, 24))
    d.text((146, 640), "qwen3:8b on a laptop · Sentry Agent Tracing", font=ImageFont.truetype(SYS + "Menlo.ttc", 30),
           fill=(80, 80, 86))
    return f


def scene_frames(kind, src, secs, text):
    n = int(secs * FPS)
    if kind == "image":
        yield from push_in(still(src, text), n)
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
    total = 0
    for sc in scenes:
        frames = list(scene_frames(*sc))
        # Crossfade the start of this scene over the end of the last one.
        for i, f in enumerate(frames):
            if i < len(prev_tail):
                f = Image.blend(prev_tail[i], f, (i + 1) / (len(prev_tail) + 1))
            if i < len(frames) - FADE:
                ff.stdin.write(f.tobytes())
                total += 1
        prev_tail = frames[-FADE:]
    for f in prev_tail:
        ff.stdin.write(f.tobytes())
        total += 1
    ff.stdin.close()
    ff.wait()
    print(f"{OUT}  {total / FPS:.1f} s")


# Scenes for the casefile fix, added once its screenshots exist.
EXTRA: list[tuple[str, object, float, str]] = [
    ("image", SC / "15-casefile-trace.png", 6.5, "The fix that worked: one tool gathers every room, statement and lab test in code. Here the detective opens it and accuses the right man."),
    ("image", SC / "16-mustfile-refusal.png", 6.5, "Every miss had skipped the case file. So accuse now refuses until it's read: here it turns a red-herring accusation into the real killer."),
    ("image", A / "comparison-casefile.png", 6.5, "Same 10 cases. Solved: 0, then 2 with the case file, 7 with a clue table, 10 once reading the file is required."),
]

if __name__ == "__main__":
    main()
