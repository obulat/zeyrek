#!/usr/bin/env bash
# Runs analyzers on the annotated corpora and writes a table that compares them
# to benchmarks/out/results.md.
#
#   benchmarks/fetch_data.sh
#   benchmarks/run.sh [NAME=SYSTEM ...]
#
# A SYSTEM is one of:
#
# * `run:COMMAND`: any other analyzer, such as Zemberek. COMMAND is run with the
#   sentences file and the output file, and writes the output in the format of
#   run_zeyrek.py.
# * `.`: zeyrek from this checkout, in pure Python.
# * `fast`: zeyrek from this checkout with `zeyrek[fast]`, whose search and
#   disambiguator are in Rust. Building it needs Rust, and it gets its own
#   environment in benchmarks/out/.venv-fast.
# * anything else is a zeyrek requirement for pip, installed in an isolated
#   environment with uv: a version (`zeyrek==0.2.0`), a wheel, or a branch
#   (`git+https://github.com/obulat/zeyrek@some-branch`).
#
# By default, it compares the latest zeyrek on PyPI and this checkout with and
# without `zeyrek[fast]`.
# Set DATASETS to choose the corpora, and LIMIT to read only the first sentences
# of each. Each system analyzes each corpus PASSES times (2 by default), with a new
# analyzer each pass: the first pass is what one run gets, and the last shows the
# speed once a JVM has compiled its code. `run:` commands get PASSES too.
set -euo pipefail

cd "$(dirname "$0")/.."
DATASETS=${DATASETS:-"trmor2016 trmor2006 trmor2018 ud-boun ud-imst"}
export PASSES=${PASSES:-2}
if [ $# -eq 0 ]; then
  latest=$(curl -s https://pypi.org/pypi/zeyrek/json | python3 -c 'import json, sys; print(json.load(sys.stdin)["info"]["version"])')
  set -- "zeyrek-$latest=zeyrek==$latest" "zeyrek-checkout=." \
    "zeyrek-checkout-fast=fast"
fi

# uv doesn't notice when zeyrek-core's Rust sources change, so `fast` builds it again
# at the start of each run.
fast_env=benchmarks/out/.venv-fast
for system in "$@"; do
  if [ "${system#*=}" = fast ]; then
    UV_PROJECT_ENVIRONMENT=$fast_env uv sync --quiet --extra fast --reinstall-package zeyrek-core
    break
  fi
done

results=benchmarks/out/results.md
mkdir -p benchmarks/out
: > "$results"
for dataset in $DATASETS; do
  out=benchmarks/out/$dataset
  mkdir -p "$out"
  python3 benchmarks/datasets.py "$dataset" "$out/sentences.txt" ${LIMIT:+--limit "$LIMIT"}
  predictions=()
  for system in "$@"; do
    name=${system%%=*}
    spec=${system#*=}
    case $spec in
      run:*)
        ${spec#run:} "$out/sentences.txt" "$out/$name.jsonl" 2>&1 | grep "words in" ;;
      .)
        uv run --quiet python benchmarks/run_zeyrek.py --passes "$PASSES" "$out/sentences.txt" "$out/$name.jsonl" ;;
      fast)
        UV_PROJECT_ENVIRONMENT=$fast_env uv run --quiet --no-sync \
          python benchmarks/run_zeyrek.py --passes "$PASSES" "$out/sentences.txt" "$out/$name.jsonl" ;;
      *)
        uv run --quiet --isolated --no-project --with "$spec" \
          python benchmarks/run_zeyrek.py --passes "$PASSES" "$out/sentences.txt" "$out/$name.jsonl" ;;
    esac
    predictions+=("$name=$out/$name.jsonl")
  done
  python3 benchmarks/score.py "$dataset" "${predictions[@]}" | tee -a "$results"
done
echo "Wrote $results"
