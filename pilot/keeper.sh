#!/usr/bin/env bash
# Keeps long search runs alive across thread or session restarts. Run it every few minutes (a systemd user timer).
# Usage: keeper.sh RUN_DIR JOBS_FILE
# JOBS_FILE: one run per line, "NAME COMMAND...", COMMAND run from RUN_DIR (e.g. "w1 ./supervise.sh w1 1000000000 --steps 2000").
# A run counts as alive when RUN_DIR/NAME/supervisor.pid names a live process whose command line contains the
# command's script name (so a reused PID of another program counts as dead). Dead runs are relaunched detached
# (setsid, own session) and logged to RUN_DIR/keeper.log. RUN_DIR/NAME/STOPPED skips a run (how to drop one).
# It never kills anything.
set -u
RUN="$1"; JOBS="$2"
cd "$RUN" || exit 1
exec 9>"$RUN/.keeper.lock"; flock -n 9 || exit 0
log() { echo "[$(date -u +%FT%TZ)] $*" >> "$RUN/keeper.log"; }
while read -r name cmd; do
  case "$name" in ''|'#'*) continue ;; esac
  [ -e "$RUN/$name/STOPPED" ] && continue
  # the script is the first word that is not "env" or VAR=value (jobs lines may start with "env FMGRID_CODE=...")
  script=""; for w in $cmd; do case "$w" in env|*=*) ;; *) script="$(basename "$w")"; break ;; esac; done
  pid="$(cat "$RUN/$name/supervisor.pid" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -qF "$script"; then
    continue
  fi
  log "restart $name (old pid ${pid:-none} not running): $cmd"
  setsid nohup bash -c "exec $cmd" >/dev/null 2>&1 < /dev/null 9>&- &   # 9>&-: the run must not hold the keeper lock
done < "$JOBS"
exit 0
