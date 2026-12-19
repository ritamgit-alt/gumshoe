"""Compare configurations from `bench --out` files, as one PNG for the post.

    python scripts/chart.py results/*.jsonl -o assets/comparison.png

One small panel per metric (each metric keeps its own scale; no dual axes).
Every number comes from the JSONL rows; nothing is estimated here.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

SLOTS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
TEXT, TEXT2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"

METRICS = [
    ("Cases solved", lambda r: 100 * sum(x["outcome"] == "solved" for x in r) / len(r), "{:.0f}%"),
    ("Accused the real killer", lambda r: 100 * sum(x["outcome"] in ("solved", "wrong_weapon") for x in r) / len(r), "{:.0f}%"),
    ("Accused the red herring", lambda r: 100 * sum(bool(x.get("fooled_by_red_herring")) for x in r) / len(r), "{:.0f}%"),
    ("Input tokens per case (median)", lambda r: statistics.median(x["input_tokens"] for x in r), "{:,.0f}"),
    ("Tool errors per case (mean)", lambda r: statistics.mean(x["errors"] for x in r), "{:.1f}"),
    ("Repeated tool calls per case (mean)", lambda r: statistics.mean(x["duplicates"] for x in r), "{:.1f}"),
    ("Lab agent runs per case (mean)", lambda r: statistics.mean(x["lab_runs"] for x in r), "{:.1f}"),
    ("Seconds per case (median)", lambda r: statistics.median(x["seconds"] for x in r), "{:.0f}s"),
]
COST = ("Est. cost per case (mean)", lambda r: statistics.mean(x["cost_usd_est"] for x in r), "${:.3f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", "--out", default="assets/comparison.png")
    ap.add_argument("--title", default="Rookie vs veteran: the same cases, measured")
    ap.add_argument("--skip", action="append", default=[], help="leave out a panel (its title starts with this)")
    args = ap.parse_args()

    groups: dict[str, list[dict]] = defaultdict(list)
    order: list[str] = []
    for f in args.files:
        for line in Path(f).read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = f"{row['profile']}\n{row['model']}"
            if key not in groups:
                order.append(key)
            groups[key].append(row)
    # rookie first, veteran last, ablations in between
    order.sort(key=lambda k: (0 if k.startswith("rookie\n") else 2 if k.startswith("veteran") else 1))

    metrics = [m for m in METRICS if not any(m[0].startswith(x) for x in args.skip)]
    if all(x.get("cost_usd_est") is not None for rows in groups.values() for x in rows):
        metrics.append(COST)
    # A panel where every bar is zero says nothing; keep "solved" even at 0%.
    metrics = [m for i, m in enumerate(metrics)
               if i == 0 or any(m[1](groups[k]) for k in order)]

    cols = 2
    rows_n = (len(metrics) + cols - 1) // cols
    bar_h = 0.62
    fig_h = 0.8 + rows_n * (0.55 + 0.42 * len(order))
    fig, axes = plt.subplots(rows_n, cols, figsize=(11, fig_h), facecolor=SURFACE)
    axes = axes.flatten()
    color = {k: SLOTS[i % len(SLOTS)] for i, k in enumerate(order)}
    models = {k.split("\n")[1] for k in order}
    one_model = len(models) == 1
    labels = [k.split("\n")[0] if one_model else k.replace("\n", "  ·  ") for k in order]

    for ax, (title, fn, fmt) in zip(axes, metrics):
        vals = [fn(groups[k]) for k in order]
        y = list(range(len(order)))[::-1]
        ax.barh(y, vals, height=bar_h, color=[color[k] for k in order], edgecolor=SURFACE, linewidth=2)
        top = max(vals) if max(vals) > 0 else 1
        for yi, v in zip(y, vals):
            ax.text(v + top * 0.02, yi, fmt.format(v), va="center", ha="left", fontsize=9.5, color=TEXT)
        ax.set_xlim(0, top * 1.28)
        ax.set_yticks(y, labels, fontsize=9, color=TEXT)
        ax.set_title(title, loc="left", fontsize=11, color=TEXT, pad=6, fontweight="bold")
        ax.xaxis.set_visible(False)
        for side in ("top", "right", "bottom"):
            ax.spines[side].set_visible(False)
        ax.spines["left"].set_color(GRID)
        ax.tick_params(axis="y", length=0)
        ax.set_facecolor(SURFACE)
    for ax in axes[len(metrics):]:
        ax.set_visible(False)

    n = {len(v) for v in groups.values()}
    seeds = sorted({x["seed"] for v in groups.values() for x in v})
    sub = (f"{next(iter(models)) + ' · ' if one_model else ''}"
           f"{'/'.join(str(i) for i in sorted(n))} cases per configuration · seeds {seeds[0]}–{seeds[-1]} · "
           "from gumshoe bench output")
    fig.suptitle(args.title, x=0.01, ha="left", fontsize=15, color=TEXT, fontweight="bold", y=0.995)
    fig.text(0.01, 1 - 0.40 / fig_h, sub, fontsize=10, color=TEXT2, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.50 / fig_h))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=200, facecolor=SURFACE)
    print(args.out)


if __name__ == "__main__":
    main()
