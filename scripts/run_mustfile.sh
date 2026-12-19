#!/bin/zsh
# Measure `mustfile` (case file required before accuse): veteran + casefile + matchtable + mustfile on qwen3-8b-16k, one case
# per seed, appending to results/qwen3-16k-mustfile.jsonl. Seeds already in
# that file are skipped, so it's safe to rerun after an interruption.
#   scripts/run_mustfile.sh            # seeds 100-109
#   scripts/run_mustfile.sh 105 109    # a range
cd "${0:A:h}/.."; export COLUMNS=110
OUT=results/qwen3-16k-mustfile.jsonl
for seed in {${1:-100}..${2:-109}}; do
  if [[ -f $OUT ]] && grep -q "\"seed\": $seed," $OUT; then echo "=== seed $seed already done"; continue; fi
  echo "=== seed $seed start $(date +%T)"
  .venv/bin/python -m gumshoe bench --provider ollama --model qwen3-8b-16k --profile veteran --fix casefile --fix matchtable --fix mustfile \
    --cases 1 --start-seed $seed --environment bench --out $OUT > runs/bench/seed${seed}_veteran+casefile+matchtable+mustfile.txt 2>&1
  echo "=== seed $seed exit $? $(date +%T)"
done
echo "=== done $(date +%T)"
