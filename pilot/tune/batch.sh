#!/usr/bin/env bash
# Fixed-budget tuning batch: one nice-19 single-core search2 process per config, all in parallel.
# usage: BIN=/path/search2 OUT=/path/tune [INIT="--init core --core-file data/r55_42some.g6 --core-file data/exoo42.g6"] \
#        pilot/tune/batch.sh SECONDS NAME:ARGS ...      (run from the repo root)
# Every run writes its best graph (threshold 100000, 1 per seed); summarise with pilot/tune/summarise.py OUT/NAME ...
set -u; SEC="$1"; shift
: "${BIN:?set BIN}"; : "${OUT:?set OUT}"
INIT="${INIT:---init core --core-file data/r55_42some.g6 --core-file data/exoo42.g6}"
i=0
for spec in "$@"; do
  name="${spec%%:*}"; args="${spec#*:}"; out="$OUT/$name"; mkdir -p "$out"
  # shellcheck disable=SC2086
  nice -n 19 "$BIN" --forever $INIT --out "$out" --seed $((7000000000 + i*1000000)) \
      --max-seconds "$SEC" --stats-interval "$SEC" --candidate-threshold 100000 --max-cands-per-seed 1 \
      --threads-note "$name" $args >"$out/log" 2>&1 &
  i=$((i+1))
done
wait
