# Continuous R(5,5) order-43 search (`search2`)

`pilot/search2.cpp` upgrades the direct local search from `pilot/search.cpp` (which stays unchanged for old pilot reproduction). It adds:

- Multi-core seeding from `data/r55_42some.g6` (328 known 42-vertex R(5,5) graphs) and `data/exoo42.g6`, with optional color swap and random or greedy-best 43rd vertex extension chosen per run by seed.
- Tabu search with random tenure and aspiration when a move beats the best conflict count.
- Iterated local search kicks (2 to 8 edge flips or a full single-vertex edge-row reseed) when stuck on a plateau, plus restarts after repeated unproductive kicks.
- Single-threaded `--forever` loop mode that writes `stats.jsonl` every 60 seconds, writes `candidates.jsonl` for every graph with `best_bad <= 2`, and flushes cleanly on `SIGTERM`.

## 1. Verify seed inputs

From the repository root, check the SHA-256 and exact 5-set counts of all 328 graphs in `data/r55_42some.g6` plus `data/exoo42.g6`:

```sh
python3 pilot/verify_seeds.py --include-exoo
```

Every graph must have 42 vertices, zero red K5s, and zero blue K5s.

## 2. Build `search2`

Use `c++` or `zig c++` with C++17:

```sh
c++ -O3 -std=c++17 -Wall -Wextra -pedantic pilot/search2.cpp -o /tmp/fmgrid-search2
```

Or with Zig (including `~/opt/zig/zig` on servers without `g++`):

```sh
~/opt/zig/zig c++ -O3 -std=c++17 -Wall -Wextra -pedantic pilot/search2.cpp -o /tmp/fmgrid-search2
```

Quick 10-second sample run:

```sh
/tmp/fmgrid-search2 \
  --forever \
  --out /tmp/fmgrid-sample \
  --seed 1000 \
  --max-seconds 10 \
  --stats-interval 5 \
  --threads-note sample-10s
cat /tmp/fmgrid-sample/stats.jsonl
```

## 3. Launch workers and watcher

Run 2 to 4 single-threaded workers with disjoint seed ranges so they never repeat seeds. By default at order 43, `search2` loads both `data/r55_42some.g6` and `data/exoo42.g6` when run from the repo root (you can also pass `--core-file` explicitly).

```sh
OUT=/tmp/fmgrid-run
mkdir -p "$OUT"

/tmp/fmgrid-search2 --forever --out "$OUT" --seed 1000000 --threads-note worker-1 \
  --core-file data/r55_42some.g6 --core-file data/exoo42.g6 &
echo $! > "$OUT/worker-1.pid"

/tmp/fmgrid-search2 --forever --out "$OUT" --seed 2000000 --threads-note worker-2 \
  --core-file data/r55_42some.g6 --core-file data/exoo42.g6 &
echo $! > "$OUT/worker-2.pid"

/tmp/fmgrid-search2 --forever --out "$OUT" --seed 3000000 --threads-note worker-3 \
  --core-file data/r55_42some.g6 --core-file data/exoo42.g6 &
echo $! > "$OUT/worker-3.pid"
```

Start `pilot/watch.py` on the same directory to verify every candidate independently and alert on `ZERO`, `ONE`, or `NEW_TWO`:

```sh
python3 pilot/watch.py "$OUT" \
  --notify-cmd '/path/to/notify-head' &
echo $! > "$OUT/watch.pid"
```

When `--notify-cmd` is triggered, the watcher passes alert fields via environment variables (never interpolated into a shell string):

- `FMGRID_ALERT_ID`: numeric alert id
- `FMGRID_ALERT_CLASS`: `ZERO`, `ONE`, or `NEW_TWO`
- `FMGRID_ALERT_BAD`: exact monochromatic 5-set count
- `FMGRID_ALERT_JSON`: absolute path to `DIR/ALERT-<n>.json`
- `FMGRID_ALERT_TXT`: absolute path to `DIR/ALERT`
- `FMGRID_ALERT_GRAPH6`: candidate graph6 string

Watcher robustness:

- A malformed candidate line (broken JSON, bad graph6, missing field) never stops the watcher: it goes to `DIR/errors.jsonl` (`kind: bad_record`) and `DIR/ERROR`, and the first one (then every 1000th) calls `--notify-cmd` with `FMGRID_ALERT_CLASS=ERROR`, `FMGRID_ERROR_KIND`, `FMGRID_ERROR_COUNT`, `FMGRID_ERROR_TEXT`.
- A disagreement between the fast count and the full C(n,5) re-count (`kind: verifier_mismatch`) is a verifier bug: it is logged the same way and notifies on every occurrence.
- Any other error (for example disk full while writing an alert) stops the watcher without moving past the line, so a restart retries it.
- If `candidates.jsonl` is replaced, truncated or rewritten, the watcher notices (inode, size and a byte fingerprint before the offset) and starts again from the top. Lines split only on `\n`.
- Independent review of the verifier and watcher (2026-12-13): `docs/review-2026-12-13-watch-novelty.md`.
- `DIR/watch-state.json` keeps the read offset, so a restarted watcher never re-verifies or re-alerts old lines.
- `DIR/watch-heartbeat.json` is rewritten on every poll (pid, time, lines processed, counts by class, errors, alerts). A heartbeat older than a few poll intervals means the watcher is dead.
- `--compact-known` keeps `KNOWN_TWO` rows out of `verified.jsonl` (they are still counted in the heartbeat). Workers find the known 2-conflict graphs several times a second, so long runs should use it.

## 4. How novelty and controls work

`pilot/novelty.py` builds the known 2-conflict control set directly from `pilot/results.jsonl` and `pilot/control-matches.jsonl`:

1. Pairs each order-43 score-2 record in `pilot/results.jsonl` with its verified match (`exoo-red` or `molnar-blue`) in `pilot/control-matches.jsonl`.
2. Independently checks that each control has exactly 2 monochromatic 5-sets.
3. Computes the canonical form invariant under vertex relabeling and color swap (`min(canonical_graph6(G), canonical_graph6(complement(G)))`) using pure-Python color refinement and individualisation backtracking.
4. Verifies all matched copies of each control produce one identical canonical key.

Every candidate in `candidates.jsonl` is checked independently of the C++ incremental counter and classified as:

- `ZERO`: 0 conflicts (verified R(5,5) >= 44 claim, cross-checked by full C(43,5) scan). Alerts.
- `ONE`: 1 conflict (cross-checked by full C(43,5) scan). Alerts.
- `NEW_TWO`: 2 conflicts, canonical key does not match any known control (cross-checked by full C(43,5) scan before alerting). Alerts.
- `KNOWN_TWO`: 2 conflicts, isomorphic (up to relabeling and color swap) to a known control. Logged to `verified.jsonl`, does not alert.
- `OTHER`: 3 or more conflicts. Logged to `verified.jsonl`, does not alert.

## 5. Stop cleanly

Send `SIGTERM` to each worker and to `watch.py`:

```sh
kill -TERM $(cat "$OUT"/worker-*.pid "$OUT/watch.pid")
```

On `SIGTERM`, each `search2` process exits its step loop within 256 steps, writes its best candidate if `best_bad <= 2`, flushes a final `fmgrid-stats-v2` line with `"stop_reason":"sigterm"` to `DIR/stats.jsonl`, and exits 0.

## 5b. Keep runs alive across restarts (keeper)

Runs started from an agent's shell die when that session is torn down (this happened on 2026-12-13 around 22:55 UTC:
every worker stopped with no log line). `pilot/keeper.sh RUN_DIR JOBS_FILE` relaunches any run whose
`RUN_DIR/NAME/supervisor.pid` is not a live supervisor, detached and without holding its lock; it never kills.
`JOBS_FILE` has one `NAME COMMAND...` line per run; `touch RUN_DIR/NAME/STOPPED` drops a run. A systemd user
timer runs it every 5 minutes, so runs live in the timer's own process group, not in any agent session:

```ini
# ~/.config/systemd/user/fmg-keeper.service
[Service]
Type=oneshot
KillMode=process
ExecStart=%h/data/frontier-math-grid/run/keeper.sh %h/data/frontier-math-grid/run %h/data/frontier-math-grid/run/jobs.txt
# ~/.config/systemd/user/fmg-keeper.timer
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
```

`KillMode=process` matters: without it systemd would stop the launched runs when the one-shot pass ends.
Proof on 2026-12-13: supervisor PID 882497 (i2-hyb60) stopped with `kill -TERM` at 23:06:31 UTC; the timer
relaunched it at 23:11:36 UTC (`keeper.log`: "restart i2-hyb60 (old pid 882497 not running)") and it wrote new
stats at 23:12:38. Tests: `tests/test_keeper.py`.

## 6. Read stats and results

- `DIR/stats.jsonl`: one `fmgrid-stats-v2` JSON line per worker every ~60s and on exit (`runs_completed`, `total_steps`, `steps_per_sec`, `total_kicks`, `total_restarts`, `candidates_written`, `best_bad_overall`, `best_seed`, `stop_reason`).
- `DIR/candidates.jsonl`: every `fmgrid-direct-v2` graph with `best_bad <= 2` emitted by workers (up to `--max-cands-per-seed` distinct `bad == 2` graphs per seed, default 4; `bad <= 1` graphs are never capped).
- `DIR/verified.jsonl`: independent verification and classification for each candidate.
- `DIR/ALERT` and `DIR/ALERT-<n>.json`: written only on `ZERO`, `ONE`, or `NEW_TWO`, with exact counts and 5-set proof.

Quick inspection commands:

```sh
tail -n 10 "$OUT/stats.jsonl"
tail -n 10 "$OUT/verified.jsonl"
ls -la "$OUT"/ALERT* 2>/dev/null || echo "no alerts yet"
```

## 7. Run tests

```sh
python3 -m unittest discover -s tests
```

The C++ tests compile `pilot/search2.cpp` with `CXX` if set, or with the first compiler found among `c++`, `clang++`, `g++`, `zig c++` on `PATH`, `$HOME/opt/zig/zig c++`, or `/home/bifrost/opt/zig/zig c++` (skipping only if no compiler is installed).
