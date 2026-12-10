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
#   run_zeyrek.py. It times the whole text in a new process, such as a JVM that
#   hasn't compiled its code yet. If it fails, run.sh shows its output and stops.
# * `.`: zeyrek from this checkout, which analyzes in Rust, with zeyrek-rs.
#   Building it needs Rust.
# * `python`: zeyrek from this checkout, analyzing in Python.
# * either of them followed by options of run_zeyrek.py, such as
#   `inner=. --inner-roots`.
# * anything else is a zeyrek requirement for pip, installed in an isolated
#   environment with uv: a version (`zeyrek==0.2.0`), a wheel, or a branch
#   (`git+https://github.com/obulat/zeyrek@some-branch`).
#
# By default, it compares the latest zeyrek on PyPI and this checkout, in Python
# and in Rust.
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
  set -- "zeyrek-$latest=zeyrek==$latest" "zeyrek-checkout-python=python" \
    "zeyrek-checkout=."
fi

# uv doesn't notice when zeyrek-rs's Rust sources change, so `.` builds it again at
# the start of each run.
for system in "$@"; do
  spec=${system#*=}
  if [ "${spec%% *}" = . ]; then
    uv sync --quiet --reinstall-package zeyrek-rs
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
    # The options after `.` or `python`, for run_zeyrek.py.
    options=()
    case $spec in
      .\ * | python\ *)
        read -ra options <<< "${spec#* }"
        spec=${spec%% *} ;;
    esac
    case $spec in
      run:*)
        # The command's own output, such as a build's, is kept in a log, and shown
        # only if it fails.
        log=$out/$name.log
        if ! ${spec#run:} "$out/sentences.txt" "$out/$name.jsonl" > "$log" 2>&1; then
          cat "$log" >&2
          echo "$name failed on $dataset; its output is in $log" >&2
          exit 1
        fi
        grep "words in" "$log" >&2 || true ;;
      .)
        uv run --quiet python benchmarks/run_zeyrek.py --passes "$PASSES" ${options[@]+"${options[@]}"} "$out/sentences.txt" "$out/$name.jsonl" ;;
      python)
        ZEYREK_PURE_PYTHON=1 uv run --quiet \
          python benchmarks/run_zeyrek.py --passes "$PASSES" ${options[@]+"${options[@]}"} "$out/sentences.txt" "$out/$name.jsonl" ;;
      *)
        uv run --quiet --isolated --no-project --with "$spec" \
          python benchmarks/run_zeyrek.py --passes "$PASSES" "$out/sentences.txt" "$out/$name.jsonl" ;;
    esac
    predictions+=("$name=$out/$name.jsonl")
  done
  python3 benchmarks/score.py "$dataset" "${predictions[@]}" | tee -a "$results"
done
echo "Wrote $results"
