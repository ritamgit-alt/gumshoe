#!/bin/zsh
# Measure the `crosscheck` and `raw_lab` fixes: veteran + both on qwen3-8b-16k, one case
# per seed, appending to results/qwen3-16k-crosscheck.jsonl. Seeds already in
# that file are skipped, so it's safe to rerun after an interruption.
#   scripts/run_crosscheck.sh            # seeds 100-109
#   scripts/run_crosscheck.sh 105 109    # a range
cd "${0:A:h}/.."; export COLUMNS=110
OUT=results/qwen3-16k-crosscheck.jsonl
for seed in {${1:-100}..${2:-109}}; do
  if [[ -f $OUT ]] && grep -q "\"seed\": $seed," $OUT; then echo "=== seed $seed already done"; continue; fi
  echo "=== seed $seed start $(date +%T)"
  .venv/bin/python -m gumshoe bench --provider ollama --model qwen3-8b-16k --profile veteran --fix crosscheck --fix raw_lab \
    --cases 1 --start-seed $seed --environment bench --out $OUT > runs/bench/seed${seed}_veteran+crosscheck+raw_lab.txt 2>&1
  echo "=== seed $seed exit $? $(date +%T)"
done
echo "=== done $(date +%T)"
