#!/bin/zsh
# Ties: can the detective say "I can't tell"? Two cases per seed, run back to back:
#   tie       an innocent double matches the culprit on everything; right answer: leave_open
#   tiebreak  the same case with one clue changed; right answer: accuse the culprit
# Appended to results/qwen3-16k-ties.jsonl. Cases already in that file are skipped, so
# it's safe to rerun after an interruption.
#   scripts/run_ties.sh            # seeds 400-409, 20 runs
#   scripts/run_ties.sh 400 400    # one pair
cd "${0:A:h}/.."; export COLUMNS=110
OUT=results/qwen3-16k-ties.jsonl
for seed in {${1:-400}..${2:-409}}; do
  for kind in tie tiebreak; do
    if [[ -f $OUT ]] && grep -q "\"seed\": $seed, \"difficulty\": \"$kind\"," $OUT; then echo "=== seed $seed $kind already done"; continue; fi
    echo "=== seed $seed $kind start $(date +%T)"
    .venv/bin/python -m gumshoe bench --provider ollama --model qwen3-8b-16k --profile veteran --fix casefile --fix matchtable --fix mustfile --fix undecided \
      --cases 1 --start-seed $seed --difficulty $kind --environment ties --out $OUT > runs/bench/seed${seed}_${kind}.txt 2>&1
    echo "=== seed $seed $kind exit $? $(date +%T)"
  done
done
echo "=== done $(date +%T)"
