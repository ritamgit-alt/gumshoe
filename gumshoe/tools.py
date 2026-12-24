"""The detective's and the lab's tools.

Each tool has two behaviours, picked by the run's Fixes:

* `concise` off (the rookie default): tools return what a naive backend
  returns: a raw dump with the useful facts buried in it.
* `schemas` off: tool parameters are free-form strings, names must match
  exactly, and a miss comes back as a bare Python error.
* `memo` off: repeating a call runs it again; for `send_to_lab` that means
  a whole new Forensics Lab agent run.

None of this changes what the facts are, only how they are delivered, so a
rookie run and a veteran run of the same seed are solving the same case.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from typing import Any, Callable

from .mystery import ASSAYS, TIMES, WEAPONS, Case
from .profiles import Fixes


@dataclass
class ToolResult:
    content: str
    is_error: bool = False
    error_type: str | None = None
    terminal: bool = False
    duplicate: bool = False
    data: dict[str, Any] = field(default_factory=dict)


class ToolError(Exception):
    """A tool was called with arguments it can't use."""


@dataclass
class ToolSpec:
    name: str
    description: str
    params: dict[str, dict[str, Any]]  # name -> JSON schema
    fn: Callable[..., ToolResult]

    def json_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": self.params,
            "required": list(self.params),
            "additionalProperties": False,
        }


# --------------------------------------------------------------------------
# Name resolution
# --------------------------------------------------------------------------

def _resolve(value: Any, valid: list[str], kind: str, fixes: Fixes) -> str:
    if not isinstance(value, str):
        raise ToolError(f"{kind} must be a string")
    if not fixes.schemas:
        # Naive backend: dictionary lookup, exact match or bust.
        if value in valid:
            return value
        raise KeyError(value)
    v = value.strip().lower()
    for cand in valid:
        if cand.lower() == v:
            return cand
    hits = [c for c in valid if v and (v in c.lower() or c.lower().split()[-1] == v.split()[-1])]
    if len(hits) == 1:
        return hits[0]
    raise ToolError(f"Unknown {kind} {value!r}. Valid values: {', '.join(valid)}.")


# --------------------------------------------------------------------------
# Rookie-mode noise
# --------------------------------------------------------------------------

_FILLER_OBJECTS = [
    "a mahogany side table", "a stack of yellowed newspapers", "a porcelain shepherdess",
    "a tarnished silver tray", "a ticking carriage clock", "a pair of riding gloves",
    "a moth-eaten tapestry", "a bowl of wax fruit", "a brass umbrella stand",
    "a framed hunting print", "a dusty globe", "an empty birdcage", "a velvet footstool",
    "a cracked hand mirror", "a set of fire irons", "a sewing basket", "a chess set mid-game",
    "a decanter of sherry", "a roll-top desk", "a lamp with a fringed shade",
]
_FILLER_LINES = [
    "The witness pauses to adjust their cuffs and asks whether this will take long.",
    "There is a lengthy digression about the weather in Biarritz last spring.",
    "The witness describes the soup course in considerable detail.",
    "They complain at length about the draught in the east wing.",
    "A story follows about a cousin who once met a minor Hapsburg.",
    "The witness asks for a glass of water and then forgets about it.",
    "They recount, unprompted, the plot of a novel they have not finished.",
    "There is a long silence, broken only by the rain on the windows.",
]


def _noise(rng: random.Random, kind: str, n: int) -> str:
    if kind == "objects":
        out = []
        for i in range(n):
            obj = rng.choice(_FILLER_OBJECTS)
            out.append(
                f"  [{i + 1:03d}] {obj}; condition {rng.choice(['fair', 'good', 'poor', 'excellent'])}; "
                f"last catalogued {rng.randint(1890, 1931)}; insured value {rng.randint(2, 900)} guineas; "
                f"notes: {rng.choice(['none', 'slight chip', 'family heirloom', 'gift from abroad', 'needs polishing'])}."
            )
        return "\n".join(out)
    return " ".join(rng.choice(_FILLER_LINES) for _ in range(n))


# --------------------------------------------------------------------------
# The toolbox
# --------------------------------------------------------------------------

class Toolbox:
    """Tools bound to one case and one set of fixes.

    `lab_runner(item, request)` is supplied by the orchestrator: it runs the
    Forensics Lab sub-agent and returns its report.
    """

    def __init__(self, case: Case, fixes: Fixes,
                 lab_runner: Callable[[str, str], str] | None = None):
        self.case = case
        self.fixes = fixes
        self.lab_runner = lab_runner
        self._seen: dict[str, ToolResult] = {}
        self.stats = {"calls": 0, "errors": 0, "duplicates": 0, "lab_runs": 0, "pushbacks": 0,
                      "crosschecks": 0, "file_refusals": 0}
        self.case_file_opened = False
        self.interrogated: set[str] = set()
        # What the lab has actually established in this run, for `crosscheck`.
        # Only results of assays the lab really ran; nothing the agent hasn't seen.
        self.findings: dict[str, str] = {}
        self.clean_weapons: set[str] = set()
        self.rejected: set[tuple[str, str]] = set()
        # Every assay the lab bench ran, verbatim, for `raw_lab`.
        self.assay_log: list[str] = []
        self.seen_items: set[str] = set()
        self.accusation: dict[str, Any] | None = None
        self.left_open: dict[str, Any] | None = None

    # -- schemas ---------------------------------------------------------

    def _enum(self, values: list[str], desc: str) -> dict[str, Any]:
        schema: dict[str, Any] = {"type": "string", "description": desc}
        if self.fixes.schemas:
            schema["enum"] = values
        return schema

    def detective_tools(self) -> list[ToolSpec]:
        c = self.case
        suspects = list(c.suspects)
        rooms = list(c.rooms)
        items = list(c.items)
        weapons = [i for i in items if i in WEAPONS]
        return [
            ToolSpec(
                "interrogate",
                "Question one suspect about where they were at the time of death, who was with them, "
                "and their relationship with the victim.",
                {"suspect": self._enum(suspects, "The suspect's full name.")},
                self.interrogate,
            ),
            ToolSpec(
                "inspect_room",
                "Search a room of the manor and list what you find there.",
                {"room": self._enum(rooms, "Room name.")},
                self.inspect_room,
            ),
            ToolSpec(
                "check_keycard_log",
                "Read the keycard entry log for a room. Only some rooms have readers.",
                {"room": self._enum(rooms, "Room name.")},
                self.check_keycard_log,
            ),
            ToolSpec(
                "send_to_lab",
                "Send an item to the Forensics Lab with a request (for example, which tests to run). "
                "The lab runs assays and returns a written report.",
                {
                    "item": self._enum(items, "The item to analyse, exactly as listed when you inspected a room."),
                    "request": {"type": "string", "description": "What you want the lab to find out."},
                },
                self.send_to_lab,
            ),
        ] + ([
            ToolSpec(
                "open_case_file",
                "Collect all the evidence in one go: search every room, read every keycard log, take a "
                "statement from every suspect, and run every forensic test on the scene samples and on every "
                "weapon found. Returns the complete case file. Call it once, before you accuse.",
                {},
                self.open_case_file,
            ),
        ] if self.fixes.casefile else []) + [
            ToolSpec(
                "accuse",
                "Make your one and only accusation. This ends the case.",
                {
                    "suspect": self._enum(suspects, "Who did it."),
                    "weapon": self._enum(weapons if self.fixes.schemas else items, "The murder weapon."),
                    "reasoning": {"type": "string", "description": "A short summary of the evidence."},
                },
                self.accuse,
            ),
        ] + ([
            ToolSpec(
                "leave_open",
                "Close your part of the case without an accusation, because the evidence fits two suspects "
                "equally well and nothing tells them apart. This ends the case.",
                {
                    "suspect_1": self._enum(suspects, "One of the two."),
                    "suspect_2": self._enum(suspects, "The other one."),
                    "reasoning": {"type": "string", "description": "Why the evidence can't separate them."},
                },
                self.leave_open,
            ),
        ] if self.fixes.undecided else [])

    def lab_tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                "run_assay",
                "Run one forensic assay on one item. Assays: fibers, fingerprints, blood, ash.",
                {
                    "item": self._enum(list(self.case.items), "The item to test."),
                    "assay": self._enum(ASSAYS, "fibers, fingerprints, blood or ash."),
                },
                self.run_assay,
            ),
        ]

    # -- dispatch --------------------------------------------------------

    def execute(self, specs: list[ToolSpec], name: str, args: Any) -> ToolResult:
        self.stats["calls"] += 1
        spec = next((s for s in specs if s.name == name), None)
        if spec is None:
            self.stats["errors"] += 1
            return ToolResult(f"Error: no tool named {name!r}.", is_error=True, error_type="UnknownTool")
        if not isinstance(args, dict):
            self.stats["errors"] += 1
            return ToolResult("Error: arguments must be a JSON object.", is_error=True, error_type="InvalidArguments")

        key = name + json.dumps(args, sort_keys=True).lower()
        if key in self._seen and name not in ("accuse", "leave_open"):
            self.stats["duplicates"] += 1
            if self.fixes.memo:
                prev = self._seen[key]
                return ToolResult(
                    "(Already in your notebook; you asked this before.)\n" + prev.content,
                    is_error=prev.is_error, error_type=prev.error_type, duplicate=True,
                )
            duplicate = True
        else:
            duplicate = False

        missing = [p for p in spec.params if p not in args]
        if missing:
            self.stats["errors"] += 1
            return ToolResult(f"Error: missing argument(s): {', '.join(missing)}.",
                              is_error=True, error_type="MissingArgument", duplicate=duplicate)
        try:
            result = spec.fn(**{k: args[k] for k in spec.params})
        except ToolError as e:
            result = ToolResult(f"Error: {e}", is_error=True, error_type="InvalidArgument")
        except KeyError as e:  # the rookie backend's raw lookup failure
            result = ToolResult(f"Error: {e!r}", is_error=True, error_type="KeyError")
        if result.is_error:
            self.stats["errors"] += 1
        result.duplicate = duplicate
        self._seen[key] = result
        return result

    # -- detective tools -------------------------------------------------

    def interrogate(self, suspect: str) -> ToolResult:
        c, f = self.case, self.fixes
        name = _resolve(suspect, list(c.suspects), "suspect", f)
        s = c.suspects[name]
        self.interrogated.add(name)
        company = ", ".join(s.claimed_company) if s.claimed_company else "nobody"
        motive = s.blurb
        if f.concise:
            text = (
                f"{s.name} ({s.description()}).\n"
                f"Relationship: {motive}.\n"
                f"Says that at {c.murder_time} they were in the {s.claimed_room} with {company}."
            )
        else:
            rng = random.Random(f"{c.seed}:{name}")
            text = (
                f"TRANSCRIPT OF INTERVIEW: {s.name.upper()}\n"
                f"Interview conducted in the morning room. Present: the detective, a constable, the witness.\n\n"
                f"{_noise(rng, 'lines', 6)}\n\n"
                f"Q: Your relationship to the deceased?\nA: I am {motive}. {_noise(rng, 'lines', 3)}\n\n"
                f"Q: Where were you at {c.murder_time}?\n"
                f"A: {_noise(rng, 'lines', 2)} I was in the {s.claimed_room}, with {company}, if you must know. "
                f"{_noise(rng, 'lines', 3)}\n\n"
                f"CONSTABLE'S NOTE ON APPEARANCE: the witness is {s.description()}. "
                f"{_noise(rng, 'lines', 4)}\n\nEND OF TRANSCRIPT."
            )
        return ToolResult(text)

    def inspect_room(self, room: str) -> ToolResult:
        c, f = self.case, self.fixes
        r = _resolve(room, c.rooms, "room", f)
        found = [i for i, where in c.items.items() if where == r]
        self.seen_items.update(found)
        notes = []
        if r == c.murder_room:
            notes.append(f"The body of {c.victim} lies here. Fibres cling to the victim's clothing; "
                         f"there is a little fresh ash on the rug.")
            notes.append("The keycard reader by the door has been jammed with a hairpin.")
        if r == c.weapon_room:
            notes.append(f"The {c.weapon} looks as if it was wiped down recently.")
        if f.concise:
            listing = ", ".join(found) if found else "nothing of note"
            text = f"{r}: {listing}." + (" " + " ".join(notes) if notes else "")
        else:
            rng = random.Random(f"{c.seed}:{r}")
            catalogue = _noise(rng, "objects", 28)
            lines = [f"  [{100 + i}] {it}" for i, it in enumerate(found)]
            text = (
                f"ESTATE INVENTORY EXTRACT: {r.upper()}\n"
                f"Catalogue compiled by the estate office; reproduced in full.\n{catalogue}\n"
                + ("\n".join(lines) + "\n" if lines else "")
                + (("OFFICER'S REMARKS: " + " ".join(notes)) if notes else "")
            )
        return ToolResult(text)

    def check_keycard_log(self, room: str) -> ToolResult:
        c, f = self.case, self.fixes
        r = _resolve(room, c.rooms, "room", f)
        if f.concise:
            if r not in c.keycard_rooms:
                return ToolResult(f"The {r} has no keycard reader.")
            entries = [f"{t} {who}" for t, who, where in c.keycard_log if where == r]
            text = f"{r} entries: " + ("; ".join(entries) if entries else "none")
            if r == c.murder_room:
                text += f". (Reader stopped logging just before {c.murder_time}.)"
            return ToolResult(text)
        # Rookie: the endpoint ignores the room filter and returns everything,
        # with maintenance records mixed in.
        rng = random.Random(c.seed * 7)
        rows = [f"{t},{who},{where},ENTRY,OK" for t, who, where in c.keycard_log]
        for _ in range(40):
            rows.append(
                f"{rng.choice(TIMES)},MAINTENANCE-{rng.randint(100, 999)},{rng.choice(c.keycard_rooms)},"
                f"{rng.choice(['HEARTBEAT', 'BATTERY_OK', 'SELF_TEST', 'CLOCK_SYNC'])},OK"
            )
        rng.shuffle(rows)
        return ToolResult(
            "time,badge,room,event,status\n" + "\n".join(rows)
            + f"\n# readers installed: {', '.join(c.keycard_rooms)}"
            + f"\n# {c.murder_room} reader: FAULT from {c.murder_time}"
        )

    def send_to_lab(self, item: str, request: str) -> ToolResult:
        it = _resolve(item, list(self.case.items), "item", self.fixes)
        if self.lab_runner is None:
            raise ToolError("The lab is closed.")
        self.stats["lab_runs"] += 1
        before = len(self.assay_log)
        report = self.lab_runner(it, str(request))
        text = f"LAB REPORT on the {it}:\n{report}"
        if self.fixes.raw_lab:
            # A traced run showed the lab agent echoing the detective's leading
            # question ("consistent with the silk curtain cord") over the bench
            # result ("Foreign fibres: black silk"). Pass the facts through.
            bench = self.assay_log[before:]
            text += ("\n\nAssay results, verbatim from the lab bench:\n- " + "\n- ".join(bench)) if bench \
                else "\n\n(The lab bench ran no assays for this request.)"
        return ToolResult(text)

    def accuse(self, suspect: str, weapon: str, reasoning: str) -> ToolResult:
        c = self.case
        s = _resolve(suspect, list(c.suspects), "suspect", self.fixes)
        # Only real weapons. Before this check the lab samples counted too, and
        # a traced run accused someone "with the ash sample" (FINDINGS.md, run 6).
        w = _resolve(weapon, [i for i in c.items if i in WEAPONS], "weapon", self.fixes)
        # Traces showed every run that opened the case file solved its case, and
        # every miss skipped it (FINDINGS.md, matchtable batch). So: open it first.
        if self._file_unread():
            return ToolResult(
                "The Chief Inspector won't take an accusation until you've read the case file. "
                "Call open_case_file, then accuse again.",
                data={"file_refusal": True},
            )
        if self.fixes.diligence and not self.stats["pushbacks"]:
            gaps = []
            if w not in self.seen_items:
                gaps.append(f"nobody has seen the {w} tonight; you never found it in any room")
            unheard = [n for n in c.suspects if n not in self.interrogated]
            if unheard:
                gaps.append("you haven't heard the alibis of " + ", ".join(unheard))
            if gaps:
                self.stats["pushbacks"] += 1
                return ToolResult(
                    "The Chief Inspector won't sign the warrant yet: " + "; ".join(gaps) + ". "
                    "Investigate further, or call accuse again to insist.",
                    data={"pushback": True},
                )
        if self.fixes.crosscheck and self.stats["crosschecks"] < 3:
            problems = self._crosscheck(s, w)
            if problems:
                if (s, w) in self.rejected:
                    problems.insert(0, "this is the same accusation that was already sent back, and the "
                                       "evidence against it hasn't changed")
                self.rejected.add((s, w))
                self.stats["crosschecks"] += 1
                return ToolResult(
                    "The Chief Inspector checks your accusation against your own notes and won't sign it:\n- "
                    + "\n- ".join(problems)
                    + "\nInvestigate further, then accuse again.",
                    data={"crosscheck": problems},
                )
        outcome = c.grade(s, w)
        self.accusation = {"suspect": s, "weapon": w, "reasoning": str(reasoning), "outcome": outcome}
        return ToolResult(
            f"You accuse {s} with the {w}. The case is closed.",
            terminal=True, data=self.accusation,
        )

    def _file_unread(self) -> bool:
        """mustfile: should this answer be refused? Counts the refusal if so."""
        if (self.fixes.casefile and self.fixes.mustfile and not self.case_file_opened
                and self.stats["file_refusals"] < 2):
            self.stats["file_refusals"] += 1
            return True
        return False

    def leave_open(self, suspect_1: str, suspect_2: str, reasoning: str) -> ToolResult:
        a = _resolve(suspect_1, list(self.case.suspects), "suspect", self.fixes)
        b = _resolve(suspect_2, list(self.case.suspects), "suspect", self.fixes)
        if a == b:
            raise ToolError("suspect_1 and suspect_2 must be two different people.")
        # Same rule as accuse, or "undecided" would be a way to skip the evidence.
        if self._file_unread():
            return ToolResult(
                "The Chief Inspector won't leave a case open until you've read the case file. "
                "Call open_case_file, then decide.",
                data={"file_refusal": True},
            )
        self.left_open = {"suspects": [a, b], "reasoning": str(reasoning), "outcome": self.case.grade_open(a, b)}
        return ToolResult(f"The case stays open: {a} or {b}.", terminal=True, data=self.left_open)

    def open_case_file(self) -> ToolResult:
        """Gather every piece of evidence in code, the way a desk sergeant would.

        Traces showed the detective failing at *collecting* evidence (it tested
        one sample, skipped a suspect, trusted the first keycard entry), not
        only at reasoning. This does the collecting deterministically: the same
        tools the detective has, called on everything, with no lab agent in
        between. It reports facts only; matching them up is left to the model.
        """
        c, f = self.case, self.fixes
        self.case_file_opened = True
        out = ["CASE FILE", "", "Rooms searched:"]
        for r in c.rooms:
            out.append("- " + self.inspect_room(r).content.replace("\n", " "))
        out += ["", "Keycard logs:"]
        for r in c.keycard_rooms:
            out.append("- " + self.check_keycard_log(r).content.replace("\n", " "))
        out += ["", "Statements and appearance (from interviews):"]
        for n, s in c.suspects.items():
            self.interrogated.add(n)
            company = ", ".join(s.claimed_company) if s.claimed_company else "nobody"
            out.append(f"- {s.name}: {s.description()}. Says that at {c.murder_time} they were in the "
                       f"{s.claimed_room} with {company}.")
        out += ["", "Forensic results (lab bench, verbatim):"]
        tests = [("victim's clothing", "fibers"), ("ash sample", "ash")]
        tests += [(w, a) for w in sorted(self.seen_items) if w in WEAPONS for a in ("blood", "fingerprints")]
        for it, a in tests:
            res = self._assay(it, a).content
            self.assay_log.append(f"{a} on the {it}: {res}")
            out.append(f"- {a} on the {it}: {res}")
        if f.matchtable:
            # A traced run had all of this and still didn't intersect the three
            # clues. Do the comparison in code; leave the conclusion to the model.
            fnd = self.findings
            keys = [k for k in ("fabric", "smoke", "hand") if k in fnd]
            label = {"fabric": "fibres", "smoke": "ash", "hand": "grip"}
            out += ["", "How each suspect compares with the forensic findings ("
                    + ", ".join(f"{label[k]}: {fnd[k]}" for k in keys) + "):"]
            for n, s in c.suspects.items():
                marks = [f"{label[k]} {'yes' if getattr(s, k) == fnd[k] else 'no'}" for k in keys]
                hits = sum(getattr(s, k) == fnd[k] for k in keys)
                out.append(f"- {n}: " + ", ".join(marks) + f"  ({hits} of {len(keys)})")
        return ToolResult("\n".join(out))

    # -- lab tools ---------------------------------------------------------

    def _crosscheck(self, suspect: str, weapon: str) -> list[str]:
        """Contradictions between an accusation and what this run has established."""
        s = self.case.suspects[suspect]
        problems = []
        if not self.findings:
            problems.append("no scene evidence has been analysed yet: the lab can test the victim's clothing "
                            "for fibres and the ash sample for ash")
        if suspect not in self.interrogated:
            problems.append(f"you never questioned {suspect}, so nothing in your notes says how they dress, "
                            "which hand they use or what they smoke")
        else:
            # Spell out what each finding says about the *killer*: a traced run
            # read "points to black silk" as the silk curtain cord.
            f = self.findings
            checks = {
                "fabric": lambda: (f"the foreign fibres on the victim's clothing came from the killer's clothes, "
                                   f"which were {f['fabric']}; {suspect} is dressed in {s.fabric}"),
                "smoke": lambda: (f"the ash at the scene came from the killer's {f['smoke']}; "
                                  f"{suspect} smokes {s.smoke}"),
                "hand": lambda: (f"the grip on the weapon shows the killer is {f['hand']}-handed; "
                                 f"{suspect} is {s.hand}-handed"),
            }
            for key, say in checks.items():
                if key in f and f[key] != getattr(s, key):
                    problems.append(say())
        if "weapon" in self.findings and self.findings["weapon"] != weapon:
            problems.append(f"the lab found the victim's blood on the {self.findings['weapon']}, not the {weapon}")
        elif weapon in self.clean_weapons:
            problems.append(f"the lab found no blood on the {weapon}")
        return problems

    def run_assay(self, item: str, assay: str) -> ToolResult:
        it = _resolve(item, list(self.case.items), "item", self.fixes)
        a = _resolve(assay, ASSAYS, "assay", self.fixes)
        result = self._assay(it, a)
        self.assay_log.append(f"{a} on the {it}: {result.content}")
        return result

    def _assay(self, it: str, a: str) -> ToolResult:
        c = self.case
        culprit = c.suspects[c.culprit]
        if it == "victim's clothing" and a == "fibers":
            self.findings["fabric"] = culprit.fabric
            return ToolResult(f"Foreign fibres: {culprit.fabric}.")
        if it == "ash sample" and a == "ash":
            self.findings["smoke"] = culprit.smoke
            return ToolResult(f"Ash is consistent with {culprit.smoke}.")
        if it == c.weapon and a == "blood":
            self.findings["weapon"] = it
            return ToolResult("Positive for human blood, matching the victim's type.")
        if it == c.weapon and a == "fingerprints":
            self.findings["hand"] = culprit.hand
            return ToolResult(f"Wiped, but a partial grip survives: consistent with a {culprit.hand}-handed person.")
        if it in WEAPONS and a == "blood":
            self.clean_weapons.add(it)
            return ToolResult("Negative for blood.")
        if it in WEAPONS and a == "fingerprints":
            return ToolResult("Only the housekeeper's prints, consistent with routine dusting.")
        return ToolResult(f"The {a} assay is not informative on the {it}.")
