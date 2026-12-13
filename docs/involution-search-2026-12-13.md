# Order-2 (involution) search at order 43 (2026-12-13)

Follows `docs/symmetric-search-2026-12-13.md` (order 3 and 7: best 91 conflicts, stopped). Both known
2-conflict graphs (exoo-red, molnar-blue) have exactly one non-trivial symmetry, an involution with
**1 fixed point** and 21 swapped pairs. So this space contains them, unlike the order-3 and order-7 spaces.

## Changes to `pilot/symsearch.cpp`

- `--p 2` and `--fixed F`: any prime order p and any number F of fixed points (n = F + p*m). At n=43,
  p=2, F=1 there are 462 edge orbits instead of 903 edges (Burnside: (903 + C(F,2) + m) / 2).
- `--extend-file FILE`: exact mode. For each sigma-invariant input, all 2^(F*m) choices of the
  (fixed point, pair) orbits are counted, the rest kept. 2^21 = 2,097,152 choices take about 1 second.
- `--start-file FILE [--start-kick K] [--start-exact]`: tabu runs start from a file graph (seed mod
  lines), optionally flip K random other orbits, then set the new point's 21 orbits to their exact best.
- `pilot/involution_starts.py`: relabels each 42-point seed graph that has a fixed-point-free
  involution into symsearch's layout and adds a new fixed vertex 0.

## Results

| experiment | budget | result |
|---|---|---|
| random starts, F = 1, 3, 5 (`--screen 4` or 8, or exact) | 3 min each | best 112 (F=1), 115, 121; exact counting 131. Random starts cannot even reach the known graphs, which lie in the F=1 space |
| which of the 328 seed graphs (`data/r55_42some.g6`) have a symmetry | 1 s | 212 have none, **116** have exactly one: an involution with no fixed point |
| exact pass: every symmetric way to add a 43rd point to the 116 | 243,269,632 colourings, 98 s | **best 9** (no 0, 1 or 2). Per-graph minimum ranges 9 to 51. This is complete, not a sample |
| same, on `data/exoo42.g6` | 2,097,152, 1 s | best 38 (so it is not the 42-point part of exoo-red) |
| hybrid: start from the 116, kick K, exact completion, tabu 20,000 steps | 3 min per K | K=0: 100/100 runs reach 2; K=8: 96/101; K=30: 85/101 |
| novelty of all 281 hybrid hits (101 distinct labelled graphs) | `pilot/novelty.py` | **all KNOWN_TWO** (isomorphic to exoo-red or molnar-blue, up to complement) |

Reading: in the involution space, the neighbourhood of the 116 symmetric 42-point graphs drains into the
two known 2-conflict graphs almost every time. No new graph so far. The hybrid is the first method here
that lands on the known graphs nearly every run, so it now runs live with large kicks, to look further away.

## Live worker

```sh
cd ~/data/frontier-math-grid/run
FMGRID_SYM_BIN=$HOME/data/frontier-math-grid/bin/symsearch-<commit> setsid nohup ./supervise-sym.sh i2-hybrid 9000000000 \
  --n 43 --p 2 --fixed 1 --start-file x2-invext/starts.g6 --start-exact --start-kick 30 --screen 4 --steps 20000 &
```

Its `watch.py` alerts only on 0, 1 or a 2-conflict graph that is not isomorphic to a known control.

## Tests

`/home/bifrost/bin/slot test -- python3 -m unittest tests.test_symsearch -v` (21 tests): counts
against brute force for p=2 with F=1,3,5 and p=3 with F=2; Burnside orbit counts; the screen estimate
scales by orbit size (1 or 2); search finds verified zeros at 22 points; exoo-red, relabelled, is
invariant in the F=1 space; the exact pass enumerates all 64 choices at 13 points with brute-force
counts and refinds exoo-red's 2 from its wiped 42-point part; start files must be invariant; exact
completion gives 2 at step 0 from exoo-red's 42-point part. Mutation checks: old one-fixed-point
weighting, dropping the blue half of the exact count, and disabling the kick each make tests fail.
