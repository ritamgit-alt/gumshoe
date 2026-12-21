#!/bin/zsh
# Held-out test: the final harness (veteran + casefile + matchtable + mustfile), unchanged, on seeds it was never tuned on.
# One case per seed, appended to results/qwen3-16k-mustfile-heldout.jsonl. Seeds already in
# that file are skipped, so it's safe to rerun after an interruption.
#   scripts/run_heldout.sh            # seeds 200-209
#   scripts/run_heldout.sh 205 209    # a range
cd "${0:A:h}/.."; export COLUMNS=110
OUT=results/qwen3-16k-mustfile-heldout.jsonl
for seed in {${1:-200}..${2:-209}}; do
  if [[ -f $OUT ]] && grep -q "\"seed\": $seed," $OUT; then echo "=== seed $seed already done"; continue; fi
  echo "=== seed $seed start $(date +%T)"
  .venv/bin/python -m gumshoe bench --provider ollama --model qwen3-8b-16k --profile veteran --fix casefile --fix matchtable --fix mustfile \
    --cases 1 --start-seed $seed --environment heldout --out $OUT > runs/bench/seed${seed}_heldout_mustfile.txt 2>&1
  echo "=== seed $seed exit $? $(date +%T)"
done
echo "=== done $(date +%T)"
