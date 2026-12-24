"""Run profiles: which harness fixes are switched on.

`rookie` is the agent built the way most first drafts are: raw tool output,
loose schemas, no memo, no prompt caching, the lab on the same big model, and
nothing to stop the detective wandering off without an accusation.

`veteran` turns every fix on. Any single fix can be toggled with
`--fix name` / `--no-fix name`, which is how you attribute a change in the
Sentry numbers to one cause.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields

FIX_HELP = {
    "concise": "tools return only the facts, not raw dumps",
    "schemas": "enum + strict tool schemas, forgiving name matching, helpful errors",
    "memo": "repeated tool calls are answered from a notebook (no second lab run)",
    "cache": "prompt caching on the system prompt, tools and history (Anthropic)",
    "cheap_lab": "the Forensics Lab runs on a smaller model at low effort",
    "nudge": "if the detective stops without accusing, remind it (up to twice)",
    "diligence": "the first accusation is pushed back if no weapon was found or alibis are unheard",
    "crosscheck": "an accusation is checked against the evidence the detective collected; contradictions are sent back (up to 3 times)",
    "raw_lab": "send_to_lab also returns the lab's assay results verbatim, not only the lab agent's write-up",
    "casefile": "an open_case_file tool gathers every room, keycard log, statement and forensic test in code, "
                "so the model only has to reason over complete evidence",
    "matchtable": "the case file also lists, for each suspect, which forensic findings they match (needs casefile)",
    "mustfile": "accuse is refused until the case file has been opened (up to twice; needs casefile)",
    "undecided": "a leave_open tool lets the detective say the evidence fits two suspects equally, instead of accusing",
}

# The seven fixes the first experiments used. `crosscheck` came later, from
# reading the veteran's traces, so it isn't part of the "veteran" profile:
# that keeps earlier veteran runs comparable. Use --fix crosscheck.
VETERAN_FIXES = ("concise", "schemas", "memo", "cache", "cheap_lab", "nudge", "diligence")


@dataclass
class Fixes:
    concise: bool = False
    schemas: bool = False
    memo: bool = False
    cache: bool = False
    cheap_lab: bool = False
    nudge: bool = False
    diligence: bool = False
    crosscheck: bool = False
    raw_lab: bool = False
    casefile: bool = False
    matchtable: bool = False
    mustfile: bool = False
    undecided: bool = False

    def enabled(self) -> list[str]:
        return [k for k, v in asdict(self).items() if v]

    def label(self) -> str:
        on = self.enabled()
        if not on:
            return "rookie"
        extra = [n for n in on if n not in VETERAN_FIXES]
        if all(n in on for n in VETERAN_FIXES):
            return "veteran" + "".join("+" + n for n in extra)
        off = [n for n in VETERAN_FIXES if n not in on]
        if len(on) - len(extra) > len(off):
            return "veteran-no-" + "-no-".join(off) + "".join("+" + n for n in extra)
        return "rookie+" + "+".join(on)


PROFILES = {
    "rookie": Fixes(),
    "veteran": Fixes(**{n: True for n in VETERAN_FIXES}),
}


def build_fixes(profile: str, enable: list[str] | None = None, disable: list[str] | None = None) -> Fixes:
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; choose from {', '.join(PROFILES)}")
    fx = Fixes(**asdict(PROFILES[profile]))
    for name in enable or []:
        if name not in FIX_HELP:
            raise ValueError(f"unknown fix {name!r}; choose from {', '.join(FIX_HELP)}")
        setattr(fx, name, True)
    for name in disable or []:
        if name not in FIX_HELP:
            raise ValueError(f"unknown fix {name!r}; choose from {', '.join(FIX_HELP)}")
        setattr(fx, name, False)
    return fx
