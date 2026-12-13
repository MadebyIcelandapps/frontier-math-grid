import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pilot"))
sys.path.insert(0, str(ROOT / "tests"))

import verify_seeds  # noqa: E402
from test_search2 import find_cxx_compiler  # noqa: E402


def sigma(n, p, v):
    """The order-p permutation symsearch uses: 0 fixed, 1+b*p+t -> 1+b*p+(t+1)%p."""
    if v == 0:
        return 0
    b, t = divmod(v - 1, p)
    return 1 + b * p + (t + 1) % p


def is_invariant(adj, n, p):
    for u in range(n):
        for v in range(u + 1, n):
            su, sv = sigma(n, p, u), sigma(n, p, v)
            if bool((adj[u] >> v) & 1) != bool((adj[su] >> sv) & 1):
                return False
    return True


def mono_k5_through(adj, u, v):
    """Monochromatic K5s that contain edge uv, by brute force over the other 3 vertices."""
    import itertools
    n = len(adj)
    col = (adj[u] >> v) & 1
    same = lambda a, b: ((adj[a] >> b) & 1) == col  # noqa: E731
    rest = [w for w in range(n) if w not in (u, v) and same(u, w) and same(v, w)]
    return sum(1 for a, b, c in itertools.combinations(rest, 3) if same(a, b) and same(a, c) and same(b, c))


class SymSearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = find_cxx_compiler()
        if compiler is None:
            raise unittest.SkipTest("no C++ compiler found")
        cls._tmp = tempfile.TemporaryDirectory(prefix="fmgrid-test-sym-")
        cls.bin = Path(cls._tmp.name) / "symsearch"
        subprocess.run(
            compiler + ["-O3", "-std=c++17", "-Wall", "-Wextra", "-pedantic", "-Werror",
                        str(ROOT / "pilot" / "symsearch.cpp"), "-o", str(cls.bin)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_bin(self, *args, check=True):
        return subprocess.run([str(self.bin), *map(str, args)], check=check, capture_output=True, text=True,
                              timeout=120)

    def selftest(self, n, p, k, seed=1):
        out = self.run_bin("--n", n, "--p", p, "--selftest", k, "--seed", seed).stdout
        return [json.loads(line) for line in out.splitlines()]

    def check_counts(self, n, p, k):
        for rec in self.selftest(n, p, k):
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=n)
            with self.subTest(n=n, p=p, g6=rec["graph6"][:12]):
                self.assertTrue(is_invariant(adj, n, p), "colouring not invariant under sigma")
                red, blue = verify_seeds.count_mono_k5(adj)
                self.assertEqual(rec["count"], red + blue)

    def test_fast_count_matches_brute_force_small(self):
        self.check_counts(13, 3, 25)
        self.check_counts(15, 7, 25)
        self.check_counts(22, 3, 10)
        self.check_counts(29, 7, 5)

    def test_fast_count_matches_brute_force_order_43(self):
        self.check_counts(43, 7, 2)
        self.check_counts(43, 3, 2)

    def test_variable_counts_at_43(self):
        self.assertEqual(self.selftest(43, 7, 1)[0]["vars"], 129)
        self.assertEqual(self.selftest(43, 3, 1)[0]["vars"], 301)

    def test_search_finds_verified_zero_at_order_22(self):
        # R(5,5) > 42, so K22 has 2-colourings with no monochromatic K5; the search must find one,
        # and the brute-force counter must agree it has 0.
        with tempfile.TemporaryDirectory() as d:
            self.run_bin("--n", 22, "--p", 3, "--seed", 11, "--steps", 2000, "--forever",
                         "--max-runs", 3, "--candidate-threshold", 0, "--out", d, "--threads-note", "t")
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
            stats = [json.loads(x) for x in Path(d, "stats.jsonl").read_text().splitlines()]
        self.assertGreaterEqual(len(cands), 1)
        for rec in cands:
            self.assertEqual(rec["best_bad"], 0)
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=22)
            self.assertTrue(is_invariant(adj, 22, 3))
            self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), 0)
        self.assertEqual(stats[-1]["runs_completed"], 3)
        self.assertEqual(stats[-1]["best_bad_overall"], 0)
        self.assertEqual(sum(stats[-1]["run_best_hist"]), 3)

    def test_screened_search_finds_verified_zero_and_reports_exact_counts(self):
        # --screen K ranks moves by a cheap estimate and counts only the top K exactly; whatever it
        # reports must still be the exact count (checked by brute force), and it must still solve K22.
        with tempfile.TemporaryDirectory() as d:
            self.run_bin("--n", 22, "--p", 3, "--seed", 11, "--steps", 2000, "--forever", "--screen", 4,
                         "--max-runs", 3, "--candidate-threshold", 0, "--out", d, "--threads-note", "t")
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
        self.assertGreaterEqual(len(cands), 1)
        for rec in cands:
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=22)
            self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), 0)
        with tempfile.TemporaryDirectory() as d:  # non-zero results at 43 must also be exact
            self.run_bin("--n", 43, "--p", 7, "--seed", 3, "--steps", 300, "--forever", "--screen", 6,
                         "--max-runs", 2, "--candidate-threshold", 100000, "--out", d)
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
        self.assertEqual(len(cands), 2)
        for rec in cands:
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=43)
            self.assertTrue(is_invariant(adj, 43, 7))
            self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), rec["best_bad"])

    def test_max_seconds_stops_inside_a_long_run(self):
        # One run of 10^9 exact steps would take hours; --max-seconds 1 must still stop it quickly
        # and still record the best graph found so far.
        import time
        with tempfile.TemporaryDirectory() as d:
            t = time.monotonic()
            self.run_bin("--n", 43, "--p", 7, "--steps", 10**9, "--max-seconds", 1,
                         "--candidate-threshold", 100000, "--out", d)
            elapsed = time.monotonic() - t
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
            stats = [json.loads(x) for x in Path(d, "stats.jsonl").read_text().splitlines()]
        self.assertLess(elapsed, 10)
        self.assertEqual(len(cands), 1)
        self.assertEqual(stats[-1]["stop_reason"], "time")
        adj = verify_seeds.decode_graph6(cands[0]["graph6"], expected_n=43)
        self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), cands[0]["best_bad"])

    def test_screen_estimate_is_exact_per_edge(self):
        # The estimate for an orbit is p * (mono K5s through its first edge after the flip - before).
        # Checked against brute force on the flipped and unflipped graphs' per-edge K5 counts.
        out = self.run_bin("--n", 15, "--p", 7, "--seed", 2, "--selftest", 3, "--selftest-screen").stdout
        recs = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(len(recs), 3)
        for rec in recs:
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=15)
            for o in rec["orbits"]:
                u, v = o["edge"]
                with self.subTest(edge=(u, v)):
                    before = mono_k5_through(adj, u, v)
                    flipped = list(adj)
                    flipped[u] ^= 1 << v
                    flipped[v] ^= 1 << u
                    after = mono_k5_through(flipped, u, v)
                    self.assertEqual(o["est"], 7 * (after - before))

    def test_output_is_valid_json_with_awkward_strings(self):
        # graph6 can contain a backslash (chr 92); notes can contain quotes. Every line must parse.
        recs = self.selftest(43, 7, 40, seed=5)
        self.assertTrue(any("\\" in r["graph6"] for r in recs), "no backslash seen; test is not exercising escaping")
        note = 'a "q" \\ b'
        with tempfile.TemporaryDirectory() as d:
            self.run_bin("--n", 13, "--p", 3, "--steps", 50, "--candidate-threshold", 1000,
                         "--out", d, "--threads-note", note)
            cand = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
            stats = [json.loads(x) for x in Path(d, "stats.jsonl").read_text().splitlines()]
        self.assertEqual(cand[0]["threads_note"], note)
        self.assertEqual(stats[-1]["threads_note"], note)
        adj = verify_seeds.decode_graph6(cand[0]["graph6"], expected_n=13)
        self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), cand[0]["best_bad"])

    def test_rejects_impossible_orbit_structure(self):
        r = self.run_bin("--n", 44, "--p", 7, "--selftest", 1, check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("1 + p*m", r.stderr)
        r = self.run_bin("--n", 43, "--p", 4, "--selftest", 1, check=False)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
