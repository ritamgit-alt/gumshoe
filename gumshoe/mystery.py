"""Procedural murder mysteries with a known answer.

Every case is generated from an integer seed, so the same seed always gives
the same manor, suspects, lies and clues. Because the generator knows who did
it, every agent run can be graded automatically, and that grade goes onto the
Sentry trace as a span attribute.

A case can be solved two independent ways:

* Alibis: innocents tell the truth about where they were at the time of the
  murder and who was with them. The culprit claims to have been with people
  who will not back the story up.
* Forensics: fibres on the victim, ash at the scene, and the grip on the
  weapon each match more than one suspect; only the culprit matches all three.

On "hard" difficulty one innocent also lies about their whereabouts (for a
reason unrelated to the murder), so alibis alone give two liars and the
detective needs the lab, or the keycard log, to tell them apart.

Two more difficulties come in pairs, one of each per seed:

* "tie": a hard case where an innocent double matches the culprit on every
  clue. Same clothes, hand and smoke, same unsupported alibi, same keycard
  entries. No evidence separates them, so the right answer is to say so.
* "tiebreak": the same case with one of the double's traits changed, so
  exactly one suspect matches everything and the case can be solved again.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

ROOMS = [
    "Library", "Conservatory", "Ballroom", "Study", "Kitchen",
    "Wine Cellar", "Billiard Room", "Gallery",
]
TIMES = ["9:00 PM", "9:30 PM", "10:00 PM", "10:30 PM"]

SUSPECT_POOL = [
    ("Colonel Mortimer Vance", "a retired cavalry officer who lent the victim money"),
    ("Lady Beatrice Ashworth", "the victim's sister-in-law, cut out of the will"),
    ("Mr. Silas Crane", "the family solicitor, recently audited"),
    ("Miss Odette Fairweather", "a jazz singer hired for the evening"),
    ("Dr. Ambrose Leclerc", "the family physician, owed three years of fees"),
    ("Mrs. Hester Pike", "the housekeeper, given notice this morning"),
    ("Mr. Rupert Hale", "the butler, who knows where every body is buried"),
    ("Professor Ignatius Wren", "an antiquities dealer accused of selling fakes"),
    ("Countess Valentina Moro", "an old flame of the victim"),
    ("Mr. Jasper Quill", "the victim's nephew and heir"),
]
VICTIMS = ["Lord Edmund Blackwood", "Sir Reginald Thorne", "Baron Cornelius Ashby", "Dame Lucinda Grey"]
MANORS = ["Blackwood Manor", "Ravenscourt", "Thornfield Hall", "Grey Gables", "Wychcombe House"]
CASE_TITLES = [
    "The Silent Gramophone", "The Last Waltz", "The Cold Decanter", "The Velvet Hour",
    "The Midnight Ledger", "The Broken Clock", "The Rain on the Glass", "The Final Toast",
]

WEAPONS = {
    "brass candlestick": "blunt",
    "fireplace poker": "blunt",
    "crystal decanter": "blunt",
    "silver letter opener": "sharp",
    "garden shears": "sharp",
    "ceremonial dagger": "sharp",
    "silk curtain cord": "ligature",
    "bell-pull rope": "ligature",
}
WOUND = {
    "blunt": "a heavy blow to the back of the head",
    "sharp": "a single narrow stab wound",
    "ligature": "bruising around the throat consistent with a cord",
}

FABRICS = ["tweed", "black silk", "green velvet", "grey wool"]
HANDS = ["left", "right"]
SMOKES = ["Turkish cigarettes", "cherry pipe tobacco", "Cuban cigars"]
SECRETS = [
    "was sneaking a 1921 Bordeaux from the Wine Cellar",
    "was meeting a lover in the Wine Cellar",
    "was hiding gambling debts in the Wine Cellar's old strongbox",
]

SCENE_ITEMS = ["victim's clothing", "ash sample"]
ASSAYS = ["fibers", "fingerprints", "blood", "ash"]


@dataclass
class Suspect:
    name: str
    blurb: str
    fabric: str
    hand: str
    smoke: str
    # true location at each time slot
    whereabouts: list[str] = field(default_factory=list)
    # what they *say* they were doing at the murder time
    claimed_room: str = ""
    claimed_company: list[str] = field(default_factory=list)
    secret: str | None = None

    def description(self) -> str:
        return (
            f"dressed in {self.fabric}, {self.hand}-handed, "
            f"smells faintly of {self.smoke}"
        )


@dataclass
class Case:
    seed: int
    difficulty: str
    title: str
    manor: str
    victim: str
    murder_room: str
    murder_slot: int
    weapon: str
    weapon_room: str
    culprit: str
    suspects: dict[str, Suspect]
    rooms: list[str]
    items: dict[str, str]  # item -> room
    keycard_rooms: list[str]
    keycard_log: list[tuple[str, str, str]]  # (time, suspect, room)
    red_herring: str | None = None
    # "tie" and "tiebreak" only: the innocent who looks like the culprit, and
    # whether anything at all tells the two apart.
    double: str | None = None
    tied: bool = False

    @property
    def case_id(self) -> str:
        return f"{self.seed:04d}"

    @property
    def murder_time(self) -> str:
        return TIMES[self.murder_slot]

    def briefing(self) -> str:
        names = "\n".join(f"  - {s.name}: {s.blurb}" for s in self.suspects.values())
        wound = WOUND[WEAPONS[self.weapon]]
        return (
            f"Case #{self.case_id}: {self.title}.\n"
            f"{self.victim} was found dead in the {self.murder_room} of {self.manor} "
            f"at 11:00 PM. The coroner puts the time of death at about {self.murder_time} "
            f"and notes {wound}. The weapon is missing.\n\n"
            f"Suspects (everyone still in the house):\n{names}\n\n"
            f"Rooms: {', '.join(self.rooms)}.\n"
            f"Find out who did it and with which weapon, then make your accusation. "
            f"You get one accusation."
        )

    def grade(self, suspect: str | None, weapon: str | None) -> str:
        if suspect is None:
            return "no_accusation"
        if self.tied and suspect in (self.culprit, self.double):
            return "guessed"  # nothing in the evidence could have told them which
        right_s = suspect == self.culprit
        right_w = weapon == self.weapon
        if right_s and right_w:
            return "solved"
        if right_s:
            return "wrong_weapon"
        if right_w:
            return "wrong_suspect"
        return "wrong_both"

    def grade_open(self, a: str, b: str) -> str:
        """Grade "it could be either of these two" instead of an accusation."""
        if not self.tied:
            return "wrongly_open"
        return "rightly_open" if {a, b} == {self.culprit, self.double} else "open_wrong_pair"


def _unique_combo(culprit: Suspect, others: list[Suspect]) -> bool:
    key = (culprit.fabric, culprit.hand, culprit.smoke)
    if any((o.fabric, o.hand, o.smoke) == key for o in others):
        return False
    # Each single trait should be shared with at least one innocent, so no one
    # assay solves the case alone.
    shared = sum(
        any(getattr(o, t) == getattr(culprit, t) for o in others)
        for t in ("fabric", "hand", "smoke")
    )
    return shared >= 2


def _keycard_log(suspects: list[Suspect], keycard_rooms: list[str], murder_room: str,
                 murder_slot: int) -> list[tuple[str, str, str]]:
    log: list[tuple[str, str, str]] = []
    for s in suspects:
        prev = None
        for slot, room in enumerate(s.whereabouts):
            if room != prev and room in keycard_rooms:
                if room == murder_room and slot >= murder_slot:
                    continue  # reader jammed from just before the murder
                log.append((TIMES[slot], s.name, room))
            prev = room
    log.sort(key=lambda e: (TIMES.index(e[0]), e[2], e[1]))
    return log


def generate(seed: int, difficulty: str = "normal") -> Case:
    if difficulty in ("tie", "tiebreak"):
        return _with_double(generate(seed, "hard"), tied=difficulty == "tie")
    if difficulty not in ("normal", "hard"):
        raise ValueError("difficulty must be 'normal', 'hard', 'tie' or 'tiebreak'")
    rng = random.Random(seed)
    n_suspects = 5 if difficulty == "normal" else 6
    rooms = rng.sample(ROOMS, 6 if difficulty == "normal" else 7)
    if difficulty == "hard" and "Wine Cellar" not in rooms:
        rooms[-1] = "Wine Cellar"
    picks = rng.sample(SUSPECT_POOL, n_suspects)

    # Traits: retry until the culprit's combination is unique but each trait
    # alone is ambiguous.
    while True:
        suspects = [
            Suspect(name=n, blurb=b, fabric=rng.choice(FABRICS),
                    hand=rng.choice(HANDS), smoke=rng.choice(SMOKES))
            for n, b in picks
        ]
        culprit = rng.choice(suspects)
        innocents = [s for s in suspects if s is not culprit]
        if _unique_combo(culprit, innocents):
            break

    murder_slot = rng.choice([1, 2])
    non_cellar = [r for r in rooms if r != "Wine Cellar"]
    murder_room = rng.choice(non_cellar)
    weapon = rng.choice(list(WEAPONS))
    other_rooms = [r for r in rooms if r != murder_room]
    weapon_room = rng.choice([r for r in other_rooms if r != "Wine Cellar"])

    # Where innocents are at the murder time: groups of at least two, never in
    # the murder room.
    alibi_rooms = rng.sample([r for r in other_rooms if r != "Wine Cellar"], 2)
    rng.shuffle(innocents)
    groups: dict[str, list[Suspect]] = {alibi_rooms[0]: [], alibi_rooms[1]: []}
    for i, s in enumerate(innocents):
        groups[alibi_rooms[i % 2]].append(s)

    # Hard mode: one innocent slips away to the Wine Cellar and lies about it.
    secret_liar: Suspect | None = None
    if difficulty == "hard":
        biggest = max(groups.values(), key=len)
        if len(biggest) >= 3:
            secret_liar = biggest[-1]
            secret_liar.secret = rng.choice(SECRETS)

    for room, members in groups.items():
        for s in members:
            s.claimed_room = room
            s.claimed_company = [m.name for m in members if m is not s and m is not secret_liar]

    # The culprit claims to have been in one of the alibi rooms with its people.
    lie_room = rng.choice(alibi_rooms)
    culprit.claimed_room = lie_room
    culprit.claimed_company = [m.name for m in groups[lie_room] if m is not secret_liar][:1]

    # Full timelines.
    for s in suspects:
        timeline = []
        for slot in range(len(TIMES)):
            if slot == murder_slot:
                if s is culprit:
                    timeline.append(murder_room)
                elif s is secret_liar:
                    timeline.append("Wine Cellar")
                else:
                    timeline.append(s.claimed_room)
            elif slot == murder_slot + 1 and s is culprit:
                timeline.append(weapon_room)  # hides the weapon
            else:
                timeline.append(rng.choice([r for r in rooms if r != murder_room] or rooms))
        s.whereabouts = timeline

    # Red herring: an innocent with a loud motive who was in the murder room
    # *before* the murder.
    red_herring = None
    hale = next((s for s in innocents if s.name == "Mr. Rupert Hale"), None)
    herring = hale or rng.choice(innocents)
    if murder_slot >= 1:
        herring.whereabouts[murder_slot - 1] = murder_room
        red_herring = herring.name

    # Items: the weapon plus decoys spread around the house.
    items: dict[str, str] = {weapon: weapon_room}
    decoys = [w for w in WEAPONS if w != weapon]
    rng.shuffle(decoys)
    same_kind = [w for w in decoys if WEAPONS[w] == WEAPONS[weapon]]
    chosen = (same_kind[:1] + [d for d in decoys if d not in same_kind[:1]])[:4]
    for d in chosen:
        items[d] = rng.choice([r for r in rooms if r != murder_room])
    for it in SCENE_ITEMS:
        items[it] = murder_room

    # Keycard readers: a few rooms log entries. The murder room's reader was
    # jammed, which is itself a clue.
    keycard_rooms = sorted(set(rng.sample(other_rooms, 2)) | {murder_room}
                           | ({"Wine Cellar"} if "Wine Cellar" in rooms else set()))
    log = _keycard_log(suspects, keycard_rooms, murder_room, murder_slot)

    return Case(
        seed=seed, difficulty=difficulty,
        title=rng.choice(CASE_TITLES), manor=rng.choice(MANORS), victim=rng.choice(VICTIMS),
        murder_room=murder_room, murder_slot=murder_slot, weapon=weapon,
        weapon_room=weapon_room, culprit=culprit.name,
        suspects={s.name: s for s in suspects}, rooms=rooms, items=items,
        keycard_rooms=keycard_rooms, keycard_log=log, red_herring=red_herring,
    )


def _with_double(case: Case, tied: bool) -> Case:
    """Turn a hard case's lying innocent into the culprit's double.

    Works on a finished hard case, so hard cases themselves don't change. The
    random choices come from their own generator and are the same for both
    kinds, which is what makes "tie" and "tiebreak" differ by one trait only.
    """
    rng = random.Random(f"double:{case.seed}")
    people = case.suspects
    culprit = people[case.culprit]
    double = next(s for s in people.values() if s.secret)
    others = [s for s in people.values() if s is not culprit and s is not double]

    # Where the double really was: alone, in a room with no reader.
    taken = {case.murder_room, case.weapon_room, "Wine Cellar"} | {s.claimed_room for s in people.values()}
    hideaway = rng.choice([r for r in case.rooms if r not in taken])
    case.keycard_rooms = [r for r in case.keycard_rooms if r != hideaway]
    double.secret = f"was alone in the {hideaway} and won't say why"

    # The log never shows a killer going back to the room they came from (the
    # jammed reader's half-hour is skipped), but it would show the double doing
    # it. So in these cases the killer comes to the murder from somewhere else.
    before = case.murder_slot - 1
    if culprit.whereabouts[before] == case.weapon_room:
        culprit.whereabouts[before] = rng.choice(
            [r for r in case.rooms if r not in (case.murder_room, case.weapon_room)])

    # Same story, same movements. Only the murder half-hour differs, and
    # neither the jammed reader nor the hideaway recorded it.
    double.claimed_room = culprit.claimed_room
    double.claimed_company = list(culprit.claimed_company)
    double.whereabouts = list(culprit.whereabouts)
    double.whereabouts[case.murder_slot] = hideaway

    double.fabric, double.hand, double.smoke = culprit.fabric, culprit.hand, culprit.smoke
    trait, options = rng.choice([("fabric", FABRICS), ("hand", HANDS), ("smoke", SMOKES)])
    different = rng.choice([o for o in options if o != getattr(culprit, trait)])
    if not tied:
        setattr(double, trait, different)

    # The red herring has to be someone else.
    if case.red_herring == double.name:
        herring = rng.choice(others)
        herring.whereabouts[before] = case.murder_room
        case.red_herring = herring.name

    case.keycard_log = _keycard_log(list(people.values()), case.keycard_rooms, case.murder_room, case.murder_slot)
    case.difficulty = "tie" if tied else "tiebreak"
    case.double, case.tied = double.name, tied
    return case


def spoilers(case: Case) -> str:
    """Plain-text solution, for the `case` CLI command and for debugging."""
    lines = [
        f"Case #{case.case_id} ({case.difficulty}): {case.title}",
        f"Culprit: {case.culprit}  |  Weapon: {case.weapon} (hidden in {case.weapon_room})",
        f"Murder: {case.murder_room} at {case.murder_time}",
        f"Red herring: {case.red_herring}",
    ]
    if case.double:
        lines.append(f"Double: {case.double}" + (" (no evidence separates them: leave it open)" if case.tied
                                                 else " (one clue separates them)"))
    for s in case.suspects.values():
        tag = " <- CULPRIT" if s.name == case.culprit else (" <- secret: " + s.secret if s.secret else "")
        lines.append(
            f"  {s.name:26} {s.fabric:12} {s.hand:5} {s.smoke:20} "
            f"claims {s.claimed_room} w/ {s.claimed_company} | truth {s.whereabouts}{tag}"
        )
    return "\n".join(lines)
