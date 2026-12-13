# Direct 43-vertex search — local pilot

This is an offline heuristic, not an exhaustive cataloguing campaign or a call for volunteers. It can flip any edge of the candidate graph, including old core edges. A zero-conflict graph at order 43 would imply `R(5,5) ≥ 44`, once independently verified; a run that does not reach zero proves no absence.

For each step, pick a random monochromatic five-set and choose the edge flip that makes the fewest total conflicts, with random tie-breaking and a fixed chance of a random flip. Seeds and step budgets define reproducible work units. `pilot/verify.py` independently checks the emitted graph by directly counting every five-set, without using the worker’s incremental scoring.

## First 40 runs

| Initialization | Order | Runs | Valid | Fewest monochromatic five-sets |
| --- | ---: | ---: | ---: | ---: |
| Exoo core, six edges disturbed | 42 | 8 | 8 | 0 |
| Random | 42 | 8 | 0 | 129 |
| Exoo core plus random vertex | 43 | 8 | 0 | 2 |
| Exoo core, 12 disturbed edges, plus random vertex | 43 | 8 | 0 | 2 |
| Random | 43 | 8 | 0 | 200 |

All 16 Exoo-seeded order-43 runs reduced their starting scores to two and then stayed at that best score; both perturb levels reached the same floor. Among the score-two outputs, degree multisets give at least two distinct candidates even after allowing vertex relabeling and color swap. This is not a count of isomorphism classes or evidence of a new Ramsey bound. Recovering from perturbations is a smoke test: the random starts did not rediscover a valid order-42 graph, and there is no claim that recovery uncovered any new core.

**Decision:** don't scale this worker out yet. Before a volunteer round, compare a more diverse set of 42-vertex starting structures and test a search move that can escape this two-conflict plateau. Keep the same verifier and fixed-budget comparisons.

## Reproduce

From the repo root, using GCC or Clang with C++17 plus Python 3:

```sh
c++ -O3 -std=c++17 -Wall -Wextra -pedantic pilot/search.cpp -o /tmp/fmgrid-pilot
python3 pilot/batch.py /tmp/fmgrid-pilot > /tmp/fmgrid-results.jsonl
cmp pilot/results.jsonl /tmp/fmgrid-results.jsonl
python3 pilot/verify.py /tmp/fmgrid-results.jsonl
```

To run just one work unit:

```sh
/tmp/fmgrid-pilot 43 1 100000 3 12 data/exoo42.g6 > /tmp/fmgrid-one.jsonl
python3 pilot/verify.py /tmp/fmgrid-one.jsonl
```

The arguments are order, RNG seed, step budget, random-move percentage, number of core edges to toggle for initialization, and optionally the 42-vertex seed file. Without the file use perturbation zero. The experimental JSON lines are separate from the original result schema and do not belong under `results/`.
