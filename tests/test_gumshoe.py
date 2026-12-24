"""Offline checks: no model, no network.

The oracle backend plays the detective, and a capturing transport stands in
for Sentry, so these tests see exactly the spans a real run would send.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from gumshoe import tracing
from gumshoe.agent import run_case
from gumshoe.llm import Backend
from gumshoe.mystery import generate
from gumshoe.profiles import build_fixes
from gumshoe.tools import Toolbox


class Capture(Transport):
    def __init__(self, options: Any = None):
        super().__init__(options)
        self.items: list[tuple[str, Any]] = []

    def capture_envelope(self, envelope: Any) -> None:
        for item in envelope.items:
            payload = item.payload.json if item.payload.json is not None else json.loads(item.payload.get_bytes() or b"null")
            self.items.append((item.type, payload))


@pytest.fixture()
def capture():
    t = Capture()
    tracing.init("https://public@example.ingest.sentry.io/1", transport=t)
    yield t
    sentry_sdk.flush()
    sentry_sdk.get_client().close()


def _spans(t: Capture) -> list[dict[str, Any]]:
    sentry_sdk.flush()
    out = []
    for kind, payload in t.items:
        if kind == "span":
            out.extend(payload.get("items", [payload]) if isinstance(payload, dict) else payload)
    return out


def _attr(span: dict[str, Any], key: str) -> Any:
    v = span.get("attributes", {}).get(key)
    return v.get("value") if isinstance(v, dict) else v


@pytest.mark.parametrize("seed", range(40))
@pytest.mark.parametrize("difficulty", ["normal", "hard"])
def test_every_case_is_solvable(seed: int, difficulty: str) -> None:
    c = generate(seed, difficulty)
    culprit = c.suspects[c.culprit]
    # Alibi path: someone the culprit names as company does not name them back.
    for name in culprit.claimed_company:
        assert c.culprit not in c.suspects[name].claimed_company
    # Forensics path: the trait triple is unique.
    triple = (culprit.fabric, culprit.hand, culprit.smoke)
    assert sum((s.fabric, s.hand, s.smoke) == triple for s in c.suspects.values()) == 1
    assert c.weapon in c.items and c.items[c.weapon] != c.murder_room
    assert c.murder_room not in [s.claimed_room for s in c.suspects.values()]


def test_same_seed_same_case() -> None:
    a, b = generate(11), generate(11)
    assert a.briefing() == b.briefing() and a.culprit == b.culprit


def test_rookie_tools_are_noisy_and_strict_about_names() -> None:
    c = generate(5)
    rookie = Toolbox(c, build_fixes("rookie"))
    vet = Toolbox(c, build_fixes("veteran"))
    room = c.murder_room
    r1 = rookie.execute(rookie.detective_tools(), "inspect_room", {"room": room})
    r2 = vet.execute(vet.detective_tools(), "inspect_room", {"room": room})
    assert len(r1.content) > 5 * len(r2.content)
    surname = c.culprit.split()[-1]
    bad = rookie.execute(rookie.detective_tools(), "interrogate", {"suspect": surname})
    good = vet.execute(vet.detective_tools(), "interrogate", {"suspect": surname})
    assert bad.is_error and bad.error_type == "KeyError"
    assert not good.is_error


def test_memo_skips_repeat_lab_runs() -> None:
    c = generate(5)
    calls = []
    for profile in ("rookie", "veteran"):
        tb = Toolbox(c, build_fixes(profile), lab_runner=lambda i, r: calls.append(profile) or "ok")
        for _ in range(3):
            res = tb.execute(tb.detective_tools(), "send_to_lab", {"item": c.weapon, "request": "blood"})
        assert res.duplicate
    assert calls.count("rookie") == 3 and calls.count("veteran") == 1


@pytest.mark.parametrize("profile", ["rookie", "veteran"])
def test_trace_shape(capture: Capture, profile: str) -> None:
    case = generate(7)
    res = run_case(case, backend=Backend("oracle"), model="oracle", fixes=build_fixes(profile))
    assert res.outcome == "solved"
    spans = _spans(capture)
    ops = [_attr(s, "sentry.op") for s in spans]
    assert ops.count("gumshoe.case") == 1
    assert ops.count("gen_ai.invoke_agent") == 1 + res.tool_stats["lab_runs"]
    assert ops.count("gen_ai.chat") >= 10
    # detective and lab tool calls all go through the one toolbox
    assert ops.count("gen_ai.execute_tool") == res.tool_stats["calls"]

    by_id = {s["span_id"]: s for s in spans}
    root = next(s for s in spans if _attr(s, "sentry.op") == "gumshoe.case")
    assert _attr(root, "gumshoe.outcome") == "solved"
    assert _attr(root, "gumshoe.case.solved") is True
    assert len({s["trace_id"] for s in spans}) == 1

    # Every gen_ai span carries the conversation id; the lab's agent span is
    # nested under the detective's send_to_lab tool span.
    for s in spans:
        if str(_attr(s, "sentry.op")).startswith("gen_ai."):
            assert _attr(s, "gen_ai.conversation.id") == res.conversation_id
    lab = [s for s in spans if _attr(s, "gen_ai.agent.name") == "Forensics Lab"
           and _attr(s, "sentry.op") == "gen_ai.invoke_agent"]
    assert lab
    for s in lab:
        parent = by_id[s["parent_span_id"]]
        assert _attr(parent, "gen_ai.tool.name") == "send_to_lab"

    chat = next(s for s in spans if _attr(s, "sentry.op") == "gen_ai.chat")
    msgs = json.loads(_attr(chat, "gen_ai.input.messages"))
    assert msgs[0]["role"] == "user" and msgs[0]["parts"][0]["content"].startswith("Case #0007")
    assert _attr(chat, "gen_ai.usage.input_tokens") > 0


def test_tool_errors_mark_spans(capture: Capture) -> None:
    from gumshoe.agent import run_agent
    from gumshoe.llm import ChatConfig, OracleConversation, ToolCall

    case = generate(3)
    tb = Toolbox(case, build_fixes("rookie"))

    class Clumsy(OracleConversation):
        def _make_plan(self, task):
            return [("interrogate", {"suspect": "the butler"}),
                    ("accuse", {"suspect": case.culprit, "weapon": case.weapon, "reasoning": "x"})]

    class B(Backend):
        def start(self, cfg, *, case=None, role="detective"):
            return Clumsy(cfg, case, role)

    with sentry_sdk.start_span(name="t"):
        run_agent(name="Detective", backend=B("oracle"), toolbox=tb, task=case.briefing(),
                  cfg=ChatConfig(model="oracle", system="s", tools=tb.detective_tools()))
    spans = _spans(capture)
    bad = next(s for s in spans if _attr(s, "gen_ai.tool.name") == "interrogate")
    assert bad["status"] == "error"
    assert _attr(bad, "error.type") == "KeyError"


def test_diligence_pushes_back_once() -> None:
    c = generate(7)
    tb = Toolbox(c, build_fixes("veteran"))
    tools = tb.detective_tools()
    hasty = {"suspect": c.red_herring, "weapon": "ceremonial dagger", "reasoning": "keycard log"}
    first = tb.execute(tools, "accuse", hasty)
    assert not first.terminal and "Chief Inspector" in first.content
    second = tb.execute(tools, "accuse", hasty)
    assert second.terminal and tb.accusation["outcome"] != "solved"
    rookie = Toolbox(c, build_fixes("rookie"))
    assert rookie.execute(rookie.detective_tools(), "accuse", hasty).terminal


def test_labels() -> None:
    assert build_fixes("veteran").label() == "veteran"
    assert build_fixes("veteran", disable=["diligence"]).label() == "veteran-no-diligence"
    assert build_fixes("rookie", enable=["cache"]).label() == "rookie+cache"


def test_failures_become_grouped_issues(capture: Capture) -> None:
    from gumshoe.agent import classify_failure
    from gumshoe.llm import OracleConversation

    case = generate(7)

    class Rambler(OracleConversation):
        """Names the culprit in prose and never calls accuse (the rookie run)."""
        def _make_plan(self, task):
            return [] if self.role == "detective" else super()._make_plan(task)

        def step(self):
            turn = super().step()
            if self.role == "detective":
                turn.text = f"The killer is {case.culprit}."
            return turn

    class B(Backend):
        def start(self, cfg, *, case=None, role="detective"):
            return Rambler(cfg, case, role)

    res = run_case(case, backend=B("oracle"), model="oracle", fixes=build_fixes("rookie"))
    assert res.outcome == "no_accusation"
    assert res.failure_mode == "named_culprit_never_accused"
    sentry_sdk.flush()
    events = [p for k, p in capture.items if k == "event"]
    assert events and events[0]["fingerprint"] == ["gumshoe-case-failure", "named_culprit_never_accused"]
    assert events[0]["contexts"]["trace"]["trace_id"] == res.trace_id

    tb = Toolbox(case, build_fixes("veteran"))
    assert classify_failure(case, "wrong_suspect", {"suspect": case.red_herring, "weapon": case.weapon},
                            "", tb) == "fooled_by_red_herring"
    assert classify_failure(case, "wrong_weapon", {"suspect": case.culprit, "weapon": case.weapon},
                            "", tb) == "weapon_never_found"


def test_evidence_is_not_a_weapon() -> None:
    case = generate(7)
    for profile in ("rookie", "veteran"):
        tb = Toolbox(case, build_fixes(profile))
        res = tb.execute(tb.detective_tools(), "accuse", {"suspect": case.culprit, "weapon": "ash sample", "reasoning": "x"})
        assert res.is_error and not res.terminal and tb.accusation is None


def _accuse(tb, suspect, weapon):
    return tb.execute(tb.detective_tools(), "accuse", {"suspect": suspect, "weapon": weapon, "reasoning": "x"})


def test_crosscheck_sends_back_contradicted_accusations() -> None:
    case = generate(7)
    tb = Toolbox(case, build_fixes("veteran", enable=["crosscheck"], disable=["diligence"]))
    herring = case.red_herring
    # Nothing analysed yet: refused, and told what the lab can test.
    r = _accuse(tb, herring, case.weapon)
    assert not r.terminal and "no scene evidence" in r.content and "never questioned" in r.content
    # Ash analysed, herring questioned: the contradiction is spelled out.
    tb.run_assay("ash sample", "ash")
    tb.interrogate(herring)
    r = _accuse(tb, herring, case.weapon)
    smoke = case.suspects[herring].smoke
    assert not r.terminal and "ash at the scene came from the killer" in r.content and smoke in r.content
    # The culprit, once questioned, passes.
    tb.interrogate(case.culprit)
    r = _accuse(tb, case.culprit, case.weapon)
    assert r.terminal and tb.accusation["outcome"] == "solved"
    assert tb.stats["crosschecks"] == 2


def test_crosscheck_gives_up_after_three() -> None:
    case = generate(7)
    tb = Toolbox(case, build_fixes("veteran", enable=["crosscheck"], disable=["diligence"]))
    for _ in range(3):
        assert not _accuse(tb, case.red_herring, case.weapon).terminal
    assert _accuse(tb, case.red_herring, case.weapon).terminal


def test_crosscheck_label_keeps_veteran_comparable() -> None:
    assert build_fixes("veteran").crosscheck is False
    assert build_fixes("veteran", enable=["crosscheck"]).label() == "veteran+crosscheck"


def test_oracle_still_solves_with_crosscheck(capture: Capture) -> None:
    res = run_case(generate(7), backend=Backend("oracle"), model="oracle",
                   fixes=build_fixes("veteran", enable=["crosscheck"]))
    assert res.outcome == "solved"


def test_crosscheck_says_when_an_accusation_repeats() -> None:
    case = generate(7)
    tb = Toolbox(case, build_fixes("veteran", enable=["crosscheck"], disable=["diligence"]))
    first = _accuse(tb, case.red_herring, case.weapon)
    again = _accuse(tb, case.red_herring, case.weapon)
    assert "same accusation" not in first.content and "same accusation" in again.content


def test_raw_lab_passes_the_bench_results_through() -> None:
    case = generate(7)

    def lab(tb):
        def run(item, request):
            tb.run_assay(item, "fibers")
            return "Consistent with the silk curtain cord."  # a lab agent's spin
        return run

    for fix, expect in ((["raw_lab"], True), ([], False)):
        tb = Toolbox(case, build_fixes("veteran", enable=fix))
        tb.lab_runner = lab(tb)
        out = tb.execute(tb.detective_tools(), "send_to_lab",
                         {"item": "victim's clothing", "request": "silk cord fibres?"}).content
        fabric = case.suspects[case.culprit].fabric
        assert ("verbatim from the lab bench" in out and f"Foreign fibres: {fabric}" in out) == expect


def test_named_in_conclusion_reads_the_answer_not_every_mention() -> None:
    from gumshoe.agent import named_in_conclusion
    case = generate(7)
    pike, ashworth = case.culprit, case.red_herring
    p, a = pike.split()[-1], ashworth.split()[-1]
    # The traced rookie run (97048c2c): ruled the killer out, answered the red herring.
    text = (f"Other suspects (Dr. Leclerc and Mrs. {p}) were not in the Ballroom.\n\n"
            f"**Answer:** Lady Beatrice {a}.")
    assert named_in_conclusion(case, text) == ashworth
    assert named_in_conclusion(case, f"**Answer:** The killer is **Mrs. Hester {p}**.") == pike
    assert named_in_conclusion(case, "I need more evidence before I decide.") is None
    # Traced rerun 8b31b094: first name only, LaTeX-boxed.
    first = ashworth.split()[1]
    assert named_in_conclusion(case, f"**Final Answer:**  \\boxed{{Lady\\ {first}}}") == ashworth


def test_casefile_tool_gathers_everything_and_names_nobody():
    from gumshoe.mystery import generate
    from gumshoe.profiles import build_fixes
    from gumshoe.tools import Toolbox
    case = generate(104)
    assert "open_case_file" not in [t.name for t in Toolbox(case, build_fixes("veteran")).detective_tools()]
    tb = Toolbox(case, build_fixes("veteran", ["casefile"]))
    specs = tb.detective_tools()
    text = tb.execute(specs, "open_case_file", {}).content
    for name in case.suspects:
        assert name in text
    culprit = case.suspects[case.culprit]
    assert f"Foreign fibres: {culprit.fabric}" in text
    assert f"consistent with {culprit.smoke}" in text
    assert "Positive for human blood" in text
    assert "Culprit" not in text and "red herring" not in text.lower()
    # Everything is now collected, so diligence has nothing to push back on.
    res = tb.execute(specs, "accuse", {"suspect": case.culprit, "weapon": case.weapon, "reasoning": "x"})
    assert res.terminal and tb.accusation["outcome"] == "solved"


def test_matchtable_compares_every_suspect_with_the_findings():
    from gumshoe.mystery import generate
    from gumshoe.profiles import build_fixes
    from gumshoe.tools import Toolbox
    case = generate(100)
    plain = Toolbox(case, build_fixes("veteran", ["casefile"]))
    assert "compares with the forensic findings" not in plain.open_case_file().content
    tb = Toolbox(case, build_fixes("veteran", ["casefile", "matchtable"]))
    text = tb.open_case_file().content
    lines = {ln.split(":")[0][2:]: ln for ln in text.splitlines() if "(3 of 3)" in ln or "of 3)" in ln}
    assert "(3 of 3)" in lines[case.culprit]
    assert all("(3 of 3)" not in ln for n, ln in lines.items() if n != case.culprit)


def test_mustfile_refuses_accusations_until_the_case_file_is_open():
    from gumshoe.mystery import generate
    from gumshoe.profiles import build_fixes
    from gumshoe.tools import Toolbox
    case = generate(101)
    acc = {"suspect": case.culprit, "weapon": case.weapon, "reasoning": "x"}
    # Without mustfile, nothing changes.
    tb = Toolbox(case, build_fixes("veteran", ["casefile"]))
    assert not tb.execute(tb.detective_tools(), "accuse", acc).data.get("file_refusal")
    # With it: refused until the file is opened, then the accusation goes through.
    tb = Toolbox(case, build_fixes("veteran", ["casefile", "mustfile"]))
    specs = tb.detective_tools()
    res = tb.execute(specs, "accuse", acc)
    assert res.data["file_refusal"] and not res.terminal and "open_case_file" in res.content
    tb.execute(specs, "open_case_file", {})
    assert tb.case_file_opened
    res = tb.execute(specs, "accuse", acc)
    assert res.terminal and tb.accusation["outcome"] == "solved"
    # And it gives up after two refusals, so a stubborn model can't loop forever.
    tb = Toolbox(case, build_fixes("veteran", ["casefile", "mustfile"]))
    specs = tb.detective_tools()
    for _ in range(2):
        assert tb.execute(specs, "accuse", acc).data.get("file_refusal")
    assert not (tb.execute(specs, "accuse", acc).data or {}).get("file_refusal")


# -- ties: two suspects the evidence can't tell apart ------------------------

TIE_FIXES = ["casefile", "matchtable", "mustfile", "undecided"]


def _evidence(case) -> str:
    """Everything a detective could ever read in this case."""
    tb = Toolbox(case, build_fixes("veteran", ["casefile", "matchtable"]))
    return tb.open_case_file().content


def _same_if_swapped(text: str, a: str, b: str) -> bool:
    """True if swapping two names leaves the evidence saying the same thing.

    Order inside a line, and of the lines, isn't evidence (suspects are listed
    in random order), so compare sorted entries.
    """
    def norm(t: str) -> list[str]:
        lines = []
        for ln in t.splitlines():
            head, sep, entries = ln.partition(" entries: ")
            lines.append(head + sep + "; ".join(sorted(entries.replace(". (Reader", "; (Reader").split("; "))))
        return sorted(lines)
    return norm(text) == norm(text.replace(a, "\0").replace(b, a).replace("\0", b))


@pytest.mark.parametrize("seed", [*range(400, 460), *range(1000, 1200)])
def test_a_tie_cannot_be_broken_by_any_evidence(seed: int) -> None:
    c = generate(seed, "tie")
    assert c.tied and c.double and c.double != c.culprit
    assert _same_if_swapped(_evidence(c), c.culprit, c.double)
    # Exactly those two match all three clues, and neither is the red herring.
    table = [ln for ln in _evidence(c).splitlines() if "(3 of 3)" in ln]
    assert sorted(ln[2:].split(":")[0] for ln in table) == sorted([c.culprit, c.double])
    assert c.red_herring not in (c.culprit, c.double)
    # Nobody else's story is broken: every other suspect is backed by someone.
    for n, s in c.suspects.items():
        backed = any(n in c.suspects[m].claimed_company for m in s.claimed_company)
        assert backed == (n not in (c.culprit, c.double))


@pytest.mark.parametrize("seed", [*range(400, 460), *range(1000, 1200)])
def test_a_tiebreak_is_the_same_case_with_one_clue_changed(seed: int) -> None:
    tie, brk = generate(seed, "tie"), generate(seed, "tiebreak")
    assert (tie.culprit, tie.double, tie.weapon) == (brk.culprit, brk.double, brk.weapon)
    assert tie.briefing() == brk.briefing() and not brk.tied
    a, b = _evidence(tie).splitlines(), _evidence(brk).splitlines()
    changed = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    # Only the double's description, and their row in the match table.
    assert len(changed) == 2 and all(x.startswith(f"- {tie.double}:") for x, _ in changed)
    assert "(3 of 3)" in changed[1][0] and "(2 of 3)" in changed[1][1]
    assert [ln for ln in b if "(3 of 3)" in ln][0].startswith(f"- {brk.culprit}:")
    assert not _same_if_swapped(_evidence(brk), brk.culprit, brk.double)


def test_undecided_is_only_offered_when_the_fix_is_on() -> None:
    from gumshoe.agent import DETECTIVE_SYSTEM, NUDGE, detective_prompts
    case = generate(400, "tie")
    off, on = build_fixes("veteran", TIE_FIXES[:3]), build_fixes("veteran", TIE_FIXES)
    assert "leave_open" not in [t.name for t in Toolbox(case, off).detective_tools()]
    assert "leave_open" in [t.name for t in Toolbox(case, on).detective_tools()]
    assert detective_prompts(off) == (DETECTIVE_SYSTEM, NUDGE)
    assert all("leave_open" in p for p in detective_prompts(on))


def _open(tb, a, b):
    return tb.execute(tb.detective_tools(), "leave_open",
                      {"suspect_1": a, "suspect_2": b, "reasoning": "x"})


def test_leave_open_needs_the_case_file_and_two_different_people() -> None:
    case = generate(400, "tie")
    tb = Toolbox(case, build_fixes("veteran", TIE_FIXES))
    first = _open(tb, case.culprit, case.double)
    assert first.data["file_refusal"] and not first.terminal and "open_case_file" in first.content
    tb.execute(tb.detective_tools(), "open_case_file", {})
    same = _open(tb, case.culprit, case.culprit)
    assert same.is_error and not same.terminal
    done = _open(tb, case.double, case.culprit)  # either order
    assert done.terminal and tb.left_open["outcome"] == "rightly_open" and tb.accusation is None


def test_every_way_to_close_a_tie_or_a_tiebreak_is_graded() -> None:
    tie, brk = generate(400, "tie"), generate(400, "tiebreak")
    other = tie.red_herring
    assert tie.grade_open(tie.culprit, tie.double) == "rightly_open"
    assert tie.grade_open(tie.culprit, other) == "open_wrong_pair"
    # Naming either one is a guess, even when the guess is lucky.
    assert tie.grade(tie.culprit, tie.weapon) == tie.grade(tie.double, tie.weapon) == "guessed"
    assert tie.grade(other, tie.weapon) == "wrong_suspect"
    # The tiebreak has an answer, so leaving it open is wrong.
    assert brk.grade_open(brk.culprit, brk.double) == "wrongly_open"
    assert brk.grade(brk.culprit, brk.weapon) == "solved"
    assert brk.grade(brk.double, brk.weapon) == "wrong_suspect"


@pytest.mark.parametrize("difficulty,outcome", [("tie", "rightly_open"), ("tiebreak", "solved")])
def test_tie_run_is_traced_as_the_right_call(capture: Capture, difficulty: str, outcome: str) -> None:
    case = generate(400, difficulty)
    res = run_case(case, backend=Backend("oracle"), model="oracle", fixes=build_fixes("veteran", TIE_FIXES))
    assert res.outcome == outcome and res.right_call and res.failure_mode is None
    root = next(s for s in _spans(capture) if _attr(s, "sentry.op") == "gumshoe.case")
    assert _attr(root, "gumshoe.outcome") == outcome
    assert _attr(root, "gumshoe.right_call") is True
    assert _attr(root, "gumshoe.case.solved") is (outcome == "solved")
    assert _attr(root, "gumshoe.case.tied") is (difficulty == "tie")
    assert not [p for k, p in capture.items if k == "event"]


@pytest.mark.parametrize("difficulty,plan,failure", [
    ("tie", "accuse", "guessed_a_tie"),
    ("tiebreak", "leave_open", "left_solvable_case_open"),
])
def test_wrong_calls_on_ties_become_issues(capture: Capture, difficulty: str, plan: str, failure: str) -> None:
    from gumshoe.llm import OracleConversation
    case = generate(400, difficulty)
    last = {"accuse": ("accuse", {"suspect": case.culprit, "weapon": case.weapon, "reasoning": "x"}),
            "leave_open": ("leave_open", {"suspect_1": case.culprit, "suspect_2": case.double, "reasoning": "x"})}

    class Scripted(OracleConversation):
        def _make_plan(self, task):
            return [("open_case_file", {}), last[plan]]

    class B(Backend):
        def start(self, cfg, *, case=None, role="detective"):
            return Scripted(cfg, case, role)

    res = run_case(case, backend=B("oracle"), model="oracle", fixes=build_fixes("veteran", TIE_FIXES))
    assert not res.right_call and res.failure_mode == failure
    sentry_sdk.flush()
    events = [p for k, p in capture.items if k == "event"]
    assert events[0]["fingerprint"] == ["gumshoe-case-failure", failure]


def test_tie_rows_can_be_counted_from_the_results_file(tmp_path) -> None:
    from gumshoe.cli import _append_jsonl
    case = generate(400, "tie")
    res = run_case(case, backend=Backend("oracle"), model="oracle", fixes=build_fixes("veteran", TIE_FIXES))
    out = tmp_path / "ties.jsonl"
    _append_jsonl(str(out), res, "oracle")
    row = json.loads(out.read_text())
    assert row["difficulty"] == "tie" and row["outcome"] == "rightly_open" and row["right_call"] is True
    assert row["double"] == case.double and sorted(row["left_open"]) == sorted([case.culprit, case.double])
