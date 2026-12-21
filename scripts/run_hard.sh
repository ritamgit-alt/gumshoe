#!/bin/zsh
# Hard cases: the final harness, unchanged, on "hard" cases (six suspects, and one innocent also lies), seeds it was never tuned on.
# One case per seed, appended to results/qwen3-16k-mustfile-hard.jsonl. Seeds already in
# that file are skipped, so it's safe to rerun after an interruption.
#   scripts/run_hard.sh            # seeds 300-309
#   scripts/run_hard.sh 305 309    # a range
cd "${0:A:h}/.."; export COLUMNS=110
OUT=results/qwen3-16k-mustfile-hard.jsonl
for seed in {${1:-300}..${2:-309}}; do
  if [[ -f $OUT ]] && grep -q "\"seed\": $seed," $OUT; then echo "=== seed $seed already done"; continue; fi
  echo "=== seed $seed start $(date +%T)"
  .venv/bin/python -m gumshoe bench --provider ollama --model qwen3-8b-16k --profile veteran --fix casefile --fix matchtable --fix mustfile \
    --cases 1 --start-seed $seed --difficulty hard --environment hard --out $OUT > runs/bench/seed${seed}_hard_mustfile.txt 2>&1
  echo "=== seed $seed exit $? $(date +%T)"
done
echo "=== done $(date +%T)"
