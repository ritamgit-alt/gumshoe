# 🕵️ Gumshoe

![Gumshoe cover: My agent never arrested anyone](assets/cover.png)

**A noir detective agent that solves murders it can be graded on, traced end to end with Sentry Agent Tracing.**

▶️ **Demo video (about 1¾ min):** https://youtu.be/LZFc6b0_STI

Gumshoe generates a country-house murder from a seed: a manor, five or six
suspects, alibis, one lying killer, a hidden weapon, keycard logs and
forensic clues. A **Detective** agent investigates with tools and hands
evidence to a **Forensics Lab** sub-agent. Then it makes one accusation.

Because the generator knows the answer, **every trace is graded**. The root
span carries `gumshoe.outcome = solved | wrong_suspect | wrong_weapon | …`,
so you can open Sentry, filter to failed cases, and read exactly where the
detective went wrong: which tool call, which lab run, which wasted turn.

```
case 0107: The Broken Clock                       gumshoe.case  (graded)
└── invoke_agent Detective                        gen_ai.invoke_agent
    ├── chat qwen3-8b-16k                         gen_ai.chat
    ├── execute_tool interrogate                  gen_ai.execute_tool
    ├── execute_tool send_to_lab
    │   └── invoke_agent Forensics Lab            nested agent
    │       ├── chat qwen3-8b-16k
    │       └── execute_tool run_assay
    └── execute_tool accuse
```

## Quick start

Every result in this repo was produced with a free local model, `qwen3:8b`
through [Ollama](https://ollama.com). No API key or paid account is needed.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # paste your SENTRY_DSN (and SENTRY_ORG for trace links)

ollama pull qwen3:8b
# Ollama loads models with a 4,096-token window by default, and the model's
# thinking counts against it (check with `ollama ps`). The experiments here use
# a 16k copy of the model, which needs no server restart:
printf 'FROM qwen3:8b\nPARAMETER num_ctx 16384\n' > Modelfile.qwen3-16k
ollama create qwen3-8b-16k -f Modelfile.qwen3-16k

python -m gumshoe solve --provider ollama --model qwen3-8b-16k --seed 7 -v
```

No model or keys yet? `python -m gumshoe solve --provider oracle` runs a scripted
detective that already knows the answer. It checks the plumbing and sends
nothing to Sentry.

### Other backends

The backend layer also has paths for any OpenAI-compatible endpoint
(`--provider openai`) and for the Anthropic API (`--provider anthropic`, with
`ant auth login` or `ANTHROPIC_API_KEY`). Neither was used for the results
here. The `cache` and `cheap_lab` fixes only do anything on the Anthropic
backend; on Ollama they leave the run unchanged.

Why the window matters, as seen in the traces: FINDINGS.md, "The context
window shows up in the token counts".

## Commands

| Command | What it does |
|---|---|
| `solve --seed N` | Solve one case, narrated (`-v` shows the detective's own words) |
| `bench --cases 10 --start-seed 100` | Run a batch and tabulate outcome, tokens, cost, time |
| `case --seed N` | Print a case and its solution (spoilers) |

Common flags: `--provider anthropic|ollama|openai|oracle`, `--model`,
`--profile rookie|veteran`, `--fix NAME` / `--no-fix NAME`,
`--difficulty normal|hard|tie|tiebreak`, `--effort low|medium|high`.

## Rookie vs veteran: the experiment

The `rookie` profile is the agent as most first drafts are built. `veteran`
turns on seven fixes. Toggle any single one to measure it on its own
(`--profile rookie --fix cache`).

| Fix | Rookie behaviour | Veteran behaviour |
|---|---|---|
| `concise` | tools return raw dumps (estate inventories, full transcripts, an unfiltered keycard CSV) | only the facts |
| `schemas` | free-form string params, exact-match lookups, errors like `KeyError('Pike')` | `enum` + `strict` schemas, forgiving matching, errors that list valid values |
| `memo` | a repeated call runs again; a repeated `send_to_lab` spins up a whole new lab agent | answered from the detective's notebook |
| `cache` | no prompt caching | top-level `cache_control` (Anthropic backend only) |
| `cheap_lab` | the lab runs on the detective's model | the lab moves to a smaller model at low effort (Anthropic backend only) |
| `nudge` | if the detective stops talking without accusing, the case is lost | the Chief Inspector rings (up to twice) |
| `diligence` | the first accusation is final | the first accusation is pushed back if the weapon was never found or some alibis were never heard; insisting goes through |

Five more fixes came later, from reading the veteran's traces, so they aren't
part of the `veteran` profile (that keeps the earlier runs comparable). Turn
them on with `--fix`, for example `--profile veteran --fix casefile --fix matchtable`:

| Fix | Without | With |
|---|---|---|
| `crosscheck` | any accusation is accepted | the accusation is checked against what this run has established (lab results, questioned suspects); contradictions are sent back, up to three times |
| `raw_lab` | `send_to_lab` returns the lab agent's write-up | the write-up plus the lab bench's assay results, verbatim |
| `casefile` | the detective gathers evidence one tool call at a time | an `open_case_file` tool searches every room, reads every keycard log, records every suspect, and runs every forensic test, in code |
| `matchtable` | the case file lists the findings | it also lists which findings each suspect matches (needs `casefile`); it never names a culprit |
| `mustfile` | `accuse` works at any time | `accuse` is refused until the case file has been opened, at most twice (needs `casefile`) |
| `undecided` | the only way to close a case is `accuse` | `leave_open` closes it with two names, for evidence that fits both equally |

Every fix changes only how the facts are delivered, never the facts:
`crosscheck` only repeats evidence the detective already collected, and
`casefile` only gathers what the detective's own tools would find. A rookie
run and a veteran run of the same seed solve the same case.

## Results

[FINDINGS.md](FINDINGS.md) is the lab notebook: every run, its trace id, and
what the traces showed, in the order it happened. The batch numbers are in
`results/*.jsonl` (one line per case), and `scripts/chart.py` draws them:

![Rookie vs veteran on qwen3:8b, same 10 cases](assets/comparison-qwen3-8b.png)

Adding `crosscheck` and `raw_lab` to the veteran, on the same 10 cases: still
0 solved; the red herring was accused 5 times instead of 9, and the real
killer twice instead of never, at about twice the tokens and time. Why, case by
case, is in [FINDINGS.md](FINDINGS.md).

![Veteran vs veteran + crosscheck + raw_lab](assets/comparison-crosscheck.png)

Moving the evidence-gathering into code is what worked. With `casefile` the
veteran solved 2 of 10; with `casefile` and `matchtable`, 7 of 10, using fewer
tokens and less time than the plain veteran. Every run that opened the case
file solved its case and the three misses never opened it, so `mustfile` makes
opening it required: **10 of 10**, the red herring never accused.

What 10 of 10 means: in these cases exactly one suspect matches all three clues
and exactly one weapon has blood on it, so with `matchtable` the code has done
the deduction and the model only has to read it and act. With every fact but
no comparison, the same model solved 2 of 10.

![Veteran vs each later fix](assets/comparison-casefile.png)

Three scripts re-run these batches: `scripts/run_casefile.sh`,
`scripts/run_matchtable.sh` and `scripts/run_mustfile.sh` (about 4–5 minutes a
case on an M2 Pro).

## What's in the traces

Gumshoe instruments the agent by hand, with the same span shape for every
backend. The auto integrations are disabled so calls aren't counted twice.

* **`gen_ai.invoke_agent`** per agent run: system instructions, task, tool
  definitions, total tokens.
* **`gen_ai.chat`** per model call: request and response model, input and
  output messages (history trimmed to the briefing plus the last 8
  messages) including the model's reasoning, token usage including cache
  reads and writes, finish reason, effort.
* **`gen_ai.execute_tool`** per tool call: arguments, result, and
  `status=error` with `error.type` on failure. These fill the Tool Errors
  widget.
* **Conversations:** each case sets `gen_ai.conversation.id`, so it appears
  as one conversation titled by its briefing ("Case #0107: The Velvet
  Hour…").
* **Root span `gumshoe.case`**, for Explore queries:

| Attribute | Meaning |
|---|---|
| `gumshoe.outcome`, `gumshoe.case.solved` | the grade |
| `gumshoe.profile`, `gumshoe.fixes`, `gumshoe.model`, `gumshoe.lab_model` | the configuration |
| `gumshoe.culprit`, `gumshoe.accused`, `gumshoe.fooled_by_red_herring` | who did it, who got blamed |
| `gumshoe.tool_calls`, `gumshoe.tool_errors`, `gumshoe.duplicate_calls`, `gumshoe.lab_runs`, `gumshoe.pushbacks`, `gumshoe.suspects_interrogated` | how the investigation went |
| `gumshoe.total_input_tokens`, `gumshoe.total_cache_read_tokens`, `gumshoe.cost_usd_est` | what it cost (detective + lab) |

Tool spans also carry `gumshoe.tool.duplicate` and `gumshoe.tool.result_chars`.

Useful Explore queries (Spans):

* `span.op:gumshoe.case`, grouped by `gumshoe.profile`, `gumshoe.outcome`:
  accuracy per configuration.
* `span.op:gumshoe.case gumshoe.case.solved:false`: open a failed case and
  read its trace.
* `span.op:gen_ai.execute_tool gumshoe.tool.duplicate:true`, grouped by
  `gen_ai.tool.name`: wasted calls.
* `avg(gumshoe.total_input_tokens)` by `gumshoe.profile`: the token bill.

Every lost case is also sent as a Sentry **Issue**, fingerprinted by failure mode
(`named_culprit_never_accused`, `named_wrong_suspect_never_accused`, `fooled_by_red_herring`, `accused_without_questioning`,
`weapon_never_found`, …). The Issues stream counts each kind of mistake, and every
event links to its trace and carries the case context (who was accused, who did it,
which suspects were questioned, which items were found).

Sentry also gets metrics `gumshoe.case` (count), `gumshoe.case.tokens` and
`gumshoe.case.seconds`, tagged by profile, outcome and model.

## Privacy

Prompts and responses are recorded on spans (`data_collection` gen_ai
inputs and outputs). They hold only the generated story. `server_name` is
set to `gumshoe`, so your machine's hostname stays out of traces.

## Tests

```bash
pytest -q
```

The tests run offline. They check that every generated case is solvable both
ways, that the rookie tools behave as described, and that a run produces the
expected span tree and attributes, using a capturing transport in place of
Sentry.

## License

MIT. See [LICENSE](LICENSE).
