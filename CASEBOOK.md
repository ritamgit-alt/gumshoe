# The full casebook

The long version of the Gumshoe write-up: every fix, every experiment and every screenshot. For the raw run-by-run notes, see [FINDINGS.md](FINDINGS.md).

> Same murders, same 8B model, six harnesses. The first detective never arrested anyone. The second arrested someone every time, and it was nearly always the wrong person. A verifier didn't fix it. What finally worked was taking the legwork away from the model: with the evidence gathered in code it solved 7 of 10, and once the traces showed that every miss had skipped the case file, making the file required got it to **10 of 10**. Then I ran the final harness, unchanged, on 20 cases it had never seen: **20 of 20**. Here's what Sentry's traces showed me at each step, including two bugs in my own code that I'd never have found from the scores.

![Results card: cases solved went 0, 0, 0, 2, 7, 10 across six harnesses on the same 10 murders, accusations of the innocent red herring went 9, 5, 5, 2, 0, and the final harness then solved 10 of 10 new cases and 10 of 10 new hard cases](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/mkehgjbldy2zw2rtnx38.png)

## What I Built

**Gumshoe** is a 1930s noir detective agent. Each case is a country-house murder generated from a seed: five suspects, a lying killer, a hidden weapon, keycard logs, and fibres and ash at the scene. A **Detective** agent questions suspects, searches rooms, reads keycard logs and sends evidence to a **Forensics Lab** sub-agent. Then it makes one accusation.

The twist that makes it a tracing project: **the generator knows who did it.** Every run is graded automatically, and the grade goes onto the root span. So I'm not scrolling through traces hoping to spot something. I can filter Sentry to *the cases the agent got wrong* and read the exact sequence of calls that led there.

- **Model:** `qwen3:8b`, running locally through [Ollama](https://ollama.com). Free, private, and anyone can re-run every experiment in this post on a laptop. (I ran it on an M2 Pro with 16 GB.)
- **Harness:** a hand-written agent loop in Python, instrumented by hand with the Sentry Python SDK 3.1. Every result in this post comes from `qwen3:8b`.
- **Who it's for:** anyone building a tool-using agent who wants to see what debugging with traces looks like when you *know* the right answer.

### Why this matters beyond a murder mystery

Most agent traces can't tell you whether the agent was *right*. Production agents rarely get an answer key, but they often get a signal: a reopened ticket, a failing test, a user who undid the change. Gumshoe is that pattern in its simplest form. **Put the outcome on the trace**, then let Sentry do what it's good at: group the failures, count them, and take you to the span where things went wrong. Every lost case becomes a Sentry **Issue named after how it was lost**, linked to its trace.

## Demo

[Watch the demo video](https://youtu.be/LZFc6b0_STI)

*Under two minutes, captions only. Every frame is real output or a real Sentry screen, zoomed to the span that matters.*

## Code

This repository.

**Try it in 60 seconds, no keys and no model needed:**

```bash
git clone https://github.com/ritamgit-alt/gumshoe && cd gumshoe
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python -m gumshoe case --seed 7                             # the case, and its solution
python -m gumshoe solve --provider oracle --profile rookie   # a scripted detective
pytest -q                                                   # checks the span tree offline
```

With a Sentry DSN in `.env` and Ollama running, `python -m gumshoe solve --provider ollama --model qwen3-8b-16k --seed 7 -v` runs the real thing (the README has the two-line Modelfile for the 16k window; section b explains why it matters).

## How I Traced My Agent with Sentry

The agent talks to more than one backend, so I emit the `gen_ai` spans myself, with the same shape for every model, and switch off the automatic integrations so nothing is counted twice:

```python
sentry_sdk.init(
    dsn=os.environ["SENTRY_DSN"],
    traces_sample_rate=1.0,
    data_collection={"gen_ai": {"inputs": True, "outputs": True}},
    disabled_integrations=[AnthropicIntegration(), OpenAIIntegration()],
)
```

Each case is one trace and one Sentry **conversation**:

```plaintext
case 0007: The Final Toast              op=gumshoe.case        gumshoe.outcome=…
└── invoke_agent Detective              op=gen_ai.invoke_agent
    ├── chat qwen3-8b-16k               op=gen_ai.chat         tokens, cache, messages, reasoning
    ├── execute_tool check_keycard_log  op=gen_ai.execute_tool args, result, errors
    ├── execute_tool send_to_lab
    │   └── invoke_agent Forensics Lab  ← the sub-agent nests under the tool call
    │       ├── chat qwen3-8b-16k
    │       └── execute_tool run_assay
    └── execute_tool accuse
```

- **Model calls** are `gen_ai.chat` spans with input, output and cached tokens, the finish reason, the messages, and the model's reasoning. They feed the **AI Agents** dashboard.
- **Tool calls** are `gen_ai.execute_tool` spans. A failed call gets `status=error` and an `error.type`, so Explore can count errors per tool (screenshot at the end).
- **Conversations:** `sentry_sdk.ai.set_conversation_id(...)` per case, so each case reads as one conversation.
- **Failures become Issues:** every lost case calls `capture_message` with the fingerprint `["gumshoe-case-failure", <failure mode>]`. The Issues stream then shows one issue per *kind* of mistake, with a count, the case details, and a link to every trace.
- **The grade** goes on the root span as attributes (`gumshoe.outcome`, `gumshoe.accused`, `gumshoe.culprit`, `gumshoe.fooled_by_red_herring`, token totals…), so **Explore** can group results by configuration.

## What the Traces Showed

I built the agent twice. The **rookie** is what a first draft looks like: tools that return whatever the backend returns, free-form string arguments, bare error messages. The **veteran** has seven fixes (two of them, prompt caching and a cheaper lab model, only apply to a hosted API backend, so on Ollama they change nothing). Then I ran both on the same 10 cases (seeds 100–109).

| qwen3:8b, 10 cases each | Rookie | Veteran |
|---|---|---|
| Solved | 0 / 10 | 0 / 10 |
| How it ended | ran out of turns (30), every case | an accusation, every case |
| Tool errors per case (mean) | 26.2 | **0** |
| Input tokens per case (median) | 157,759 | **12,214** (13× fewer) |
| Time per case (median) | 18 min | **5.6 min** |
| Accused the red herring | — | **9 / 10** |

![Rookie vs veteran, same model, same 10 cases](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/gakwuyeqkk9goycrg0ck.png)

The harness fixes worked: no tool errors, 13× fewer tokens, three times faster. And the veteran solved exactly as many cases as the rookie: none. That gap is the story, and the traces explain both halves. (It ends at 10 of 10, three fixes later; each of those fixes came from a trace too. Sections 3 and 4.)

### 1. How the agent performs

- **Tokens are the bill, even when the bill is $0.** Sentry prices calls by model name, and a local model has no price, so the cost panels stay empty for this run. Token counts tell the story instead: the rookie burned a median of **157,759 input tokens** per case, against 12,214 for the veteran.
- **Caching hides the waste but doesn't remove it.** 95% of the rookie's input tokens were served from Ollama's prompt cache (87% for the veteran), so the bloat cost less time than it should have. The rookie's chat spans still show the context growing every turn.
- **The time goes to thinking, not tools.** The tool spans take milliseconds, except `send_to_lab`, which wraps a whole lab agent. The `chat` spans take from 5 seconds to over 3 minutes each. The longest in the case 7 traces was a 119-second turn, more on that below.

![Sentry's AI Agents overview: 66 agent runs, 594 tool calls](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/zxm1x539nudjovytt392.png)
*Sentry's Agents overview for the week: 35 Detective runs, 31 Forensics Lab runs, 594 tool calls, 321 of them `accuse`. Estimated Cost is empty because a local model has no price.*

### 2. What went wrong

**a. It never arrested anyone, and Sentry's label was wrong because of me.** I ran the rookie on case 7 (*The Final Toast*) four times with the same model and settings. It never called `accuse`, not once. Each time it read one or two tool results, thought at length, and stopped with no tool call:

| Run | Traced | Its final answer |
|---|---|---|
| 1 | no (before Sentry) | "The killer is **Mrs. Hester Pike**" (the real killer) |
| 2 | yes | "**Answer:** Lady Beatrice Ashworth" (the red herring) |
| 3 | yes | none: 5,266 tokens of reasoning, then it stopped |
| 4 | yes | "**Final Answer:**" `\boxed{Lady\ Beatrice}` (the red herring) |

My first draft of this post had a different headline: *"named the killer, then never arrested her"*. That came from run 1, the one run I hadn't traced. Sentry seemed to back it up, because it filed run 2 under **"Detective named the culprit but never called accuse"**. Then I opened run 2's last `chat` span to screenshot it, and the answer was Lady Ashworth.

The bug was mine. My failure classifier checked whether the killer's surname appeared *anywhere* in the final text, and run 2's text says "Other suspects (Dr. Leclerc, Colonel Vance, Mr. Quill, and Mrs. Pike) were not in the Ballroom." It ruled the killer out, and my code read that as naming her. Run 4 exposed a second miss: it answered with a first name only, so it got filed as "stopped without an accusation". **Fix:** the classifier now reads only the conclusion (after the last "answer" or "the killer is"), matches any part of a name, and has its own failure mode, "named the wrong suspect and never called accuse", with regression tests for both traced answers.

The lesson I didn't expect: **the grader is code too.** I'd put the outcome on every trace so Sentry could group failures for me, and Sentry grouped them faithfully, under labels my own bug had written. The span's raw output was the only thing that caught it.

![The rookie's last chat span: its answer is Lady Beatrice Ashworth](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/cors1n5l9f6eyobtjsd8.png)
*Run 2's last `chat` span. The answer is Lady Beatrice Ashworth. Mrs. Pike appears only in the list of suspects it ruled out.*

**b. The context window I didn't know I had.** Ollama loaded the model with a **4,096-token** window by default, and the thinking counts against it. The trace's token counts gave it away. Here's the veteran on case 7:

| turn | input | cached | output | input + output |
|---|---|---|---|---|
| 5 | 1,215 | 1,135 | 709 | 1,924 |
| 6 | 1,257 | 1,215 | **3,539** | **4,796** |
| 7 | 1,830 | **4** | 740 | 2,570 |
| 8 | 1,982 | 1,830 | **2,559** | **4,541** |
| 9 | 2,073 | **4** | 686 | 2,759 |

Every turn that went past 4,096 was followed by a turn with **4** cached tokens instead of about 1,800: the server had shifted the context mid-generation. Every traced rookie run from (a) ended on one of these overflow turns too: 3,230 tokens in and 2,644 out, 2,021 + 5,266, and 2,021 + 2,775. **Fix:** a 16k window (`num_ctx 16384`). With the same input as run 2's last turn, a 16k run took 45 seconds instead of 96, wrote 1,156 tokens instead of 2,644, and ended in a tool call. One run, so I treat it as evidence, not proof. All the batch runs above use the 16k window.

![Turn 7 of the veteran's case 7 trace: Cache Read 4](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/43ekx41tjsxibcd5l6eq.png)
*Turn 7, right after the 1.99-minute turn 6: 1,830 input tokens, **Cache Read 4**.*

**c. A bare error trapped the rookie for 25 turns.** With the bigger window, the rookie stopped giving up early and started getting stuck instead. On seed 104 (*The Cold Decanter*) it made four tool calls, settled on Mr. Silas Crane, and called `accuse(Mr. Silas Crane, "fire irons")`. Fire irons aren't one of the case's weapons: they're background clutter that the rookie's raw room listings show in five of the six rooms. It got `KeyError('fire irons')`, a message that says what's wrong but not what's valid. So it tried to fix the wording: "set of fire irons" (10 times), "a set of fire irons" (9 times), "fire irons" again (7 in all). That's **26 failed `accuse` calls in a row**, until its 30 turns ran out, and it's where the ~26 errors per case come from. In Sentry it's a column of red `execute_tool accuse` spans, each with the same `KeyError`. (Crane was the red herring, too, so even the right weapon name wouldn't have saved it.) **Fix (`schemas`):** the valid weapons go into the tool's schema as an `enum`, and errors list the valid values. Veteran tool errors: **0**.

![One of the rookie's 26 failed accuse calls](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/iik4hylul3qvlkx1unip.png)
*Seed 104: a column of `execute_tool accuse` spans. The selected one: `KeyError('set of fire irons')`.*

**d. A trace caught a bug in my own code.** Before the batch, one rookie run on case 7 got out of the error loop by accusing someone "with the ash sample", and my `accuse` tool **accepted it**. It was checking the weapon against every item in the case, including the lab samples. I'd never have found this from the final score; I found it reading the span's arguments. **Fix:** `accuse` only accepts real weapons, plus a regression test. (The 10-case batches all ran after this fix.)

**e. The red herring, 9 times out of 10.** Every case has an innocent suspect whose keycard entry puts them in the murder room just before the murder. The veteran accused that person in **9 of 10** cases. Sentry grouped every one of them into a single issue, **"Detective accused the red herring"**, which keeps counting across runs. The worst one is case 7 with the 16k window:

1. It sent the ash to the lab: *consistent with Turkish cigarettes*.
2. It questioned Lady Ashworth (*cherry pipe tobacco*) and Mrs. Pike (*Turkish cigarettes*).
3. It accused Lady Ashworth.

It had the contradiction in hand and set it aside, because Lady Ashworth's 9:00 PM keycard entry was the first thing it read. It even wrote the contradiction into the `reasoning` argument of its own `accuse` call:

> "The ash sample matches Mrs. Pike's Turkish cigarettes, and the keycard log in the Ballroom was tampered to hide Lady Beatrice's presence."

Its thinking in that last `chat` span goes around the same loop for several paragraphs ("The ash is Turkish, which matches Mrs. Pike. So she might have been there. But her alibi is the Kitchen.") and settles with *"The user might have to proceed with the accusation."* The evidence named the killer and the detective arrested someone else. That's in the span, word for word.

![The lab agent's run_assay span nested under send_to_lab](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/2in1gnxd0kvs04l25i2i.png)
*The Forensics Lab is its own agent, nested under the detective's `send_to_lab` call. Its `run_assay`: "Ash is consistent with Turkish cigarettes."*

![The final accuse span: Lady Ashworth, with reasoning that names Mrs. Pike's cigarettes](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/qlz4mhf1ntoo1ug7anm5.png)
*The final `accuse`: suspect Lady Beatrice Ashworth, reasoning that starts with Mrs. Pike's Turkish cigarettes.*

My first attempt at a fix, `diligence`, pushes back once on an accusation made before every suspect is questioned. It fired in all 10 cases and turned none of them into a solve. On case 7 you can watch it happen: the detective questioned Mrs. Pike, then accused Lady Ashworth again.

![Sentry Issues: one issue per failure mode](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/cz4vxq1t2p88gzshfoo6.png)
*One Sentry issue per failure mode, each counting its own occurrences across every run.*

**f. The sub-agent told the detective what it wanted to hear.** This one only shows up because the Forensics Lab is its own agent, with its own spans nested under the tool call. On seed 100 the detective had already decided on the butler and the silk curtain cord. It sent the victim's clothing to the lab with a leading question: *"Check for traces of silk curtain cord fibers."* Inside the `send_to_lab` span:

- the lab bench's `run_assay` span returned **`Foreign fibres: black silk.`** That's a neutral fact: the killer wore black silk.
- the lab *agent* (the same 8B model) wrote back: *"black silk fibers on the victim's clothing, **consistent with traces of the silk curtain cord**."*

The detective took that as confirmation. Two of the suspects it had already questioned wore black silk, and one of them was the killer. The waterfall shows the fact and the spin in neighbouring spans.

![The lab agent's report: consistent with the silk curtain cord](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/lxn1l0bueb5ncsau2s22.png)
*The detective's request ("Check for traces of silk curtain cord fibers") and the lab agent's report.*

![The lab bench's run_assay result: black silk](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/l36qm8kig05nl73vxfid.png)
*One level down, the lab bench's `run_assay`: "Foreign fibres: black silk."*

### 3. How I fixed it

| Problem (from the traces) | Fix | Measured change (rookie → veteran, all fixes together) |
|---|---|---|
| Tool results drowning the context | `concise`: tools return facts, not raw dumps | 157,759 → 12,214 input tokens per case |
| Bare errors, retried forever | `schemas`: enum + strict schemas + errors that list valid values | 26.2 → 0 tool errors per case |
| Context window overflow, stopping without accusing | `num_ctx 16384`, with `nudge` as a backup | every veteran case ended in an accusation; the nudge never had to fire |
| Lab samples accepted as weapons | `accuse` validates weapons | regression test |
| The red herring | `crosscheck` (below) | accused the red herring 9 → 5 of 10; real killer accused 0 → 2 (measured together with `raw_lab`, veteran → veteran + both) |
| Evidence collected badly, then misread | `casefile` + `matchtable` (below) | solved 0 → 7 of 10; red herring 9 → 2 of 10 (veteran → veteran + both) |
| The model skipping the case file | `mustfile` (below) | solved 7 → **10 of 10**; red herring 2 → 0 |
| The lab agent echoing a leading question | `raw_lab`: bench results passed through verbatim | not measured on its own; see below |

**The red herring needed a different kind of fix.** The traces showed that the veteran *had* the evidence, but didn't check its theory against it. So `crosscheck` makes the harness do that check. When the detective accuses, the harness compares the accusation with what **this run** has established (lab results, and the suspects it has questioned), and sends it back with the contradictions spelled out:

```plaintext
The Chief Inspector checks your accusation against your own notes and won't sign it:
- the foreign fibres on the victim's clothing came from the killer's clothes, which were black silk; Mr. Rupert Hale is dressed in tweed
Investigate further, then accuse again.
```

It never reveals anything the detective hasn't found itself, and it gives up after three refusals. It's the verifier pattern: a cheap, deterministic check on the model's output.

**Version 1 didn't work, and the trace showed why.** The first wording said the fibres *"point to black silk"*. The detective had just been told about "silk curtain cord fibers" by its own lab (section f), read "black silk" as the weapon, and resubmitted **the identical accusation** three times until the cap let it through. So version 2 says what each finding means about the *killer*, and says when an accusation is one that was already rejected. A second fix, `raw_lab`, appends the lab bench's results verbatim to every lab report, so a sub-agent's paraphrase can't replace the fact.

**Result, same model and same 10 cases, veteran vs veteran + `crosscheck` + `raw_lab`:**

| | Veteran | + crosscheck + raw_lab |
|---|---|---|
| Solved | 0 / 10 | 0 / 10 |
| Accused the real killer | 0 / 10 | 2 / 10 (both with the wrong weapon) |
| Accused the red herring | 9 / 10 | 5 / 10 |
| Lab runs per case (mean) | 0.8 | 1.7 |
| Input tokens per case (median) | 12,214 | 22,914 |
| Time per case (median) | 337 s | 650 s |

![Veteran vs veteran with crosscheck and raw_lab, same 10 cases](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/l20vegfewqxcvax83rz8.png)

Still no solved cases, so I'm not going to call this a win. Reading every `accuse` span in the ten traces, here's what the fix actually did:

- **It changed the detective's mind in 4 cases, and once that led to the killer.** On seed 107 it was refused twice ("the ash at the scene came from the killer's cherry pipe tobacco; Mr. Rupert Hale smokes Cuban cigars"), switched suspect each time, and the third accusation named the real killer. The other right suspect (seed 102) came from the older `diligence` pushback, not the cross-check.
- **In 3 cases the 8B model ignored it.** Seeds 101, 105 and 108 got *"this is the same accusation that was already sent back"* and resubmitted it anyway, until the three-refusal cap let it through. A verifier can refuse; it can't make a small model reconsider.
- **In 2 cases the cross-check was right to stay quiet, and that's the interesting part.** On seeds 103 and 109 the red herring smoked the same Cuban cigars as the killer. The detective only tested the ash, which can't tell them apart, so there was no contradiction to report. The cross-check catches evidence the detective *ignored*; it can't catch evidence the detective *never collected*. That pointed at the fix that finally worked (next section).
- **It roughly doubled the cost:** twice the lab runs, twice the tokens, twice the time. Every refusal is more investigating.

![Cross-check refusal on seed 107](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/lgfdtzrgda5tb2rtktid.png)
*Seed 107: the cross-check sends back an accusation of Countess Moro.*

![Seed 107's final accusation names the real killer](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/wufd7rm60w18hvq616hm.png)
*Next, the detective questions Mr. Silas Crane for the first time, then accuses him: "The ash sample matches cherry pipe tobacco, which only Mr. Silas Crane smells of." The right suspect, with the wrong weapon.*

### 4. The fix that worked: take the legwork away from the model

Two things kept showing up in the traces: the detective **collected evidence badly** (it tested one sample, skipped suspects, trusted the first keycard entry it read), and a verifier couldn't make up for evidence that was never collected. So I moved the collecting into code.

**`casefile`** adds one tool, `open_case_file`. In code, with no model and no lab agent involved, it searches every room, reads every keycard log, writes down every suspect's appearance and alibi, and runs every forensic test on the scene samples and on every weapon it finds. It returns facts only. Deciding who did it is still the model's job.

The first case came back wrong, so I read the trace. The model had the complete file and still accused the red herring. Its last `chat` span lists "left-handed: Mr. Hale and Dr. Leclerc" and "black silk: Lady Beatrice", and never notices that Dr. Leclerc matches all three clues. He was the killer. Across the batch it was the same story: **both cases it solved were ones where no innocent suspect matched more than one clue. Whenever an innocent matched two of the three, it lost.** The evidence was complete; the cross-referencing wasn't.

So **`matchtable`** adds one more thing to the case file: a line per suspect saying which findings they match ("fibres yes, ash yes, grip no (2 of 3)"). That's a comparison, not a verdict. The case file still doesn't say who did it.

**Result, same model and same 10 cases:**

| | Veteran | + casefile | + casefile + matchtable | + casefile + matchtable + mustfile |
|---|---|---|---|---|
| Solved | 0 / 10 | 2 / 10 | 7 / 10 | **10 / 10** |
| Accused the real killer | 0 / 10 | 2 / 10 | 8 / 10 (one with the wrong weapon) | **10 / 10** |
| Accused the red herring | 9 / 10 | 5 / 10 | 2 / 10 | **0 / 10** |
| Input tokens per case (median) | 12,214 | 8,451 | 10,007 | 8,956 |
| Time per case (median) | 337 s | 284 s | 280 s | 238 s |

(`mustfile` is explained two paragraphs down.)

![Veteran vs each later fix, same 10 cases](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/urufgi0cbgg79vw7cfnf.png)

It also got cheaper: fewer tokens and less time than the plain veteran, because one tool call replaces several rounds of searching and questioning (6.6 to 7.8 detective turns per case, against 9.5).

The traces explain the three it still lost, and it's the cleanest finding in this project: **every run that opened the case file solved its case (7 of 7). The three misses never opened it.** They accused straight from their own half-finished investigation, got pushed back once by `diligence`, and insisted. The tool was there; the model didn't always reach for it. With `casefile` alone, two runs skipped it too.

So the last fix, **`mustfile`**, is one `if`: `accuse` is refused until the case file has been opened ("The Chief Inspector won't take an accusation until you've read the case file"), at most twice, so a stubborn model can't loop forever. It also puts `gumshoe.case_file_opened` on the root span, so "did it read the file?" is now a filter in Sentry instead of something I count by hand.

Same 10 cases: **10 of 10 solved, the red herring never accused.** The refusal fired 3 times. Twice (seeds 100 and 108) the first accusation was the red herring, Mr. Rupert Hale; the detective opened the file and came back with the real killer. Once (seed 107) the first accusation was already right, and the refusal just cost one extra turn. The other 7 runs opened the file on their own.

![Seed 100: the accusation of the red herring is refused, the detective opens the case file, and accuses the killer](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/kdgfn0ry15yhnifjvhd0.png)
*Seed 100 with `mustfile`. The detective accuses Mr. Rupert Hale (the red herring) and is refused; it calls `open_case_file`, and its next accusation starts "Dr. Ambrose Leclerc matches all three forensic..." Leclerc did it.*

**I want to be straight about what 10 of 10 means.** I checked all ten case files: each has exactly one suspect at "3 of 3" and exactly one weapon with blood on it. With `matchtable`, the code has done the deduction, and the model's job is to read one page and act on it. That's not an 8B model becoming a great detective. It's a harness that leaves the model only the part it's reliable at. The interesting numbers are the ones before that: with every fact in front of it but no comparison table, the same model solved 2 of 10.

**And the trace caught the model getting it right for the wrong reason.** Seed 100's final `chat` span has two parts: the thinking and the tool call. The thinking spends 5,000 characters going back and forth, notices that "Dr. Leclerc has all three matches", talks itself out of it, and ends: *"So the conclusion is that Mr. Rupert Hale used the bell-pull rope… Therefore, he's the murderer."* The tool call in the same response accuses **Dr. Leclerc**, "matches all three forensic clues". Correct. The score says solved; the reasoning says Hale. I checked the final turn of all 17 solved runs with the match table, and this is the only one where the thinking and the action disagree, but it's a good reason never to read a model's reasoning as the reason it did something. Only the span shows you both.

![Sentry's Conversations view for seed 100: the thinking concludes Hale](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/c4jlnglkl6zr5lrkvvd2.png)
*Sentry's Conversations view, seed 100 with `mustfile`: 7 LLM calls, 14K tokens. The last thinking step ends on "he's the murderer" about Mr. Rupert Hale; the accusation right after it (screenshot above) names Dr. Leclerc.*

![A solved case: three tool calls, with the case file in the span's output](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/10zl2f8ysepr25mekany.png)
*Seed 107 with `casefile`: one keycard check, `open_case_file`, then `accuse(Mr. Silas Crane)`, the right man. The span's Output tab shows the case file the model read.*

A small model is good at reading a short, complete page and making a call. It's bad at legwork and bookkeeping. The harness should do those, and the trace tells you which is which.

### 5. Testing it on 20 cases it never saw

Every fix above came from reading traces on seeds 100–109, and the 10 of 10 is measured on those same seeds. That's tuning on the test set. So I ran the final harness, unchanged, on 20 new cases: seeds 200–209, and seeds 300–309 in **hard** mode (six suspects, and one innocent also lies about where they were). Each batch went to its own Sentry environment, `heldout` and `hard`, so none of it mixes with the runs I tuned on.

| Final harness, qwen3:8b | Tuning cases (100–109) | New cases (200–209) | New hard cases (300–309) |
|---|---|---|---|
| Solved | 10 / 10 | **10 / 10** | **10 / 10** |
| Accused the red herring | 0 / 10 | 0 / 10 | 0 / 10 |
| `mustfile` refusal fired | 3 | 5 | 2 |
| Input tokens per case (median) | 8,956 | 8,080 | 8,742 |
| Time per case (median) | 238 s | 190 s | 202 s |
| Tool errors | 0 | 0 | 0 |

![Sentry Explore: graded root spans in the heldout and hard environments, all solved](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/k6mekz5bj4h78wh2we19.jpg)
*Explore, `gumshoe.case` root spans in the `heldout` and `hard` environments, grouped by outcome: 10 solved in each, nothing else.*

The score held, but the refusal row is the part worth reading. I pulled the `accuse` and `open_case_file` spans from Sentry for the 7 new runs where the refusal fired. **In all 7, the first accusation was the red herring.** All 7 then opened the case file and named the real killer. So on cases it had never seen, the 8B model still went for the innocent suspect whose keycard put them in the murder room, 7 times in 20, and the one `if` caught it every time. The model didn't get better at this; the harness stopped it from acting on it.

Hard mode didn't make it harder, and I checked why. I generated the case file for all 20 new cases: every one still has exactly one suspect at "3 of 3". The extra lie changes the keycard and alibi story, but the forensic table doesn't depend on it. So these runs show the harness carries over to new cases of the same kind. They don't show what happens when the table can't settle it; that's first on the list below.

### 6. Turning the traces into a safeguard

The grade is already on every root span, so a regression alarm is a query away. I made two things in Sentry:

- A **monitor**, "Detective accused the red herring": the count of `gumshoe.case` spans with `gumshoe.fooled_by_red_herring:true` over an hour, alerting above 0. It fired on its first real case: the first `casefile` run accused the red herring and Sentry opened **PYTHON-8**.
- A **dashboard** built on the same root spans: solved and red-herring counts per harness, and the cost of each harness per case.

![The red-herring monitor and the issue it opened](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/clmj0yq68wf20wo14lzu.png)
*The monitor: a span query on the graded root spans. The spike on the right is the new batches; PYTHON-8 is the issue it opened.*

![Sentry dashboard: solved and red-herring counts per harness](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/zh2ofqk7sj5qxsier7e4.png)
*The dashboard. Every number matches my local result files: 19 solved in total (2 + 7 + 10), 21 red-herring accusations (9 + 5 + 5 + 2 + 0), 60 cases.*

## What I'd do next

- **Cases the table can't settle.** Right now one suspect always matches all three clues, even in hard mode (section 5). Cases where two do, so the model has to use the keycard logs and alibis to separate them, would show how much reasoning is left to the model, and whether the 2-of-10 problem comes back.
- **A bigger model.** Everything here is an 8B model on a laptop. A stronger model would show which failures belong to the harness and which to the model.
- **More cases for the earlier harnesses.** The final harness has 30 cases behind it now; the earlier ones have 10 each, enough to see 0 → 2 → 7 → 10, not enough for exact rates. The scripts re-run any range of seeds.

## Traces and Screenshots

![Agent Activity timeline for case 7](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/v01dncavj70696b72eqc.png)
*Agent Activity for the veteran's case 7 run: every model call and tool call in order, with the lab agent nested inside `send_to_lab`.*

![Tool spans grouped by tool and status](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/sbee8sgeno7lpimxlnh8.png)
*Explore, tool spans grouped by tool and status: 253 failed `accuse` calls, more than any other tool's total.*

![Case outcomes grouped by profile](https://dev-to-uploads.s3.us-east-2.amazonaws.com/uploads/articles/aq2a4vfz6um9vmk3o87q.png)
*Explore, root spans grouped by profile and outcome. The same numbers as the tables above, straight from Sentry.*

## Bonus

- **Conversations:** one per case; Sentry titles each one from the case briefing. That view is where I found the case whose thinking named the wrong man while its tool call named the right one (section 4).
- **Broken tool calls:** the rookie's red `accuse` spans, and 253 failed `accuse` calls counted in Explore (section c).
- **Wasted tokens:** the rookie's 13× input tokens, and the cache resets from the context window (section b).
- **Multi-agent:** the Forensics Lab is a second agent, nested under the `send_to_lab` tool span.
- **Turning traces into alerts:** a span-based monitor on the graded root spans opens an issue whenever a case ends on the red herring, and a dashboard compares every harness (section 6).
