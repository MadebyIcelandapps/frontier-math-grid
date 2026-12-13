#!/usr/bin/env bash
# Runs pilot/satsym.py in rounds until it gives an answer. Usage: supervise-sat.sh NAME SECONDS_PER_ROUND [satsym args...]
# Installed as run/supervise-sat.sh and started by keeper.sh. Each round's JSON line goes to run/NAME/results.jsonl.
# SAT or UNSAT ends the run (writes run/NAME/STOPPED so keeper.sh does not relaunch it). UNKNOWN starts a new round.
# Alerts are sent by satsym.py itself and only for a checked n=43, k=5 answer (satsym.should_alert); this script
# never alerts, so control runs (e.g. n=17, k=4) can never ring anyone. Never kills anything but its own child.
set -u
NAME="$1"; ROUND="$2"; shift 2
R="$HOME/data/frontier-math-grid"; CODE="${FMGRID_CODE:-$R/code-current}"
OUT="$R/run/$NAME"; mkdir -p "$OUT"
echo $$ > "$OUT/supervisor.pid"
cpid=""; trap '[ -n "$cpid" ] && kill -TERM "$cpid" 2>/dev/null; exit 0' TERM INT
while :; do
  echo "[$(date -u +%FT%TZ)] round start ($ROUND s): $*" >> "$OUT/supervisor.log"
  ( cd "$CODE" && PYTHONPATH="$R/pylib" exec nice -n 19 python3 pilot/satsym.py --time-limit "$ROUND" \
      --out "$OUT/results.jsonl" --notify-cmd "$R/run/notify.sh" --run-name "$NAME" "$@" ) >>"$OUT/worker.log" 2>&1 &
  cpid=$!; echo "$cpid" > "$OUT/worker.pid"; wait "$cpid"; rc=$?; cpid=""
  status="$(tail -n 1 "$OUT/results.jsonl" 2>/dev/null | python3 -I -c 'import json,sys
try: print(json.loads(sys.stdin.read())["status"])
except Exception: print("NONE")')"
  echo "[$(date -u +%FT%TZ)] round end rc=$rc status=$status" >> "$OUT/supervisor.log"
  case "$status" in
    SAT|UNSAT) touch "$OUT/STOPPED"; exit 0 ;;
    UNKNOWN) ;;
    *) sleep 300 ;;  # error or no line: wait, do not spin
  esac
done
