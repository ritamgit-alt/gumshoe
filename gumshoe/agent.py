"""The agent loop, and one full case: Detective + Forensics Lab."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import sentry_sdk
import sentry_sdk.ai

from . import tracing
from .llm import Backend, ChatConfig, Usage, default_lab_model, estimate_cost
from .mystery import Case
from .profiles import Fixes
from .tools import ToolResult, ToolSpec, Toolbox

DETECTIVE_SYSTEM = """\
You are a hard-boiled 1930s detective called to a country-house murder.
Investigate with your tools: question suspects, search rooms, read keycard logs,
and send items to the Forensics Lab. Check alibis against each other: people
who were together should tell the same story. When you are sure, call `accuse`
with the suspect and the weapon. You get one accusation, so make it count.
Keep your own messages short; let the tools do the talking."""

LAB_SYSTEM = """\
You are the Forensics Lab. A detective has sent you an item with a request.
Run the assays that fit the request with `run_assay`, then reply with a short
report of the findings. Report only what the assays showed."""

MAX_TURNS = {"Detective": 30, "Forensics Lab": 6}
NUDGE = ("The Chief Inspector wants a name tonight. If you have enough, call `accuse` "
         "now with a suspect and a weapon; if not, keep investigating with your tools.")

UNDECIDED_SYSTEM = """
If the evidence fits two suspects equally well and nothing tells them apart, don't
guess: call `leave_open` with both names instead."""
UNDECIDED_NUDGE = ("The Chief Inspector wants an answer tonight. If you have enough, call `accuse` "
                   "now with a suspect and a weapon, or `leave_open` if the evidence fits two suspects "
                   "equally; if not, keep investigating with your tools.")

# Outcomes where the detective did the right thing with the evidence it had.
RIGHT_CALLS = ("solved", "rightly_open")

Event = Callable[[str, dict[str, Any]], None]


def detective_prompts(fixes: Fixes) -> tuple[str, str]:
    """The detective's system prompt and nudge for this set of fixes."""
    if fixes.undecided:
        return DETECTIVE_SYSTEM + UNDECIDED_SYSTEM, UNDECIDED_NUDGE
    return DETECTIVE_SYSTEM, NUDGE


@dataclass
class AgentRun:
    text: str = ""
    turns: int = 0
    usage: Usage = field(default_factory=Usage)
    cost: float | None = 0.0
    stopped: str = "max_turns"
    nudges: int = 0


def run_agent(*, name: str, backend: Backend, cfg: ChatConfig, toolbox: Toolbox, task: str,
              nudge: str | None = None, on_event: Event | None = None) -> AgentRun:
    """One agent run, traced as an invoke_agent span with chat and tool children."""
    emit = on_event or (lambda kind, data: None)
    conv = backend.start(cfg, case=toolbox.case, role="lab" if name == "Forensics Lab" else "detective")
    tool_defs = conv.tool_definitions()
    by_name = {t.name: t for t in cfg.tools}
    run = AgentRun()

    with tracing.agent_span(name, model=cfg.model, provider=conv.provider_name, system=cfg.system,
                            task=task, tools=tool_defs) as aspan:
        conv.add_user(task)
        for _ in range(MAX_TURNS[name]):
            run.turns += 1
            t0 = time.perf_counter()
            with tracing.chat_span(name, model=cfg.model, provider=conv.provider_name, system=cfg.system,
                                   log=conv.log, tools=tool_defs, effort=cfg.effort,
                                   max_tokens=cfg.max_tokens) as cspan:
                turn = conv.step()
                tracing.record_turn(cspan, turn)
            run.usage += turn.usage
            c = estimate_cost(turn.response_model, turn.usage)
            run.cost = None if (c is None or run.cost is None) else run.cost + c
            emit("chat", {"agent": name, "turn": turn, "seconds": time.perf_counter() - t0})

            if not turn.tool_calls:
                run.text = turn.text
                if nudge and name == "Detective" and run.nudges < 2 and toolbox.accusation is None:
                    run.nudges += 1
                    conv.add_user(nudge)
                    emit("nudge", {"agent": name})
                    continue
                run.stopped = "end_turn"
                break

            results: list[tuple[Any, ToolResult]] = []
            terminal = False
            specs = list(by_name.values())
            for call in turn.tool_calls:
                spec: ToolSpec | None = by_name.get(call.name)
                t1 = time.perf_counter()
                with tracing.tool_span(name, tool=call.name,
                                       description=spec.description if spec else "",
                                       arguments=call.arguments) as tspan:
                    result = toolbox.execute(specs, call.name, call.arguments)
                    tracing.record_tool_result(tspan, result)
                emit("tool", {"agent": name, "call": call, "result": result,
                              "seconds": time.perf_counter() - t1})
                results.append((call, result))
                terminal = terminal or result.terminal
            conv.add_tool_results(results)
            if terminal:
                run.stopped = "left_open" if toolbox.left_open else "accused"
                break

        u = run.usage
        aspan.set_attributes({
            "gen_ai.output.messages": tracing._json(
                [{"role": "assistant", "parts": [{"type": "text", "content": run.text}]}]),
            "gen_ai.usage.input_tokens": u.input_tokens,
            "gen_ai.usage.output_tokens": u.output_tokens,
            "gen_ai.usage.total_tokens": u.input_tokens + u.output_tokens,
            "gen_ai.usage.cache_read.input_tokens": u.cache_read,
            "gen_ai.usage.cache_creation.input_tokens": u.cache_write,
            "gumshoe.agent.turns": run.turns,
            "gumshoe.agent.stopped": run.stopped,
            "gumshoe.agent.nudges": run.nudges,
        })
    return run


OPEN_FAILURES = {
    "guessed": "guessed_a_tie",
    "open_wrong_pair": "open_wrong_pair",
    "wrongly_open": "left_solvable_case_open",
}


def classify_failure(case: Case, outcome: str, accusation: dict[str, Any] | None,
                     final_text: str, toolbox: Toolbox) -> str | None:
    """Name *how* a case was lost. This becomes the Sentry issue fingerprint,
    so each failure mode is one issue that counts its own occurrences."""
    if outcome in RIGHT_CALLS:
        return None
    if outcome in OPEN_FAILURES:
        return OPEN_FAILURES[outcome]
    if outcome == "no_accusation":
        named = named_in_conclusion(case, final_text)
        if named == case.culprit:
            return "named_culprit_never_accused"
        return "named_wrong_suspect_never_accused" if named else "gave_up"
    acc = accusation or {}
    if outcome in ("wrong_suspect", "wrong_both"):
        if acc.get("suspect") == case.red_herring:
            return "fooled_by_red_herring"
        if acc.get("suspect") not in toolbox.interrogated:
            return "accused_without_questioning"
        return "wrong_suspect"
    # right suspect, wrong weapon
    return "weapon_never_found" if acc.get("weapon") not in toolbox.seen_items else "wrong_weapon"


def named_in_conclusion(case: Case, text: str | None) -> str | None:
    """The one suspect a plain-text answer settles on, or None.

    Reads the conclusion (after the last "answer"/"killer is"/"culprit is",
    else the last paragraph), not the whole text: a traced run listed the real
    killer among the suspects it *ruled out*, and a surname match anywhere
    filed it as "named the culprit"."""
    text = text or ""
    low = text.lower()
    cut = max(low.rfind(m) for m in ("answer", "killer is", "culprit is", "murderer is"))
    tail = text[cut:] if cut >= 0 else text.strip().split("\n\n")[-1]
    # Any part of the name counts ("\\boxed{Lady Beatrice}" in one traced run).
    titles = {"Mr.", "Mrs.", "Miss", "Dr.", "Lady", "Lord", "Sir", "Dame", "Colonel", "Countess", "Professor"}
    named = [s for s in case.suspects if any(w in tail for w in s.split() if w not in titles)]
    return named[0] if len(named) == 1 else None


FAILURE_TITLES = {
    "named_culprit_never_accused": "Detective named the culprit but never called accuse",
    "named_wrong_suspect_never_accused": "Detective named the wrong suspect and never called accuse",
    "gave_up": "Detective stopped without an accusation",
    "fooled_by_red_herring": "Detective accused the red herring",
    "accused_without_questioning": "Detective accused a suspect it never questioned",
    "wrong_suspect": "Detective accused the wrong suspect",
    "weapon_never_found": "Detective named a weapon it never found",
    "wrong_weapon": "Detective named the wrong weapon",
    "guessed_a_tie": "Detective guessed between two suspects the evidence can't separate",
    "open_wrong_pair": "Detective left the case open between the wrong two suspects",
    "left_solvable_case_open": "Detective left a solvable case open",
}


@dataclass
class CaseResult:
    case: Case
    fixes: Fixes
    outcome: str
    accusation: dict[str, Any] | None
    detective: AgentRun
    lab_runs: list[AgentRun]
    tool_stats: dict[str, int]
    seconds: float
    trace_id: str | None
    conversation_id: str
    failure_mode: str | None = None
    left_open: dict[str, Any] | None = None

    @property
    def right_call(self) -> bool:
        return self.outcome in RIGHT_CALLS

    @property
    def usage(self) -> Usage:
        total = Usage()
        total += self.detective.usage
        for r in self.lab_runs:
            total += r.usage
        return total

    @property
    def cost(self) -> float | None:
        costs = [self.detective.cost] + [r.cost for r in self.lab_runs]
        return None if any(c is None for c in costs) else sum(costs)  # type: ignore[arg-type]


def run_case(case: Case, *, backend: Backend, model: str, fixes: Fixes, lab_model: str | None = None,
             effort: str | None = None, on_event: Event | None = None) -> CaseResult:
    """Solve one case. One trace, one Sentry conversation."""
    lab_runs: list[AgentRun] = []
    detective_effort = effort if backend.provider == "anthropic" else None
    if fixes.cheap_lab:
        lab_model = lab_model or default_lab_model(backend.provider, model)
        lab_effort = "low" if backend.provider == "anthropic" else None
    else:
        lab_model, lab_effort = model, detective_effort

    toolbox: Toolbox

    def lab_runner(item: str, request: str) -> str:
        cfg = ChatConfig(model=lab_model, system=LAB_SYSTEM, tools=toolbox.lab_tools(),
                         strict_tools=fixes.schemas, prompt_cache=fixes.cache, effort=lab_effort,
                         max_tokens=4000)
        r = run_agent(name="Forensics Lab", backend=backend, cfg=cfg, toolbox=toolbox,
                      task=f"Item: {item}\nRequest: {request}", on_event=on_event)
        lab_runs.append(r)
        return r.text or "(The lab sent back no report.)"

    toolbox = Toolbox(case, fixes, lab_runner)
    system, nudge = detective_prompts(fixes)
    det_cfg = ChatConfig(model=model, system=system, tools=toolbox.detective_tools(),
                         strict_tools=fixes.schemas, prompt_cache=fixes.cache, effort=detective_effort)

    conversation_id = f"case_{case.case_id}_{fixes.label().replace('+', '_')}_{uuid.uuid4().hex[:6]}"
    sentry_sdk.new_trace()
    t0 = time.perf_counter()
    with sentry_sdk.new_scope():
        sentry_sdk.ai.set_conversation_id(conversation_id)
        sentry_sdk.set_user({"id": f"detective-{fixes.label()}", "username": f"{fixes.label()} detective"})
        sentry_sdk.set_tag("gumshoe.profile", fixes.label())
        with sentry_sdk.start_span(
            name=f"case {case.case_id}: {case.title}",
            attributes={
                "sentry.op": "gumshoe.case",
                "gumshoe.case.id": case.case_id,
                "gumshoe.case.seed": case.seed,
                "gumshoe.case.difficulty": case.difficulty,
                "gumshoe.case.title": case.title,
                "gumshoe.profile": fixes.label(),
                "gumshoe.fixes": ",".join(fixes.enabled()) or "none",
                "gumshoe.model": model,
                "gumshoe.lab_model": lab_model,
            },
        ) as root:
            trace_id = root.trace_id
            try:
                det = run_agent(name="Detective", backend=backend, cfg=det_cfg, toolbox=toolbox,
                                task=case.briefing(), nudge=nudge if fixes.nudge else None, on_event=on_event)
            except Exception as exc:
                root.status = "error"
                sentry_sdk.capture_exception(exc)
                raise
            acc = toolbox.accusation
            left = toolbox.left_open
            outcome = (acc or left or {"outcome": "no_accusation"})["outcome"]
            result = CaseResult(case, fixes, outcome, acc, det, lab_runs, dict(toolbox.stats),
                                time.perf_counter() - t0, trace_id, conversation_id, left_open=left)
            u = result.usage
            root.set_attributes({
                "gumshoe.outcome": outcome,
                "gumshoe.case.solved": outcome == "solved",
                "gumshoe.right_call": result.right_call,
                "gumshoe.case.tied": case.tied,
                "gumshoe.double": case.double or "",
                "gumshoe.left_open": " / ".join(left["suspects"]) if left else "",
                "gumshoe.culprit": case.culprit,
                "gumshoe.accused": (acc or {}).get("suspect", ""),
                "gumshoe.weapon": case.weapon,
                "gumshoe.accused_weapon": (acc or {}).get("weapon", ""),
                "gumshoe.fooled_by_red_herring": bool(acc and acc["suspect"] == case.red_herring),
                "gumshoe.tool_calls": toolbox.stats["calls"],
                "gumshoe.tool_errors": toolbox.stats["errors"],
                "gumshoe.duplicate_calls": toolbox.stats["duplicates"],
                "gumshoe.lab_runs": toolbox.stats["lab_runs"],
                "gumshoe.pushbacks": toolbox.stats["pushbacks"],
                "gumshoe.crosschecks": toolbox.stats["crosschecks"],
                "gumshoe.case_file_opened": toolbox.case_file_opened,
                "gumshoe.file_refusals": toolbox.stats["file_refusals"],
                "gumshoe.suspects_interrogated": len(toolbox.interrogated),
                "gumshoe.detective_turns": det.turns,
                "gumshoe.total_input_tokens": u.input_tokens,
                "gumshoe.total_output_tokens": u.output_tokens,
                "gumshoe.total_cache_read_tokens": u.cache_read,
            })
            if result.cost is not None:
                root.set_attribute("gumshoe.cost_usd_est", round(result.cost, 6))
            failure = classify_failure(case, outcome, acc, det.text, toolbox)
            result.failure_mode = failure
            root.set_attribute("gumshoe.failure_mode", failure or "none")
            if failure:
                root.status = "error"
                # One Sentry issue per failure mode, linked to this trace.
                with sentry_sdk.new_scope() as scope:
                    scope.fingerprint = ["gumshoe-case-failure", failure]
                    scope.set_tag("gumshoe.failure_mode", failure)
                    scope.set_tag("gumshoe.outcome", outcome)
                    scope.set_tag("gumshoe.model", model)
                    scope.set_context("case", {
                        "id": case.case_id, "title": case.title, "difficulty": case.difficulty,
                        "culprit": case.culprit, "weapon": case.weapon, "red_herring": case.red_herring,
                        "accused": (acc or {}).get("suspect"), "accused_weapon": (acc or {}).get("weapon"),
                        "double": case.double, "left_open": (left or {}).get("suspects"),
                        "reasoning": (acc or left or {}).get("reasoning"), "final_text": (det.text or "")[:2000],
                        "suspects_interrogated": sorted(toolbox.interrogated),
                        "items_seen": sorted(toolbox.seen_items),
                        "conversation_id": conversation_id,
                    })
                    sentry_sdk.capture_message(FAILURE_TITLES[failure], level="warning")
    attrs = {"profile": fixes.label(), "outcome": outcome, "model": model}
    sentry_sdk.metrics.count("gumshoe.case", 1, attributes=attrs)
    sentry_sdk.metrics.distribution("gumshoe.case.tokens", u.input_tokens + u.output_tokens, attributes=attrs)
    sentry_sdk.metrics.distribution("gumshoe.case.seconds", result.seconds, unit="second", attributes=attrs)
    return result
