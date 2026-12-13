# Lower-symmetry search at order 43 (2026-12-13)

The tuning round (`docs/tuning-2026-12-13.md`) showed that every 2-conflict result of the main search is one of the two known graphs (exoo-red, molnar-blue), and that no circulant colouring of K43 works (best 43 conflicts). This round searches a different space: colourings of K43 that are fixed by a symmetry of order 3 or 7.

## Why this space is new territory

`pilot/automorphisms.py` lists every symmetry of a graph. Both known 2-conflict graphs (and their complements) have exactly 2 symmetries: the identity and one of order 2. So neither can be fixed by a symmetry of order 3 or 7, and **any 0, 1 or 2-conflict colouring found in these spaces is automatically a new graph**. Checks: the plain circulant on 43 points has 86 symmetries (orders 1, 2, 43), as it should. Tests: `tests/test_automorphisms.py`.

## The search (`pilot/symsearch.cpp`)

A symmetry of prime order p with one fixed point splits the other 42 vertices into 42/p cycles (43 = 1 + 7·6 = 1 + 3·14). Every edge orbit is one yes/no choice: 129 choices for p = 7, 301 for p = 3 (instead of 903 edges). The count of one-colour 5-cliques is exact (each vertex in an orbit lies in the same number of them). Search: tabu over orbit flips, kicks on plateaus, restarts.

`--screen K` ranks every move by a cheap per-edge estimate and counts only the best K exactly. Reported counts are always exact. At p = 7 this runs about 36,000 steps/s against about 2,300 for exact counting of every move (16 times faster).

## Controls

| case | known answer | result |
|---|---|---|
| 22 points, 3-fold | perfect colourings exist | found in every test run (`tests/test_symsearch.py`) |
| 37 points, 3-fold | Paley graph P37 is perfect and has this symmetry (checked: 0 conflicts, multipliers 10 and 26 are squares mod 37) | from scratch in 3 minutes: 36 perfect colourings with default settings and `--screen 4`, 24 to 30 with other settings, 1 with exact counting. Two re-checked by brute force: 0 and 0 |
| 41 points, 5-fold | none known. Paley P41 has 410 conflicts; the 16 circulants fixed by the order-5 multiplier have 164 or more | best 15 conflicts (2.5 minute runs) |

The 37-point control shows the search reliably finds perfect colourings in a symmetric space when they exist, at a size close to 43.

## Results at 43 points (no find)

| space | budget | best |
|---|---|---|
| 7-fold, exact counting | 10 min | 98 |
| 7-fold, `--screen 4` | 1 min, 22 runs | 91 |
| 3-fold, exact counting | 13 min | 120 |
| 3-fold, `--screen 4` | 1 min, 17 runs | 114 |

The best colourings with these symmetries are far from 2 conflicts (best seen: 91), unlike the 37-point case where the same search reaches 0 within seconds. That is evidence (not proof) that no 43-point colouring with an order-7 or order-3 symmetry of this type comes close to working.

## Live workers

Two more workers run next to the three `search2` workers, each with its own `watch.py` (alerts on 0, 1 or new 2-conflict graphs, every candidate recounted independently):

```sh
cd ~/data/frontier-math-grid/run
setsid nohup ./supervise-sym.sh s7-order7 7000000000 --n 43 --p 7 --screen 4 &
setsid nohup ./supervise-sym.sh s3-order3 8000000000 --n 43 --p 3 --screen 4 &
```

`supervise-sym.sh` is `supervise.sh` with the binary changed to `bin/symsearch-<commit>` and `--candidate-threshold 2`; workers run at nice 19.

## Reproduce

```sh
~/opt/zig/zig c++ -O3 -std=c++17 -Wall -Wextra -pedantic pilot/symsearch.cpp -o /tmp/fmgrid-symsearch
mkdir -p /tmp/c37 && /tmp/fmgrid-symsearch --n 37 --p 3 --screen 4 --forever --max-seconds 180 --candidate-threshold 0 --out /tmp/c37
python3 pilot/automorphisms.py
/home/bifrost/bin/slot test -- python3 -m unittest tests.test_symsearch tests.test_automorphisms -v
```
