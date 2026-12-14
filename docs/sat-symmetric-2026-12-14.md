# SAT over symmetric colourings of K_43 (2026-12-13/14)

`pilot/satsym.py` asks CaDiCaL (python-sat) whether a red/blue colouring of K_43 with no
monochromatic K_5 exists **among colourings fixed by one symmetry sigma** of order p with F fixed
points. UNSAT is a complete answer for that symmetric slice only; it says nothing about colourings
without that symmetry. SAT would be re-checked by counting all C(43,5) 5-sets directly before any alert
(`should_alert`: only n=43, k=5, status SAT, recount 0).

| run | order p | fixed F | variables (edge orbits) | started (UTC) | status |
|---|---|---|---|---|---|
| sat-f1 | 2 | 1 | 462 | 2026-12-13 23:36 | running (UNKNOWN so far) |
| sat-f3 | 2 | 3 | 463 | 2026-12-13 23:36 | running (UNKNOWN so far) |
| sat-o7f1 | 7 | 1 | 129 | 2026-12-14 17:23 | running |
| sat-o3f1 | 3 | 1 | 301 | 2026-12-14 17:23 | running |

Why order 3 and 7: the local search over these spaces (s3-order3, s7-order7) never got below 91 and
108 monochromatic 5-sets, which suggests no solution exists there; SAT can turn that into a proof
because the spaces are much smaller than the involution one.

Controls in `tests/test_satsym.py`: C5 (order 5 SAT, order 3 UNSAT), Paley(17) (order 17 SAT, order 3
UNSAT for F=2 and F=5), R(3,3) and R(4,4) for order 2.

Each run is a line in `run/jobs.txt`, restarted by `keeper.sh` (fmg-keeper.timer) if it dies;
`supervise-sat.sh` writes STOPPED when it gets SAT or UNSAT so it is not relaunched.
