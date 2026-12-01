#!/usr/bin/env bash
# Runs analyzers on the annotated corpora and writes a table that compares them
# to benchmarks/out/results.md.
#
#   benchmarks/fetch_data.sh
#   benchmarks/run.sh [NAME=SYSTEM ...]
#
# A SYSTEM is one of:
#
# * `zemberek`: Zemberek 0.17.1, built and run in Docker from benchmarks/zemberek.
# * `.`: zeyrek from this checkout.
# * anything else is a zeyrek requirement for pip, installed in an isolated
#   environment with uv: a version (`zeyrek==0.2.0`), a wheel, or a branch
#   (`git+https://github.com/obulat/zeyrek@some-branch`).
#
# By default, it compares the latest zeyrek on PyPI, this checkout and Zemberek.
# Set DATASETS to choose the corpora, and LIMIT to read only the first sentences
# of each.
set -euo pipefail

cd "$(dirname "$0")/.."
DATASETS=${DATASETS:-"trmor2016 trmor2006 trmor2018 ud-boun ud-imst"}
if [ $# -eq 0 ]; then
  latest=$(curl -s https://pypi.org/pypi/zeyrek/json | python3 -c 'import json, sys; print(json.load(sys.stdin)["info"]["version"])')
  set -- "zeyrek-$latest=zeyrek==$latest" "zeyrek-checkout=." "zemberek=zemberek"
fi

for system in "$@"; do
  if [ "${system#*=}" = zemberek ]; then
    docker build --quiet --tag zeyrek-zemberek benchmarks/zemberek > /dev/null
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
      zemberek)
        docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/$out:/work" \
          zeyrek-zemberek sentences.txt "$name.jsonl" 2>&1 | grep "words in" ;;
      .)
        uv run --quiet python benchmarks/run_zeyrek.py "$out/sentences.txt" "$out/$name.jsonl" ;;
      *)
        uv run --quiet --isolated --no-project --with "$spec" \
          python benchmarks/run_zeyrek.py "$out/sentences.txt" "$out/$name.jsonl" ;;
    esac
    predictions+=("$name=$out/$name.jsonl")
  done
  python3 benchmarks/score.py "$dataset" "${predictions[@]}" | tee -a "$results"
done
echo "Wrote $results"
