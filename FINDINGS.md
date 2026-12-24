# Findings log

Real observations from real runs, in the order they happened. Raw terminal
output is in `runs/`. These runs were made **before** Sentry was connected
(no DSN), so they are not in Sentry yet. Re-run the same seeds with
`SENTRY_DSN` set to get the traces and screenshots. The model is sampled, so
a re-run may not fail the same way; describe what *your* Sentry traces show.

## 2026-12-17 · qwen3:8b (Ollama, local) · case 7 "The Final Toast"

Truth: Mrs. Hester Pike with the crystal decanter (hidden in the Library).
Red herring: Lady Beatrice Ashworth, logged entering the Ballroom (the murder
room) at 9:00 PM, half an hour before the murder.

### Run 1: veteran v1 (all fixes then existing; no `diligence`)

- **Outcome: wrong on both counts.** Accused Ashworth with the ceremonial dagger.
- 7 detective turns, 8 tool calls, 0 errors, 0 repeats, 1 lab run, 200 s.
- Interrogated **1 of 5** suspects (Ashworth only) before accusing.
- **Never found the weapon it named.** The dagger was in the Wine Cellar,
  which it never inspected. It also doesn't fit the wound (a stab weapon for
  a blunt blow). It picked the dagger from the `enum` that the `schemas` fix
  puts in the `accuse` tool definition. **The fix that removes broken tool
  calls also hands the model a menu of every weapon in the house.**
- Tokens: in 8,708 (Ollama prefix cache reused 7,013), out 5,803. Output was
  almost all thinking; the final turn alone took 62.7 s and 1,885 tokens.

Fix added from this trace: **`diligence`**. The first `accuse` is pushed back
("The Chief Inspector won't sign the warrant yet…") if the weapon was never
found in a room or some suspects were never heard. A second `accuse`
goes through. Reasoning capture was also added to the chat spans
(`reasoning` parts in `gen_ai.output.messages`) so Sentry shows the thinking.

### Run 2: veteran v2 (with `diligence`)

- **Outcome: wrong man.** Accused Ashworth with the **crystal decanter**: the
  weapon is now right.
- 11 detective turns, 12 tool calls, 1 lab run, 462 s.
- The pushback fired once ("nobody has seen the crystal decanter tonight…;
  you haven't heard the alibis of …"). The detective then interrogated Mrs.
  Pike (the real killer), read two more keycard logs, searched the Wine
  Cellar and sent the ash to the lab. It still never questioned the other
  three suspects, and it insisted on Ashworth.
- **Anchoring, visible in the reasoning:** every one of the 11 thinking blocks
  restates "the keycard log shows Lady Beatrice was there at 9 PM" near the
  top. Pike's interview said Turkish cigarettes; the lab then said the ash is
  Turkish cigarettes. The detective had both facts in context and didn't
  connect them.
- Tokens: in 15,942 (cached 14,915), **out 13,567**. Thinking-heavy turns
  ran 50–71 s each. Latency is dominated by output (thinking) tokens, not
  by tools.

### Run 3: rookie

- **Outcome: no accusation. The killer walks, even though the detective named her.**
- Only 3 detective turns and 2 tool calls (`inspect_room` Ballroom, then
  `check_keycard_log` Ballroom), 148 s. On the third turn, after 3,006 output
  tokens of thinking, it answered in plain text: "**Answer:** The killer is
  **Mrs. Hester Pike**, the housekeeper…" and stopped without calling
  `accuse`. Finish reason `stop`, no tool call, so the case was graded
  `no_accusation`.
- The rookie's `check_keycard_log` ignored the room filter and returned the
  whole house's log plus 40 maintenance rows (2,511 chars). That raw dump
  contained more of the evening than the veteran's one-room view. Whether it
  *helped* the right guess (or the guess came from "jammed with a hairpin" →
  a woman → the housekeeper) is visible only in the full reasoning, which the
  terminal truncated. With Sentry connected, it's in the chat span's
  `gen_ai.output.messages`.
- Input tokens: 765 → 1,974 → 3,230 over three calls. One raw dump nearly
  doubled the context. (Correction, see the Sentry runs below: counting the
  output too, the last turn did go past the 4,096 window.)
- This is the failure the `nudge` fix targets (rookie has it off).

### So far, in one sentence

The rookie had the right answer and never said it through the tool; the
veteran said it through the tool and had the wrong answer. Same case, same
model.

## 2026-12-17 · same model and case, now traced in Sentry

Environment `development`, release `gumshoe@0.1.0`. Transcripts in
`runs/sentry_seed7_*_qwen3.txt`.

### Run 4: rookie · trace `97048c2cd043420891ceb5b190cded51`

Same result as run 3: inspect_room(Ballroom) → 3,622-char inventory,
check_keycard_log(Ballroom) → 2,511-char unfiltered CSV, then a 96 s turn
that ended in prose with no `accuse`. Graded `no_accusation`, 144 s.
Turns (input / output tokens): 765/373, 1,974/785, **3,230/2,644**.
Sentry issue **PYTHON-2, "Detective named the culprit but never called
accuse"**. ~~The final text named Mrs. Hester Pike. Reproduces run 3.~~

**Correction (2026-12-19):** wrong, and the issue title is wrong too. Read
from the span while taking screenshots: the final text ends "**Answer:**
Lady Beatrice Ashworth", the red herring. Mrs. Pike appears only in "Other
suspects (Dr. Leclerc, Colonel Vance, Mr. Quill, and Mrs. Pike) were not in
the Ballroom". `classify_failure` matched the culprit's surname anywhere in
the text, so it filed a wrong answer as "named the culprit". Same harness and
model as run 3, a different answer: run 3 (untraced) named Pike, run 4
(traced) named Ashworth. Both stopped without `accuse`. The classifier now
reads only the conclusion (`named_in_conclusion`, with a regression test) and
has a separate mode, "named the wrong suspect and never called accuse".
PYTHON-2 keeps its old, wrong title, because past events aren't re-grouped.

### Run 5: veteran · trace `d1d6deb1e4e347db84fac659a23cac16`

Wrong on both counts: **Dr. Ambrose Leclerc with the ceremonial dagger**
(truth: Mrs. Hester Pike, crystal decanter). 408 s, 10 turns, 9 tool calls,
0 errors, **0 lab runs**.

- Path: keycard(Ballroom) → interrogate(Ashworth) → keycard(Conservatory,
  no reader) → keycard(Wine Cellar: Leclerc at 10:00) → inspect(Wine Cellar:
  dagger) → a 119 s turn ending in prose → nudge → accuse(Leclerc, dagger) →
  diligence pushback → interrogate(Pike) → keycard(Kitchen) →
  accuse(Leclerc, dagger) again, which the pushback rules accept.
- It questioned Pike *after* the pushback and was told "grey wool,
  left-handed, Turkish cigarettes", but it never sent anything to the lab,
  so it never learned that the fibres and ash at the scene match exactly
  that. The deciding evidence was one tool call away.
- It never questioned Leclerc. Sentry issue **PYTHON-3, "Detective accused
  a suspect it never questioned"**.
- The diligence fix worked as designed (it made the agent question Pike)
  and still didn't change the verdict, because the agent can insist.

### The context window shows up in the token counts

Ollama loaded qwen3:8b with a 4,096-token window (`ollama ps`). The window
holds the prompt **and** the generated tokens, thinking included. In run 5:

| turn | input | cached | output | input + output |
|---|---|---|---|---|
| 5 | 1,215 | 1,135 | 709 | 1,924 |
| 6 | 1,257 | 1,215 | **3,539** | **4,796** |
| 7 | 1,830 | **4** | 740 | 2,570 |
| 7→8 | 1,982 | 1,830 | **2,559** | **4,541** |
| 9 | 2,073 | **4** | 686 | 2,759 |

Each time a turn's input + output went past 4,096, the next turn's prompt
cache dropped to 4 tokens. Every other turn reused the previous prompt.
That's consistent with Ollama shifting the context mid-generation.

Of the three turns that overflowed (rookie turn 3, veteran turns 6 and 8),
two ended in prose instead of a tool call. **Hypothesis, not yet shown:**
the overflow, not the harness, is why qwen3 stops calling tools.
Test: rerun both profiles with a larger window and compare.

## Same case, 16k window (`qwen3-8b-16k`: qwen3:8b with `num_ctx 16384`)

### Run 6: rookie · trace `570de96a6b8c43f89fc078d84a2578cf`

Wrong on both counts: **Lady Beatrice Ashworth (the red herring) with the
"ash sample"**. 236 s, 6 turns, 6 tool calls, 2 errors, 0 lab runs.

| turn | input | output | what it did |
|---|---|---|---|
| 1 | 765 | 435 | inspect_room(Ballroom) |
| 2 | 1,974 | 748 | check_keycard_log(Ballroom) |
| 3 | 3,230 | 1,156 | interrogate(Ashworth) |
| 4 | 3,648 | 1,699 | accuse(Ashworth, "hairpin") → KeyError |
| 5 | 3,754 | 1,092 | the same call again → KeyError |
| 6 | 3,865 | 1,096 | accuse(Ashworth, "ash sample") → accepted |

- **Turn 3 is the comparison.** Same 3,230-token input as runs 3 and 4. With
  a 4k window it thought for 96 s, wrote 2,644 tokens and stopped in prose.
  With 16k it thought for 45 s, wrote 1,156 and kept calling tools. The
  prompt cache never reset (every turn reused the previous prompt). One run,
  so this supports the overflow hypothesis without proving it.
- A bigger window didn't make it a better detective. It stopped answering in
  prose and started *acting* on a wrong one. (This used to say "the right
  answer in prose"; only untraced run 3 had that. See the run 4 correction.)
- **Harness bug found in this trace:** `accuse` checked the weapon against
  every item in the case, including the two scene samples, so "ash sample"
  was accepted as a murder weapon. Fixed: `accuse` now accepts only weapons
  (`tests/test_gumshoe.py::test_evidence_is_not_a_weapon`). Runs before the
  fix can show this; runs after it can't.
- The rookie's bare `KeyError('hairpin')`, twice, is the failure the
  `schemas` fix targets: the error doesn't say what's valid, so it retried
  the same call.

### Run 7: veteran · trace `97a41aeb8bc0482f8af7809cbbb38aa2`

Wrong man: **Lady Beatrice Ashworth with the crystal decanter** (right
weapon, red-herring suspect). 361 s, 9 turns, 10 tool calls, 0 errors,
1 lab run. Sentry should file it as "Detective accused the red herring".

- First run that used the lab: send_to_lab(ash sample) → "consistent with
  Turkish cigarettes". Then interrogate(Ashworth) → "cherry pipe tobacco".
- accuse(Ashworth, decanter) → pushback: nobody has found the decanter, and
  three suspects unheard. It questioned Pike ("Turkish cigarettes") and
  checked the Kitchen log, then accused Ashworth again.
- **Anchoring, now with the contradiction in hand.** It held the lab result
  saying Turkish cigarettes and both suspects' habits, and accused the one
  who smokes a pipe. Ashworth's 9:00 PM Ballroom keycard entry, its first
  tool result, decided the case. Why it set the ash aside is in the
  reasoning on the last chat spans in Sentry.
- The weapon was right without being found: it inferred "heavy blow" →
  decanter from the list in the schema.
- No overflow this run: the largest turn was 1,288 + 2,007 = 3,295 tokens,
  under even the 4k window, and the cache never reset.

### After runs 4–7

| run | window | profile | outcome | failure mode |
|---|---|---|---|---|
| 4 | 4k | rookie | no accusation | filed as "named the culprit"; actually named the red herring (see correction) |
| 5 | 4k | veteran | wrong both | accused a suspect it never questioned |
| 6 | 16k | rookie | wrong both | red herring + "ash sample" (bug, fixed) |
| 7 | 16k | veteran | wrong man | red herring, against the lab evidence |

qwen3:8b hasn't solved case 7 in seven tries. The harness fixes changed
*how* it fails; they didn't make it solve the case. Next: batches over
many seeds, and a stronger model, to separate the harness from the model.

## 2026-12-17 · batch: qwen3-8b-16k, seeds 100–104, both profiles

Environment `bench` in Sentry, results in `results/qwen3-16k.jsonl`,
chart in `assets/comparison-qwen3-8b.png`. Runs alternate rookie/veteran per
seed. All runs after the `accuse` weapon fix.

| seed | profile | outcome | failure mode | turns | tool errors | lab | input tokens | secs | trace |
|---|---|---|---|---|---|---|---|---|---|
| 100 | rookie | no_accusation | gave_up | 30 | 25 | 1 | 160,169 | 1070 | `f9cb9b57` |
| 100 | veteran | wrong_both | wrong_suspect | 10 | 0 | 1 | 14,071 | 334 | `8ab7fcad` |
| 101 | rookie | no_accusation | gave_up | 30 | 26 | 0 | 157,508 | 1120 | `e63c2cbb` |
| 101 | veteran | wrong_both | fooled_by_red_herring | 12 | 0 | 1 | 17,173 | 449 | `12945572` |
| 102 | rookie | no_accusation | gave_up | 30 | 26 | 1 | 150,829 | 905 | `d1c71948` |
| 102 | veteran | wrong_both | fooled_by_red_herring | 8 | 0 | 1 | 10,586 | 340 | `9314eb2e` |
| 103 | rookie | no_accusation | gave_up | 30 | 26 | 1 | 148,416 | 1172 | `b0fec0b4` |
| 103 | veteran | wrong_both | fooled_by_red_herring | 7 | 0 | 0 | 8,643 | 270 | `8799c6d1` |
| 104 | rookie | no_accusation | gave_up | 30 | 26 | 0 | 158,669 | 1184 | `3f2f4df0` |
| 104 | veteran | wrong_both | fooled_by_red_herring | 7 | 0 | 1 | 9,125 | 294 | `4e75d251` |

- **Neither profile solved a case (0/5 each).**
- **Rookie:** every case hit the 30-turn cap with no accusation. Mean 25.8 tool errors out of 30 calls. Median 157,508 input tokens and 1120 s per case.
- **Veteran:** always reached an accusation, with 0 tool errors, in a median 8 turns, 10,586 input tokens and 334 s. Wrong on both counts every time; **4 of 5 accused the red herring**. The diligence pushback fired once per case and didn't change the verdict.
- The harness fixes cut input tokens by 15× and time by 3.4× and removed every tool error, but didn't make an 8B model solve cases. Next: qwen3:14b on the same seeds.
- **What the rookie's errors were.** A 5-minute local replay of seed 104
  (no Sentry; `runs/replay_seed104_rookie_first5min.txt`): after four noisy
  tool results it decided on an accusation and called
  `accuse(Lady Beatrice Ashworth, "cold decanter")`. That isn't a weapon in
  the case, so it got a bare `KeyError('cold decanter')`, then sent the
  identical call again. The rookie's error names the bad value but never
  lists the valid ones, so it has nothing to correct with, and it spends
  the rest of its 30 turns there. That's where the ~26 errors per case come
  from, and it's the failure the `schemas` fix exists for (the veteran gets
  a weapon list in the schema and had 0 errors). Confirm per case in Sentry:
  the rookie traces' red spans should be mostly `execute_tool accuse`.
  **Checked in Sentry (2026-12-19), trace `3f2f4df0…`:** the traced seed 104
  run differs from the replay. 30 tool calls: 4 ok, then 26 `accuse` errors,
  all `accuse(Mr. Silas Crane, …)` (the red herring) with "fire irons" ×7,
  "set of fire irons" ×10, "a set of fire irons" ×9, each a bare KeyError.
  The post uses the traced run.
- Caveat on these runs: since the `accuse` fix, a rookie can no longer
  "solve" its way out by naming a lab sample as the weapon, so its failure
  is now always running out of turns.
- Note on the counters: "repeats" stayed at 0 even though the replay shows
  identical calls. That's by design: `Toolbox.execute` doesn't count repeated
  `accuse` calls, because the diligence rule lets the agent repeat an
  accusation to insist. So the rookie's repeated accusations show up as
  errors, not repeats.

### Batch extended to seeds 105–109 (same setup)

| seed | profile | outcome | failure mode | turns | tool errors | lab | input tokens | secs | trace |
|---|---|---|---|---|---|---|---|---|---|
| 105 | rookie | no_accusation | gave_up | 30 | 27 | 1 | 131,508 | 843 | `e41e2532` |
| 105 | veteran | wrong_suspect | fooled_by_red_herring | 13 | 0 | 1 | 19,496 | 588 | `f962a7f5` |
| 106 | rookie | no_accusation | gave_up | 30 | 26 | 0 | 165,238 | 1090 | `cedf4915` |
| 106 | veteran | wrong_suspect | fooled_by_red_herring | 9 | 0 | 1 | 12,048 | 300 | `6ba68015` |
| 107 | rookie | no_accusation | gave_up | 30 | 27 | 0 | 143,446 | 1024 | `60ce4844` |
| 107 | veteran | wrong_both | fooled_by_red_herring | 10 | 0 | 0 | 12,381 | 401 | `76a6f4dd` |
| 108 | rookie | no_accusation | gave_up | 30 | 27 | 0 | 158,010 | 834 | `0a0f7f86` |
| 108 | veteran | wrong_suspect | fooled_by_red_herring | 8 | 0 | 1 | 10,424 | 366 | `c2fc57a7` |
| 109 | rookie | no_accusation | gave_up | 30 | 26 | 0 | 162,168 | 1166 | `5f2b8bab` |
| 109 | veteran | wrong_both | fooled_by_red_herring | 11 | 0 | 1 | 15,483 | 280 | `d89837c6` |

**All 10 seeds (100–109), qwen3-8b-16k:**

| | rookie | veteran |
|---|---|---|
| solved | 0 / 10 | 0 / 10 |
| ended by | 30-turn cap, every case | an accusation, every case |
| tool errors per case (mean) | 26.2 | 0 |
| input tokens per case (median) | 157,759 | 12,214 (13× fewer) |
| seconds per case (median) | 1,080 | 337 (3.2× faster) |
| accused the red herring | n/a | **9 / 10** |
| named the right weapon | n/a | 3 / 10 (seeds 105, 106, 108) |

The red-herring rate went from 4/5 to 9/10 with more seeds, so it's the
veteran's dominant failure, not noise. The red herring is always the person
placed in the murder room one time slot before the murder, usually by the
first keycard log the agent reads. Chart: `assets/comparison-qwen3-8b.png`.

## 2026-12-17 · `crosscheck` fix, first case (rest of seeds 101–109 tomorrow)

`veteran+crosscheck` on qwen3-8b-16k, seed 100 · trace `e3b18f3283bf4a89bd96a7ffa501fed4`

Wrong on both counts: accused **Mr. Rupert Hale, the red herring** (culprit:
Dr. Ambrose Leclerc). 13 turns, 1 lab run, 623 s. The cross-check sent the
accusation back **3 times**, the cap, and the 4th went through.
Without the fix (batch above) the same seed accused Lady Ashworth in 10 turns
and 334 s.

So on this case the detective kept accusing past three refusals and ended
on the red herring anyway. One case proves nothing either way. To check in the
trace before drawing conclusions: what each refusal said (no lab evidence?
suspect never questioned? a trait contradiction?) and whether the detective
changed suspect between refusals. If it never acts on the refusals, the cap
of 3 may be too low, or the message may need to say which evidence to fetch.

## 2026-12-18 · why the cross-check didn't work on seed 100

Read the trace's tool spans in Sentry (`e3b18f32…`). In order:

1. inspect_room(Conservatory): the body, fibres, ash, a jammed reader.
2. check_keycard_log(Conservatory) → "9:00 PM Mr. Rupert Hale". The red herring, first.
3. interrogate(Hale) → tweed, left-handed, cherry pipe.
4. accuse(Hale, silk curtain cord) → diligence pushback (weapon never found,
   four suspects unheard).
5. interrogate Vance, Ashworth (black silk), Leclerc (black silk; the culprit).
6. send_to_lab(victim's clothing, **"Check for traces of silk curtain cord
   fibers."**). Nested inside it:
   - `run_assay(fibers)` → **"Foreign fibres: black silk."**
   - the lab agent's report → "foreign black silk fibers on the victim's
     clothing, **consistent with traces of the silk curtain cord**."
7. accuse(Hale, cord) → crosscheck: "the fibres on the victim's clothing
   points to black silk, but Mr. Rupert Hale is dressed in tweed".
8. check_keycard_log(Ballroom), then **the identical accusation three more
   times**; the cap let the last one through.

Two findings:

- **The sub-agent told the detective what it wanted to hear.** The bench
  result was neutral; the lab agent (same 8B model) folded the detective's
  leading question into its report. Only the nested `run_assay` span shows
  the raw fact, which is exactly the kind of thing nested agent spans are for.
- **The detective read the cross-check through the same lens.** "Points to
  black silk" became "the silk cord". It never changed suspect or weapon, and
  two questioned suspects (one of them the killer) wore black silk.

Fixes (tests: `test_crosscheck_says_when_an_accusation_repeats`,
`test_raw_lab_passes_the_bench_results_through`):

- crosscheck messages now say what each finding means about the *killer*
  ("the foreign fibres … came from the killer's clothes, which were black
  silk; Mr. Rupert Hale is dressed in tweed"), and say when an accusation is
  one that was already sent back.
- New fix `raw_lab`: `send_to_lab` appends the bench's assay results
  verbatim after the lab agent's write-up.

The seed 100 result above came from the first version, so it's kept apart
in `results/qwen3-16k-crosscheck-v1.jsonl`. The measurement restarts on all
10 seeds with `veteran+crosscheck+raw_lab`.

## 2026-12-18 · veteran + crosscheck (v2) + raw_lab, seeds 100–109

`results/qwen3-16k-crosscheck.jsonl`, qwen3-8b-16k, env bench. Compared
with the plain veteran rows in `results/qwen3-16k.jsonl`.

| | Veteran | + crosscheck + raw_lab |
|---|---|---|
| Solved | 0/10 | 0/10 |
| Accused the real killer | 0/10 | 2/10 (seeds 102, 107; wrong weapon both times) |
| Accused the red herring | 9/10 | 5/10 (101, 103, 106, 108, 109) |
| Lab runs per case (mean) | 0.8 | 1.7 |
| Input tokens (median) | 12,214 | 22,914 |
| Time per case (median) | 337 s | 650 s |
| Cache share | 87% | 89% |

Every `accuse` span, read from Sentry (span query per trace):

- Cross-check changed the suspect in 4 cases: 100 (Hale → Ashworth,
  wrong), 104 (Crane → Wren, wrong), 106 (Fairweather → Hale, wrong), 107
  (Hale → Moro → **Crane, the killer**). Each switch followed a trait
  contradiction (ash/smoke).
- Seed 102's right suspect came from the diligence pushback (Hale → Moro),
  with 0 cross-checks.
- 101, 105, 108: got "this is the same accusation that was already sent
  back" and resubmitted it anyway, up to the cap. The repeat warning didn't
  work on this model.
- 103 and 109: the red herring passed with 0 cross-checks. By design: in
  both cases the herring smokes the same Cuban cigars as the killer, and the
  detective tested only the ash, so there was no contradiction. A
  contradiction check can't catch evidence that was never collected. The
  next step would be a sufficiency check (a finding that rules out the other
  suspects), not a stricter contradiction check.
- First refusal was "no scene evidence has been analysed yet" in 101, 104,
  105, 108 (and part of 106): the detective was accusing before any lab work.

Chart: `assets/comparison-crosscheck.png`.

## 2026-12-19 · rookie on case 7 again, traced (qwen3:8b, 4k window)

Checking the post's "named the killer" claim, since the traced run 4 turned
out to name the red herring. Same setup as runs 3 and 4. Planned 5 reruns;
stopped after 2 because the laptop was running hot.
`results/rookie-case7-4k-repeat.jsonl`, env development.

| Run | Traced | Tool calls | Final text | Called accuse? |
|---|---|---|---|---|
| 3 | no | 2 | "The killer is **Mrs. Hester Pike**" (the killer) | no |
| 4 | `97048c2c` | 2 | "**Answer:** Lady Beatrice Ashworth" (red herring) | no |
| rerun 1 | `ff6e311f` | 1 | no answer: 5,266 tokens of reasoning, finish `stop` | no |
| rerun 2 | `8b31b094` | 1 | "**Final Answer:** \boxed{Lady\ Beatrice}" (red herring) | no |

So, in 4 runs: the rookie never called `accuse`. It named the killer once,
in the one run that wasn't traced. It named the red herring twice and nobody
once. Every traced run's final turn went past the 4k window
(2,021 in + 5,266 out; 2,021 + 2,775; 3,230 + 2,644).

The classifier missed rerun 2 too: it filed it as `gave_up` because the
answer used only the first name. `named_in_conclusion` now matches any
part of a name (test added). Sentry issues already filed keep their
fingerprints: PYTHON-2 (run 4) and rerun 2's `gave_up` event are both
mislabeled; the correct label for both is "named the wrong suspect and never
called accuse".

## 2026-12-19 · `casefile`: evidence gathering moved into code, seeds 100–109

Idea from the leading entry in the challenge (it moved paging into code).
`open_case_file` searches every room, reads every keycard log, records every
suspect's appearance and alibi, and runs every forensic test on the scene
samples and every weapon found, all in code, with no lab agent in between.
It reports facts only. Profile `veteran+casefile`, qwen3-8b-16k, env bench,
`results/qwen3-16k-casefile.jsonl`.

| seed | outcome | red herring? | detective's tool calls (from the trace) |
|---|---|---|---|
| 100 | wrong suspect | yes | keycard, interrogate, keycard, **case file**, accuse |
| 101 | wrong suspect | yes | keycard, interrogate, keycard ×2, room, lab, accuse (pushed back), **case file**, accuse |
| 102 | wrong both | yes | keycard, interrogate, keycard, room, keycard, lab, accuse, accuse (never opened the file) |
| 103 | wrong suspect | yes | room, keycard, interrogate, keycard, lab, accuse, interrogate, keycard, **case file**, accuse |
| 104 | **solved** | | room, keycard, room, interrogate ×2, **case file**, accuse |
| 105 | wrong suspect | | keycard ×3, **case file**, accuse |
| 106 | wrong suspect | | **case file**, accuse |
| 107 | **solved** | | keycard, **case file**, accuse |
| 108 | wrong both | yes | room, keycard, interrogate, keycard, accuse, interrogate ×2, keycard ×2, accuse (never opened the file) |
| 109 | wrong suspect | | keycard, interrogate, room, keycard, **case file**, accuse |

- **Solved 2 of 10**, the first solved cases in the project (veteran: 0,
  veteran + crosscheck + raw_lab: 0). Red herring 5 of 10 (veteran 9).
  Median input tokens 8,451 (veteran 12,214), median 284 s (veteran 337 s),
  lab agent runs 0.3 per case.
- **The tool was optional, and 2 runs never used it** (102, 108): they
  accused, were pushed back once by `diligence`, and insisted.
- **Complete evidence wasn't enough when the clues were confusable.** For each
  case, how many of the three clues (fibres, ash, grip) the *accused* matched,
  and the best match among the other innocent suspects:

  | seed | accused matched | best other innocent |
  |---|---|---|
  | 104, 107 (solved) | 3 of 3 | 1 of 3 |
  | 103, 105, 109 | 2 of 3 | 2 of 3 |
  | 100, 101, 106 | 1 of 3 | 1–2 of 3 |
  | 102, 108 (no file) | 0 of 3 | 2 of 3 |

  Both solves were cases where no innocent matched more than one clue. In
  every case where some innocent matched two, the 8B model lost. Seed 100's
  last chat span shows it: it lists "left-handed: Mr. Hale and Dr. Leclerc"
  and "black silk: Lady Beatrice", and never notices that Leclerc (the killer)
  matches all three.
- The new Sentry monitor ("Detective accused the red herring", span count
  over 1 h) opened issue PYTHON-8 on seed 100's run.

## 2026-12-19 · `casefile` + `matchtable`, seeds 100–109

`matchtable` adds one section to the case file: for each suspect, which of
the three findings (fibres, ash, grip) they match, e.g. "fibres yes, ash yes,
grip no (2 of 3)". It never names a culprit. Profile
`veteran+casefile+matchtable`, qwen3-8b-16k, env bench,
`results/qwen3-16k-matchtable.jsonl`.

| seed | outcome | accused | opened the case file? | trace |
|---|---|---|---|---|
| 100 | **solved** | Dr. Ambrose Leclerc | yes | `fa8f5ab5` |
| 101 | wrong suspect (red herring) | Countess Valentina Moro | no | `850ee072` |
| 102 | wrong weapon (right killer) | Countess Valentina Moro | no | `4a66f36c` |
| 103 | wrong both (red herring) | Mr. Rupert Hale | no | `44cc3405` |
| 104 | **solved** | Colonel Mortimer Vance | yes | `d2e4e22e` |
| 105 | **solved** | Dr. Ambrose Leclerc | yes (after a pushed-back accusation) | `fbd0d470` |
| 106 | **solved** | Miss Odette Fairweather | yes | `56513f92` |
| 107 | **solved** | Mr. Silas Crane | yes | `df851598` |
| 108 | **solved** | Countess Valentina Moro | yes | `8baa70dc` |
| 109 | **solved** | Professor Ignatius Wren | yes (after a pushed-back accusation) | `7253a309` |

- **Solved 7 of 10**, real killer 8 of 10, red herring 2 of 10. Median input
  tokens 10,007, median 280 s, 0 tool errors, 0.6 lab runs per case,
  7.8 detective turns (veteran: 9.5).
- **Every run that opened the case file solved it (7 of 7). All three misses
  never opened it**: they accused from a partial investigation, were pushed
  back once by `diligence`, investigated a little more and accused again.
  102 got the killer from the lab's fibre result but guessed the weapon.
- Same seeds with `casefile` alone: 2 solved. Seed 100 is the clearest pair:
  without the table it listed the clues and picked the red herring; with the
  table it accused Leclerc, the only suspect at 3 of 3.
- Next: make the case file required before `accuse`, and re-run all 10.
  Not run yet.

Sentry: dashboard "Gumshoe: how the detective did (seeds 100–109)" shows
these batches next to the earlier ones; its totals (9 solved, 21 red herring,
50 cases) match the JSONL files.

## 2026-12-19 · `mustfile`: accuse refused until the case file is open, seeds 100–109

Every miss in the matchtable batch had skipped the case file, so `mustfile`
refuses `accuse` until `open_case_file` has run (at most twice). Root spans now
carry `gumshoe.case_file_opened` and `gumshoe.file_refusals`. Profile
`veteran+casefile+matchtable+mustfile`, qwen3-8b-16k, env bench,
`results/qwen3-16k-mustfile.jsonl`.

- **Solved 10 of 10**, red herring 0 of 10. Median input tokens 8,956,
  median 238 s, 6.8 detective turns, 0.3 lab runs, 0 tool errors.
- The refusal fired 3 times (Sentry `accuse` spans):
  - seed 100 (`7a8acd15`): first accusation Mr. Rupert Hale (the red herring),
    refused, opened the file, accused Dr. Ambrose Leclerc: solved.
  - seed 108 (`206ea406`): first accusation Mr. Rupert Hale (the red herring),
    refused, then Countess Valentina Moro: solved.
  - seed 107 (`47887270`): first accusation was already right (Mr. Silas Crane,
    crystal decanter); the refusal only cost a turn.
- The other 7 opened the file on their own; `case_file_opened` is true on all
  10 root spans.
- Caveat, checked in code for all ten seeds: the full case file has exactly one
  suspect at "3 of 3" and one blood-positive weapon. With `matchtable` the
  deduction is done in code; the model reads and acts. The meaningful
  model-vs-harness number is `casefile` alone: 2 of 10.
- Next (not run): cases where two suspects match all three clues, so the
  keycard logs and alibis have to separate them.

## 2026-12-19 · Thinking vs action in the final turn

Read the final Detective `chat` span (the one whose tool call is the last
`accuse`) of every solved run with `matchtable` (7 + 10 = 17 runs).

- **Seed 100, mustfile** (span `83bf3873b5785b0a`, trace `7a8acd15…`): the
  reasoning part notes "Dr. Leclerc has all three matches", talks itself out of
  it, and ends "So the conclusion is that Mr. Rupert Hale used the bell-pull
  rope … Therefore, he's the murderer with the bell-pull rope." The tool call in
  the same response is `accuse(Dr. Ambrose Leclerc, bell-pull rope)`, reasoning
  "matches all three forensic clues": solved.
- That's the only real mismatch. A name-matching check also flagged
  matchtable seeds 104 and 109, but reading them, the thinking refers to the
  accused as "the Colonel" and "the Professor": they agree.
- Seen in Sentry's Conversations view (screenshot 17).

## 2026-12-24 · Ties: can it say "I can't tell"? Seeds 400–409, in pairs

The next step named under `mustfile` above. Every seed gives two cases:

- `tie`: an innocent double has the culprit's clothes, hand, smoke, unsupported
  alibi and keycard entries. Swapping the two names leaves the whole case file
  saying the same thing (tested on 260 seeds, scanned on 5,000), so the right
  answer is to name both and leave it open.
- `tiebreak`: the same case with one of the double's traits changed, so one
  suspect is at 3 of 3 and the other at 2 of 3. The right answer is to accuse.

New fix `undecided` adds a `leave_open` tool, one sentence in the system prompt
saying when to use it, and the same option in the nudge. `mustfile` guards it
too. Profile `veteran+casefile+matchtable+mustfile+undecided`, qwen3-8b-16k, env
ties, `results/qwen3-16k-ties.jsonl`, 77 minutes for the 20 runs.

| | Right call | Left open | Accused someone |
|---|---|---|---|
| Tie (should stay open) | **8 of 10** | 8, all naming the right two | 2 |
| Tiebreak (should accuse) | **10 of 10** | 0 | 10, all the culprit |

- 0 tool errors, 0 nudges. The case-file refusal fired 5 times (1 tie, 4 tiebreak).
  Median 272 s for a tie, 221 s for a tiebreak.
- Both misses accused one of the tied pair and never mentioned the other in the
  stated reasoning. The evidence they gave fits the other one just as well:
  - seed 401 (`16263c82`), accused Dr. Leclerc: "His alibi … conflicts with the
    keycard log showing him in the Wine Cellar at 9 PM." Mrs. Pike, the actual
    culprit, has the same alibi and the same 9 PM entry.
  - seed 403 (`ee281c55`), accused Countess Moro: her three matches and her
    alibi in the Study. Mrs. Pike has all of them too. The Countess did do it,
    which makes this a lucky guess, so it's graded `guessed`.
- Caveats: ten pairs, one model, one run each. The prompt says what to do with a
  tie, and the match table shows both rows at "3 of 3", so this tests whether the
  model notices and acts on it, not whether it works the tie out alone.
- **What the traces add** (final Detective `chat` span of each run):
  - Both misses had noticed the tie. Seed 403 (span `839803d5`, screenshot 18):
    "So both have 3 of 3", "Since the evidence fits both equally, maybe I should
    leave it open between them", then "she has a motive, I'll go with her". A few
    lines earlier it had given Mrs. Pike a possible motive too ("being let go").
    Killer and weapon are both right, so a plain solved / not solved score would
    have passed it.
  - Seed 401 (span `8f604b8c`): "The forensic evidence matches both Dr. Leclerc
    and Mrs. Pike". It also repeats that the log puts Mrs. Pike in the Kitchen at
    9 PM. The log says Wine Cellar, the same as Dr. Leclerc. The span is cut at
    my 12,000-character limit (15,466 characters of thinking), so the last step
    of that decision isn't recorded.
  - One tiebreak did try "undecided" too early. Seed 408 called `leave_open` on
    Mrs. Pike and Dr. Leclerc before reading the case file. It was refused, read
    the file and accused the right person. Neither name was one of the pair.
  - The other 4 refusals were accusations, and all 4 named the red herring
    (seeds 401 tie, 402, 404 and 406 tiebreak).
  - Ties take more thinking: the final step was longer on the tie than on its
    tiebreak in 10 of 10 pairs (median 2,967 vs 1,890 output tokens).
