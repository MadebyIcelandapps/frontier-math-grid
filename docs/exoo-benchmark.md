# Exoo neighborhood benchmark — complete

**No 43-vertex witness was found in the exhaustive radius-two check.** This closes the bounded search independently of the volunteer submission ledger. It does not change any Ramsey bound.

| Check | Candidate cases | Valid 42-vertex cores | Outcome |
| --- | ---: | ---: | --- |
| Zero, one or two edge flips | 371,092 | 33 | None extend to 43 |
| Exactly three flips (separate side check) | 106,009,190 | 36 | All match known cores, up to relabeling and complement |

The radius-two survivors were the original graph, eight single flips, and 24 pairs. They matched 28 distinct representatives in [Brendan McKay’s catalogue of Ramsey graphs](https://users.cecs.anu.edu.au/~bdm/data/ramsey.html). The radius-three survivors matched 30 representatives modulo complement. These are counts of labeled flip cases, not discoveries of new graphs. [McKay and Radziszowski's paper](https://www.cs.rit.edu/~spr/PUBL/paper35.pdf#page=10) established that none of the known 42-vertex Ramsey cores extends to 43. The exactly-three check separately verifies catalogue membership and relies on that result for nonextension; it was not a set of extension-solver replays.

## Public result files vs. independent check

At baseline [`2e56d15`](https://github.com/MadebyIcelandapps/frontier-math-grid/commit/2e56d155c7a53672c92b348ad6cf93a834823f3c), this repo contained **11 of 1,450** submitted shards. The independent check scanned every five-set of the seed for minority edges. A changed five-set becomes monochromatic only when exactly its minority edges are toggled. That rules out every non-surviving case without running the extension solver. Then the existing worker replayed 23 shards (5,888 cases) covering all 33 survivors and all 11 submitted shards. It agreed on every survivor and found no extension. These independent checks are not new submitted shard files.

## Reproduce

Run from the repo root. Existing `grid.py` is unchanged.

```sh
python3 benchmark/recount.py
python3 benchmark/replay.py
c++ -O3 -std=c++17 benchmark/triples.cpp -o /tmp/fmgrid-triples
/tmp/fmgrid-triples < data/exoo42.g6 > /tmp/exoo-triples.csv
python3 benchmark/verify_catalogue.py /path/to/mckay-catalogue.g6 /tmp/exoo-triples.csv
```

The triple checker visits all unordered triples, prunes using one necessary five-set witness per flipped edge where one exists, and directly checks both colors for 5-cliques on the remaining 984 triples. The certificate verifier requires the original 328-record catalogue file (SHA-256 `067902e853d87b49bcef0d1d4c0e3bbadd238ee18bc65341b079a3ca4780eccb`), not a packed file or a derivative. All case indices use the original seed and lexicographic edge order. A negative catalogue row in a certificate indicates complementation before matching.
