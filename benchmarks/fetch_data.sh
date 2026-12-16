#!/usr/bin/env bash
# Downloads the annotated corpora into benchmarks/data, at the commits that
# benchmarks/corpora copies. correct_corpora.py writes benchmarks/corpora from them
# and the corrections; the benchmarks read benchmarks/corpora and don't need this.
#
# * TrMor (MIT license): https://github.com/ai-ku/TrMor2018
# * UD Turkish BOUN (CC BY-SA 4.0) and IMST (CC BY-NC-SA 4.0):
#   https://universaldependencies.org
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

fetch() {
  local name=$1 url=$2 commit=$3
  if [ ! -d "data/$name/.git" ]; then
    git clone --quiet "$url" "data/$name"
  fi
  git -C "data/$name" fetch --quiet origin "$commit" 2>/dev/null || git -C "data/$name" fetch --quiet origin
  git -C "data/$name" checkout --quiet "$commit"
  echo "$name: $(git -C "data/$name" log -1 --format='%h %ad' --date=short)"
}

fetch TrMor2018 https://github.com/ai-ku/TrMor2018.git 481721b4aed8af6ea895d42f97bba46d559ec1dd
fetch UD_Turkish-BOUN https://github.com/UniversalDependencies/UD_Turkish-BOUN.git 09521f40c90904df85524b8e0b43afba6e4c7823
fetch UD_Turkish-IMST https://github.com/UniversalDependencies/UD_Turkish-IMST.git 2301d245401cc5f90ee5491c9396ba6e451a146a
