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


class OddOrderEncodingTest(unittest.TestCase):
    """sigma of prime order p > 2: F fixed points, then cycles (F+p*b, ..., F+p*b+p-1) rotated by one."""

    def test_orbit_count_is_burnside(self):
        # odd prime p: no edge is reversed, so orbits = (C(n,2) + (p-1) * C(F,2)) / p
        for n, f, p in ((43, 1, 3), (43, 1, 7), (43, 4, 3), (43, 8, 5), (13, 1, 3), (15, 1, 7), (17, 0, 17)):
            want = (n * (n - 1) // 2 + (p - 1) * f * (f - 1) // 2) // p
            self.assertEqual(satsym.Space(n, f, order=p).num_orbits, want, (n, f, p))
        self.assertEqual(satsym.Space(43, 1, order=3).num_orbits, 301)
        self.assertEqual(satsym.Space(43, 1, order=7).num_orbits, 129)

    def test_order2_is_unchanged(self):
        self.assertEqual(satsym.Space(43, 1, order=2).num_orbits, 462)
        self.assertEqual(satsym.Space(7, 1, order=2).sigma, satsym.Space(7, 1).sigma)

    def test_sigma_layout(self):
        self.assertEqual(satsym.Space(7, 1, order=3).sigma, [0, 2, 3, 1, 5, 6, 4])

    def test_bad_sizes_rejected(self):
        with self.assertRaises(ValueError):
            satsym.Space(43, 2, order=3)
        with self.assertRaises(ValueError):
            satsym.Space(43, 1, order=1)

    def test_weighted_falsified_clauses_equal_brute_force_count(self):
        rng = random.Random(11)
        for n, f, k, p in ((13, 1, 4, 3), (15, 1, 4, 7), (11, 2, 4, 3), (10, 0, 3, 5)):
            sp = satsym.Space(n, f, order=p)
            clauses = satsym.clauses(sp, k)
            for _ in range(5):
                val = [rng.random() < 0.5 for _ in range(sp.num_orbits)]
                adj = sp.to_adj(val)
                self.assertEqual(satsym.weighted_violations(clauses, val), mono_count(adj, n, k), (n, f, k, p))

    def test_to_adj_is_invariant(self):
        for n, f, p in ((13, 1, 3), (15, 1, 7)):
            sp = satsym.Space(n, f, order=p)
            adj = sp.to_adj([i % 3 == 0 for i in range(sp.num_orbits)])
            s = sp.sigma
            for u in range(n):
                for v in range(n):
                    if u != v:
                        self.assertEqual((adj[u] >> v) & 1, (adj[s[u]] >> s[v]) & 1, (n, f, p, u, v))
            self.assertEqual(sp.from_adj(adj), [i % 3 == 0 for i in range(sp.num_orbits)])


class AlertGuardTest(unittest.TestCase):
    """Only a checked 0-conflict answer for n=43, k=5 may reach the real alert path (it rings Helgi)."""
    GOOD = {"n": 43, "k": 5, "status": "SAT", "mono_count_check": 0}

    def test_only_real_r55_find_alerts(self):
        self.assertTrue(satsym.should_alert(dict(self.GOOD)))
        for change in ({"n": 17, "k": 4}, {"n": 42}, {"k": 4}, {"status": "UNSAT"}, {"status": "UNKNOWN"},
                       {"status": "SAT_BUT_CHECK_FAILED"}, {"mono_count_check": 1}, {"mono_count_check": None}):
            self.assertFalse(satsym.should_alert({**self.GOOD, **change}), change)

    def _run_alert(self, r):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            log = pathlib.Path(d) / "calls"
            fake = pathlib.Path(d) / "notify.sh"
            fake.write_text(f'#!/bin/sh\necho "$FMGRID_ALERT_CLASS $FMGRID_ALERT_BAD $FMGRID_RUN_NAME" >> {log}\n')
            fake.chmod(0o755)
            sent = satsym.send_alert(r, str(fake), run_name="t1", proof="p.jsonl")
            return sent, (log.read_text() if log.exists() else "")

    def test_send_alert_refuses_control_case(self):
        sent, calls = self._run_alert({"n": 17, "k": 4, "status": "SAT", "mono_count_check": 0})
        self.assertFalse(sent)
        self.assertEqual(calls, "")

    def test_send_alert_calls_notify_for_real_find(self):
        sent, calls = self._run_alert(dict(self.GOOD))
        self.assertTrue(sent)
        self.assertEqual(calls, "ZERO 0 t1\n")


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

    def test_odd_order_controls(self):
        # C5 is the only (3,3)-good 5-graph: it has a 5-cycle symmetry but none of order 3.
        self.assertEqual(satsym.solve(5, 0, 3, time_limit=60, order=5)["status"], "SAT")
        self.assertEqual(satsym.solve(5, 2, 3, time_limit=60, order=3)["status"], "UNSAT")
        # Paley(17) is the only (4,4)-good 17-graph; its automorphism group (order 136) has order 17
        # elements but none of order 3.
        r = satsym.solve(17, 0, 4, time_limit=60, order=17)
        self.assertEqual(r["status"], "SAT")
        self.assertEqual(mono_count(r["adj"], 17, 4), 0)
        self.assertEqual(r["order"], 17)
        for f in (2, 5):
            self.assertEqual(satsym.solve(17, f, 4, time_limit=60, order=3)["status"], "UNSAT", f)

    def test_cli_order_flag(self):
        import subprocess
        out = subprocess.run([sys.executable, str(ROOT / "pilot/satsym.py"), "--n", "17", "--fixed", "0", "--k", "4",
                              "--order", "17", "--time-limit", "60"],
                             env=dict(os.environ, PYTHONPATH=PYLIB), capture_output=True, text=True, timeout=120)
        self.assertIn('"status": "SAT"', out.stdout, out.stderr)
        self.assertIn('"order": 17', out.stdout)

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

    def test_cli_control_run_does_not_alert(self):
        # the exact case that sent the false alarm on 2026-12-13 23:34: n=17, k=4 SAT through the command line
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            log = pathlib.Path(d) / "calls"
            fake = pathlib.Path(d) / "notify.sh"
            fake.write_text(f"#!/bin/sh\necho called >> {log}\n")
            fake.chmod(0o755)
            out = subprocess.run([sys.executable, str(ROOT / "pilot/satsym.py"), "--n", "17", "--fixed", "1", "--k", "4",
                                  "--time-limit", "60", "--notify-cmd", str(fake)],
                                 env=dict(os.environ, PYTHONPATH=PYLIB), capture_output=True, text=True, timeout=120)
            self.assertIn('"status": "SAT"', out.stdout, out.stderr)
            self.assertFalse(log.exists(), "a control run must never call the alert command")

    def test_from_adj_rejects_non_invariant(self):
        sp = satsym.Space(7, 1)
        adj = [0] * 7
        adj[1] |= 1 << 3
        adj[3] |= 1 << 1  # (1,3) red but its image (2,4) not
        with self.assertRaises(ValueError):
            sp.from_adj(adj)


if __name__ == "__main__":
    unittest.main()
