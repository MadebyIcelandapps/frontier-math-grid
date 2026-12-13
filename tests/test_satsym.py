"""pilot/satsym.py: SAT encoding of 2-colourings fixed by an involution (F fixed points, pairs after them),
with no monochromatic K_k. Checked against known Ramsey values and an independent brute-force count."""
import itertools
import os
import pathlib
import random
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pilot"))
PYLIB = os.environ.get("FMGRID_PYLIB", str(pathlib.Path.home() / "data/frontier-math-grid/pylib"))
if os.path.isdir(PYLIB):
    sys.path.insert(0, PYLIB)

import satsym  # noqa: E402

try:
    import pysat  # noqa: F401
    HAVE_PYSAT = True
except ImportError:
    HAVE_PYSAT = False


def mono_count(adj, n, k):
    """Independent brute force: number of k-sets whose edges all have one colour."""
    c = 0
    for s in itertools.combinations(range(n), k):
        cols = {(adj[u] >> v) & 1 for u, v in itertools.combinations(s, 2)}
        c += len(cols) == 1
    return c


class EncodingTest(unittest.TestCase):
    def test_orbit_count_is_burnside(self):
        for n, f in ((43, 1), (13, 3), (9, 1), (10, 0)):
            m = (n - f) // 2
            want = (n * (n - 1) // 2 + f * (f - 1) // 2 + m) // 2
            self.assertEqual(satsym.Space(n, f).num_orbits, want, (n, f))
        self.assertEqual(satsym.Space(43, 1).num_orbits, 462)

    def test_sigma_layout(self):
        sp = satsym.Space(7, 1)
        self.assertEqual(sp.sigma, [0, 2, 1, 4, 3, 6, 5])
        self.assertEqual(sp.orbit[1][2], sp.orbit[2][1])
        self.assertEqual(sp.orbit[1][3], sp.orbit[2][4])  # (1,3) -> (2,4)
        self.assertNotEqual(sp.orbit[1][3], sp.orbit[1][4])

    def test_weighted_falsified_clauses_equal_brute_force_count(self):
        rng = random.Random(7)
        for n, f, k in ((13, 1, 4), (11, 3, 4), (12, 0, 3), (9, 1, 5)):
            sp = satsym.Space(n, f)
            clauses = satsym.clauses(sp, k)
            for _ in range(5):
                val = [rng.random() < 0.5 for _ in range(sp.num_orbits)]
                adj = sp.to_adj(val)
                self.assertEqual(satsym.weighted_violations(clauses, val), mono_count(adj, n, k), (n, f, k))

    def test_to_adj_is_invariant(self):
        sp = satsym.Space(13, 1)
        adj = sp.to_adj([i % 3 == 0 for i in range(sp.num_orbits)])
        s = sp.sigma
        for u in range(13):
            for v in range(13):
                if u != v:
                    self.assertEqual((adj[u] >> v) & 1, (adj[s[u]] >> s[v]) & 1)


@unittest.skipUnless(HAVE_PYSAT, f"python-sat not installed (looked in {PYLIB})")
class SolveTest(unittest.TestCase):
    def check(self, n, f, k):
        r = satsym.solve(n, f, k, time_limit=60)
        if r["status"] == "SAT":
            self.assertEqual(mono_count(r["adj"], n, k), 0, "a SAT answer must verify by brute force")
        return r["status"]

    def test_r33(self):  # R(3,3) = 6
        self.assertEqual(self.check(5, 1, 3), "SAT")
        for f in (0, 2):
            self.assertEqual(self.check(6, f, 3), "UNSAT")

    def test_r44(self):  # R(4,4) = 18; Paley(17) is fixed by x -> -x (one fixed point)
        self.assertEqual(self.check(17, 1, 4), "SAT")
        self.assertEqual(self.check(18, 4, 4), "UNSAT")  # ~3 s; F=2 takes ~14 s, F=0 minutes (used below)

    def test_time_limit_is_honoured(self):
        # n=18, F=0, k=4 is UNSAT but takes CaDiCaL minutes; a 2 s limit must give UNKNOWN quickly
        t0 = time.time()
        r = satsym.solve(18, 0, 4, time_limit=2)
        self.assertEqual(r["status"], "UNKNOWN")
        self.assertLess(time.time() - t0, 20)

    def test_phases_from_graph_are_accepted(self):
        sp = satsym.Space(17, 1)
        r0 = satsym.solve(17, 1, 4, time_limit=60)
        r = satsym.solve(17, 1, 4, time_limit=60, phases=sp.from_adj(r0["adj"]))
        self.assertEqual(r["status"], "SAT")
        self.assertEqual(mono_count(r["adj"], 17, 4), 0)

    def test_from_adj_rejects_non_invariant(self):
        sp = satsym.Space(7, 1)
        adj = [0] * 7
        adj[1] |= 1 << 3
        adj[3] |= 1 << 1  # (1,3) red but its image (2,4) not
        with self.assertRaises(ValueError):
            sp.from_adj(adj)


if __name__ == "__main__":
    unittest.main()
