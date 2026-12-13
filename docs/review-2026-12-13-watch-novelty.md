# Independent Code Review: frontier-math-grid (`9eb7298`)

Scope: `pilot/novelty.py`, `pilot/watch.py`, `pilot/verify_seeds.py`, `tests/test_novelty.py`, `tests/test_watch.py`, `tests/test_verify_seeds.py`.
Line numbers below refer to commit `9eb7298` before the fixes applied in this worktree.

## Summary of the 5 Checks

1. **graph6 decode/encode**: Bit order, length validation, ASCII range `[63, 126]`, and zero-padding checks in `verify_seeds.py` (`decode_graph6`, `encode_graph6`) and `novelty.py` (`_code_to_graph6`) are right for valid `1 <= n <= 62` graphs (including `n = 42` and `n = 43`). Only minor input-validation gaps exist (see low findings).
2. **Exact K5 count**: `verify_seeds.py:count_k5`, `novelty.py:enumerate_k5`, and `novelty.py:brute_force_count_mono_k5` are mathematically exact on simple loop-free undirected graphs. Every sorted 5-clique `(i, j, k, l, m)` is counted once, `complement()` is exact on valid bitmasks, and `brute_force_count_mono_k5` checks all 10 pairs of every 5-subset directly without using `complement()`.
3. **Canonical form in `novelty.py`**: Two non-isomorphic (mod complement) graphs **cannot** get the same canonical key, so a real find cannot be hidden as a false `KNOWN_TWO`. `canonical_labeling` always returns `best_code = _certificate(adj, best_order)` for a permutation `best_order` of `range(n)`, and `_code_to_graph6` is injective. Therefore `canonical_key_mod_complement(G)` is always a valid graph6 string of a graph isomorphic to `G` or `complement(G)`. The refinement, prefix-free `cur_invs` pruning, automorphism recording, `_backjump_level` path guard, and stabilizer orbit closure are also isomorphism-invariant.
4. **`watch.py` tailing, restart, and truncation**: Real bugs found. Lines (including a `ZERO` find) can be silently skipped on file rotation, mid-batch replacement, truncation to empty + restart, in-place truncation + larger rewrite, bare `\r` in JSON, or an `OSError`/`RuntimeError` during alert handling. Fixed in `pilot/watch.py` with unit tests in `tests/test_watch.py`.
5. **Weak tests**: Several test gaps and one inaccurate test fixture (`other_graph` actually has 12 monochromatic K5s, not 6) are listed below.

## Findings

### High

1. **File replacement (inode change) while running or mid-batch silently skips lines**
   - Location: `pilot/watch.py:117`, `pilot/watch.py:300-310`
   - What is wrong: `_poll_once()` never checks `st_ino`, only `size < self.offset`. If `candidates.jsonl` is replaced (for example via `os.replace` or unlink + create) with a new file of size `>= self.offset`, bytes `0..offset-1` of the new file are skipped (and if `size == offset`, the whole file is skipped). Worse, `_save_state()` calls `self._candidates_ino()` (re-statting the path) instead of saving the inode of the file actually read. If replacement happens mid-batch while processing inode A, `_save_state()` writes inode B paired with inode A's offset, so even a restart skips the start of inode B.
   - Concrete failing input: Process 1 line (~70 bytes) from `candidates.jsonl` (inode A). Atomically replace `candidates.jsonl` with a 2-line file (~140 bytes, inode B) whose line 1 is a `ZERO` graph. Next `poll_once()` seeks to byte 70 of inode B and skips the `ZERO` graph.
   - Status: Fixed in `pilot/watch.py`; regression tests added (`test_file_replacement_with_larger_size_does_not_skip_lines`, `test_mid_batch_rotation_does_not_skip_new_file`).

2. **Truncation to empty (or to a partial line) does not persist reset across restart**
   - Location: `pilot/watch.py:303-307`, `pilot/watch.py:312-313`
   - What is wrong: When `size < self.offset`, `_poll_once()` resets `self.offset = 0` and `self.line_no = 0` in memory, then returns `0` without calling `_save_state()` if `size == 0` or `last_nl == -1`. On restart, `_load_state()` sees the same inode and reloads the stale nonzero `offset` from `watch-state.json`.
   - Concrete failing input: Process 1 line (70 bytes). Truncate `candidates.jsonl` to 0 bytes and run `poll_once()` (returns 0, leaves `offset: 70` on disk). Write 2 lines (140 bytes) starting with a `ZERO` graph and restart `Watcher`. `poll_once()` seeks to byte 70 and skips the `ZERO` graph.
   - Status: Fixed in `pilot/watch.py`; regression test added (`test_truncation_to_empty_persists_reset_across_restart`).

3. **In-place truncation followed by a rewrite of `>= offset` bytes (same inode) skips lines**
   - Location: `pilot/watch.py:105`, `pilot/watch.py:302-307`
   - What is wrong: Neither `_load_state()` nor `_poll_once()` checks that the bytes before `self.offset` still match. If `candidates.jsonl` is truncated in place and rewritten with at least `offset` bytes between polls (or while stopped), `st_ino` matches and `size >= self.offset`, so the watcher seeks to `self.offset` and drops the rewritten prefix. Also, `_load_state()` checks `st.get("candidates_ino") == self._candidates_ino()`, which is `True` when both are `None`.
   - Concrete failing input: Process 1 line (70 bytes). Reopen `candidates.jsonl` with `"w"` (keeping the same inode) and write 2 lines (140 bytes) starting with a `ZERO` graph. Next `poll_once()` seeks to byte 70 and misses line 1.
   - Status: Fixed in `pilot/watch.py` by tracking `head_hex` and `tail_hex` (up to 64 bytes at file start and before `offset`) and checking them on the open fd; regression test added (`test_inplace_truncation_and_larger_rewrite_same_inode_detected`).

4. **Broad `except Exception` swallows `OSError` and `RuntimeError` and still advances `offset`**
   - Location: `pilot/watch.py:320-327`
   - What is wrong: `_poll_once()` catches all `Exception` around `self.process_line(s)` and then unconditionally advances `self.offset` and saves state. If writing `ALERT-N.json` fails with `OSError` (for example disk full) or if the brute-force cross-check raises `RuntimeError`, the error is folded into `errors.jsonl` (with no alert notification if `stats["errors"] >= 1` already) and the watcher skips past that candidate permanently.
   - Concrete failing input: A `NEW_TWO` candidate where `brute_force_count_mono_k5` disagrees with `enumerate_mono_k5` (raising `RuntimeError`), or a transient `OSError` when writing `ALERT-1.json`. `self.offset` advances past the record so a retry never re-reads it.
   - Status: Fixed in `pilot/watch.py` by catching only malformed-record errors `(ValueError, TypeError, KeyError)` and checking `isinstance(rec, dict)` in `process_line`; regression test added (`test_verifier_runtime_error_not_swallowed_and_does_not_advance_offset`).

### Medium

5. **`complete.splitlines(keepends=True)` splits on bare `\r` inside a `\n`-delimited JSON line**
   - Location: `pilot/watch.py:316`
   - What is wrong: `bytes.splitlines(keepends=True)` splits on `\r` (`0x0d`) as well as `\n`. Under RFC 8259, `\r` is valid JSON whitespace. A valid single-line JSON record containing `\r` is broken into two fragments, producing two `JSONDecodeError` entries and dropping the candidate. A corrupt line with `\r` also shifts `line_no` for all later lines.
   - Concrete failing input: `b'{"seed":"7",\r"best_bad":0,"graph6":"I_B~~rw}?"}\n'` (valid 10-vertex `ZERO` candidate). `splitlines` splits after `\r`, logging two errors and emitting no alert.
   - Status: Fixed in `pilot/watch.py` by iterating `io.BytesIO(complete)` (splits strictly on `b"\n"`); regression test added (`test_bare_cr_inside_json_record_not_split`).

6. **Crash between `_emit_alert` and `_save_state` double-alerts `ZERO` and duplicates `verified.jsonl` rows**
   - Location: `pilot/watch.py:156`, `pilot/watch.py:263`, `pilot/watch.py:289`, `pilot/watch.py:326-327`
   - What is wrong: `_emit_alert()` writes `ALERT-N.json`, appends `ALERT`, and calls `notify_cmd` before `verified.jsonl` is written and before `_save_state()` advances `offset`. If the process dies (for example SIGKILL) between `_emit_alert` and `_save_state`, restarting re-reads that line. `ONE` and `NEW_TWO` are deduplicated by `alerted_keys` (though `verified.jsonl` and `stats` still double-count), while `ZERO` bypasses `alerted_keys` (`cls != "ZERO"`) and emits a second `ALERT-(N+1).json` and notification for the exact same line. Left unchanged so distinct `ZERO` records continue to alert loudly, but worth noting.

7. **Weak or inaccurate unit tests**
   - `tests/test_novelty.py:108-109, 152-156` and `tests/test_watch.py:52-57, 118, 265`: `other_graph` is `K_6` on vertices `0..5` plus 4 isolated vertices `6..9`. That graph has 6 red K5s AND 6 blue K5s (`{v, 6, 7, 8, 9}` for each `v in 0..5`), so `total_bad` is **12**, not 6. The tests pass `claimed_bad=6` / `best_bad=6`, so `count_matches_claim` is silently `False`, and `test_novelty.py:156` only checks `total_bad >= 3`.
   - `tests/test_novelty.py:91-101`: `test_one_flipped_edge_not_known` asserts `res["classification"] != "KNOWN_TWO"`, which passes trivially when flipping `(0, 1)` raises `total_bad` above 2 (`OTHER`). Only the direct `flipped_key not in self.controls` check tests canonical separation.
   - `tests/test_novelty.py:192-204`: `test_backjump_guard_rejects_mismatched_automorphism` only unit-tests `_backjump_level` on a 4-item list instead of exercising `canonical_labeling` across permutations of graphs with nontrivial automorphisms.
   - `tests/test_verify_seeds.py:52-95`: Never tests `decode_graph6`/`encode_graph6` boundary orders (`n = 0, 1, 62, 63`), `m % 6` remainder classes other than `n = 10` (`rem = 3`), `>>graph6<<` header handling, out-of-range characters, wrong lengths, a planted blue K5 in `verify_seed_file`, or a K5 on the top 5 vertices `{n-5..n-1}` (which would catch an off-by-one in `range(n - 4)`).
   - `tests/test_watch.py`: Had no tests for file rotation, truncation, in-place rewrite, mid-batch rotation, bare `\r`, or non-input exceptions (`RuntimeError`/`OSError`). Added in this worktree.

### Low

8. **`encode_graph6` does not validate symmetry, loop-freeness, or bit range**
   - Location: `pilot/verify_seeds.py:52-71`
   - What is wrong: `encode_graph6` reads only the lower triangle (`adj[j] >> i` for `i < j`), while `count_k5` and `brute_force_count_mono_k5` read only the upper triangle (`adj[i] >> j` for `j > i`). A hand-built asymmetric `adj` (for example `adj = [2, 0]`) encodes as an empty graph while `count_k5` reads its upper-triangle edges. Does not affect graphs returned by `decode_graph6`.

9. **Minor API and CLI edge cases in `novelty.py`**
   - `pilot/novelty.py:402`: `analyze_candidate` returns `"graph6": graph6.strip()`. `decode_graph6` accepts `bytes`, but passing `bytes` to `analyze_candidate` puts `bytes` in the returned dict, which fails `json.dumps`.
   - `pilot/novelty.py:462-468`: `main()` detects JSONL lines via `s.startswith("{")`. Since `ord("{") - 63 == 60`, a 60-vertex `.g6` record would go to `json.loads` (harmless while `main()` hardcodes `expected_n=43`). Also, unlike `verify_seeds.py:123`, `main()` does not skip a standalone `>>graph6<<` header line in a `.g6` file.
   - `pilot/novelty.py:318-319`: `load_controls` silently overwrites `by_run[key]` if `results.jsonl` has duplicate `(n, init, perturb, seed)` rows.

## Test Execution

Not run. Per the job instructions ("You cannot run commands, so do not try: reason the code through carefully instead"), `python3 -m unittest discover -s tests` was not executed in this environment. Please run `python3 -m unittest discover -s tests` locally to verify the new tests in `tests/test_watch.py` and the full suite.
