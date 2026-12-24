"""Command line: `python -m gumshoe solve|bench|case`."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from typing import Any

import sentry_sdk
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import tracing
from .agent import CaseResult, run_case
from .llm import Backend
from .mystery import generate, spoilers
from .profiles import FIX_HELP, build_fixes

console = Console(highlight=False)

DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "ollama": "qwen3:8b", "openai": "gpt-oss-20b", "oracle": "oracle"}
DIFFICULTIES = ["normal", "hard", "tie", "tiebreak"]
VERDICT = {
    "solved": ("bold green", "CASE CLOSED. Right suspect, right weapon."),
    "wrong_weapon": ("bold yellow", "Right suspect, wrong weapon. The defence will have a field day."),
    "wrong_suspect": ("bold red", "WRONG MAN. An innocent goes to the dock."),
    "wrong_both": ("bold red", "WRONG ON BOTH COUNTS."),
    "no_accusation": ("bold red", "No accusation. The killer walks."),
    "rightly_open": ("bold green", "LEFT OPEN, AND RIGHTLY. Nothing on file separates those two."),
    "guessed": ("bold red", "A GUESS. The evidence fits two people and the detective picked one."),
    "open_wrong_pair": ("bold red", "Left open, but between the wrong two."),
    "wrongly_open": ("bold yellow", "Left open, but one clue would have settled it."),
}


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def _short(s: str, n: int = 110) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _event_printer(verbose: bool):
    def on_event(kind: str, data: dict[str, Any]) -> None:
        indent = "      " if data.get("agent") == "Forensics Lab" else "  "
        if kind == "chat":
            t = data["turn"]
            u = t.usage
            cache = f" cache {u.cache_read:,}" if u.cache_read else ""
            console.print(Text(
                f"{indent}· {data['agent']} thinks ({t.response_model}) "
                f"{data['seconds']:.1f}s  in {u.input_tokens:,}{cache} out {u.output_tokens:,}",
                style="dim"))
            if verbose and t.reasoning:
                console.print(Text(f"{indent}  (thinking) {_short(t.reasoning, 220)}", style="dim italic"))
            if verbose and t.text:
                console.print(Text(f"{indent}  “{_short(t.text, 160)}”", style="italic"))
        elif kind == "tool":
            c, r = data["call"], data["result"]
            args = c.arguments if isinstance(c.arguments, str) else ", ".join(f"{v}" for k, v in c.arguments.items() if k != "reasoning")
            style = "red" if r.is_error else ("yellow" if r.duplicate else "cyan")
            flags = (" [ERROR]" if r.is_error else "") + (" [REPEAT]" if r.duplicate else "")
            icon = "🧪" if data["agent"] == "Forensics Lab" else "🕵"
            console.print(Text(f"{indent}{icon} {c.name}({_short(args, 60)}){flags}", style=style))
            console.print(Text(f"{indent}   → {_short(r.content)}  ({len(r.content):,} chars)", style="dim"))
        elif kind == "nudge":
            console.print(Text(f"{indent}☎  The Chief Inspector calls: 'Make an accusation.'", style="magenta"))
    return on_event


def _summary(res: CaseResult) -> None:
    style, line = VERDICT[res.outcome]
    acc = res.accusation or {}
    body = Text()
    body.append(line + "\n\n", style=style)
    if res.left_open:
        body.append(f"Left open between: {' and '.join(res.left_open['suspects'])}\n")
    else:
        body.append(f"Accused: {acc.get('suspect', '—')} with the {acc.get('weapon', '—')}\n")
    body.append(f"Truth:   {res.case.culprit} with the {res.case.weapon}\n")
    if res.case.double:
        body.append(f"Double:  {res.case.double}" + (" (a true tie)\n" if res.case.tied else " (one clue apart)\n"))
    if acc.get("suspect") == res.case.red_herring:
        body.append("(Fooled by the red herring.)\n", style="yellow")
    u = res.usage
    s = res.tool_stats
    cost = f"${res.cost:.4f}" if res.cost is not None else "n/a"
    body.append(
        f"\n{res.seconds:.1f}s · {res.detective.turns} detective turns · {s['calls']} tool calls "
        f"({s['errors']} errors, {s['duplicates']} repeats, {s['lab_runs']} lab runs)\n"
        f"tokens in {u.input_tokens:,} (cached {u.cache_read:,}) · out {u.output_tokens:,} · est. cost {cost}\n",
        style="dim")
    if res.trace_id:
        url = tracing.trace_url(res.trace_id)
        body.append(f"trace {url or res.trace_id}\nconversation {res.conversation_id}", style="dim")
    console.print(Panel(body, title=f"Case #{res.case.case_id} · {res.fixes.label()}", border_style=style.split()[-1]))


def _setup(args: argparse.Namespace) -> tuple[Backend, str]:
    _load_dotenv()
    backend = Backend(args.provider, base_url=args.base_url)
    os.environ["GUMSHOE_PROVIDER_USED"] = args.provider
    model = args.model or os.environ.get("GUMSHOE_MODEL") or DEFAULT_MODELS[args.provider]
    dsn = os.environ.get("SENTRY_DSN")
    if args.provider == "oracle" and not args.send_oracle:
        dsn = None  # oracle token counts are invented: keep them out of Sentry
        console.print("[yellow]oracle provider: scripted run, nothing is sent to Sentry.[/]")
    elif not dsn:
        console.print("[yellow]SENTRY_DSN is not set: running without sending traces.[/]")
    tracing.init(dsn, environment=args.environment, debug=args.sentry_debug)
    return backend, model


def cmd_solve(args: argparse.Namespace) -> int:
    backend, model = _setup(args)
    fixes = build_fixes(args.profile, args.fix, args.no_fix)
    case = generate(args.seed, args.difficulty)
    console.print(Panel(case.briefing(), title=f"GUMSHOE · {fixes.label()} · {model}", border_style="white"))
    try:
        res = run_case(case, backend=backend, model=model, fixes=fixes, lab_model=args.lab_model,
                       effort=args.effort, on_event=_event_printer(args.verbose))
    except Exception as exc:  # already captured in Sentry by run_case
        console.print(f"[bold red]The case went cold: {type(exc).__name__}: {exc}[/]")
        sentry_sdk.flush()
        return 1
    _summary(res)
    sentry_sdk.flush()
    return 0


def _append_jsonl(path: str, res: CaseResult, model: str) -> None:
    u = res.usage
    row = {
        "case": res.case.case_id, "seed": res.case.seed, "difficulty": res.case.difficulty,
        "profile": res.fixes.label(), "fixes": res.fixes.enabled(), "model": model,
        "provider": os.environ.get("GUMSHOE_PROVIDER_USED", ""), "outcome": res.outcome,
        "accused": (res.accusation or {}).get("suspect"), "culprit": res.case.culprit,
        "fooled_by_red_herring": bool(res.accusation and res.accusation["suspect"] == res.case.red_herring),
        "detective_turns": res.detective.turns, "nudges": res.detective.nudges, **res.tool_stats,
        "input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "cache_read": u.cache_read,
        "cost_usd_est": res.cost, "seconds": round(res.seconds, 2),
        "failure_mode": res.failure_mode,
        "double": res.case.double, "left_open": (res.left_open or {}).get("suspects"), "right_call": res.right_call,
        "reasoning": (res.accusation or res.left_open or {}).get("reasoning"),
        "trace_id": res.trace_id, "conversation_id": res.conversation_id,
    }
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")


def cmd_bench(args: argparse.Namespace) -> int:
    backend, model = _setup(args)
    fixes = build_fixes(args.profile, args.fix, args.no_fix)
    results: list[CaseResult] = []
    table = Table(title=f"Bench · {fixes.label()} · {model} · {args.difficulty}")
    for col in ("case", "outcome", "turns", "tools", "errors", "repeats", "lab", "tokens in", "cached", "out", "cost", "secs"):
        table.add_column(col, justify="right" if col not in ("outcome",) else "left")
    for seed in range(args.start_seed, args.start_seed + args.cases):
        case = generate(seed, args.difficulty)
        console.print(f"[dim]case {case.case_id}…[/]")
        try:
            res = run_case(case, backend=backend, model=model, fixes=fixes, lab_model=args.lab_model,
                           effort=args.effort)
        except Exception as exc:  # recorded in Sentry by run_case
            console.print(f"[red]case {case.case_id} failed: {exc!r}[/]")
            continue
        results.append(res)
        if args.out:
            _append_jsonl(args.out, res, model)
        u, s = res.usage, res.tool_stats
        table.add_row(case.case_id, res.outcome, str(res.detective.turns), str(s["calls"]), str(s["errors"]),
                      str(s["duplicates"]), str(s["lab_runs"]), f"{u.input_tokens:,}", f"{u.cache_read:,}",
                      f"{u.output_tokens:,}", f"${res.cost:.3f}" if res.cost is not None else "n/a",
                      f"{res.seconds:.0f}")
    console.print(table)
    if results:
        solved = sum(r.outcome == "solved" for r in results)
        if args.difficulty in ("tie", "tiebreak"):
            console.print(f"right call {sum(r.right_call for r in results)}/{len(results)} · "
                          f"left open {sum(bool(r.left_open) for r in results)}/{len(results)}")
        costs = [r.cost for r in results if r.cost is not None]
        console.print(
            f"solved {solved}/{len(results)} · median tokens in "
            f"{statistics.median(r.usage.input_tokens for r in results):,.0f} · median "
            f"{statistics.median(r.seconds for r in results):.0f}s"
            + (f" · total est. cost ${sum(costs):.2f}" if costs else ""))
    sentry_sdk.flush()
    return 0


def cmd_case(args: argparse.Namespace) -> int:
    case = generate(args.seed, args.difficulty)
    console.print(case.briefing())
    console.print()
    console.print(spoilers(case), style="dim")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gumshoe", description="A noir detective agent, traced with Sentry.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--provider", choices=list(DEFAULT_MODELS), default=os.environ.get("GUMSHOE_PROVIDER", "anthropic"))
        sp.add_argument("--model", help="detective model (default depends on provider)")
        sp.add_argument("--lab-model", help="model for the Forensics Lab when the cheap_lab fix is on")
        sp.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"],
                        help="Claude effort for the detective (default medium)")
        sp.add_argument("--base-url", help="OpenAI-compatible base URL")
        sp.add_argument("--profile", choices=["rookie", "veteran"], default="veteran")
        sp.add_argument("--fix", action="append", default=[], choices=list(FIX_HELP), help="turn one fix on")
        sp.add_argument("--no-fix", action="append", default=[], choices=list(FIX_HELP), help="turn one fix off")
        sp.add_argument("--difficulty", choices=DIFFICULTIES, default="normal")
        sp.add_argument("--environment", default=os.environ.get("SENTRY_ENVIRONMENT", "development"))
        sp.add_argument("--sentry-debug", action="store_true")
        sp.add_argument("--send-oracle", action="store_true", help=argparse.SUPPRESS)

    s = sub.add_parser("solve", help="solve one case, narrated")
    common(s)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("-v", "--verbose", action="store_true", help="show the detective's own words")
    s.set_defaults(fn=cmd_solve)

    b = sub.add_parser("bench", help="run many cases and tabulate")
    common(b)
    b.add_argument("--cases", type=int, default=10)
    b.add_argument("--start-seed", type=int, default=100)
    b.add_argument("--out", help="append one JSON line per case to this file (for scripts/chart.py)")
    b.set_defaults(fn=cmd_bench)

    c = sub.add_parser("case", help="print a case and its solution (spoilers)")
    c.add_argument("--seed", type=int, default=7)
    c.add_argument("--difficulty", choices=DIFFICULTIES, default="normal")
    c.set_defaults(fn=cmd_case)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
