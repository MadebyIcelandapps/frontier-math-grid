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


def sigma(n, p, v, f=1):
    """The order-p permutation symsearch uses: 0..f-1 fixed, f+b*p+t -> f+b*p+(t+1)%p."""
    if v < f:
        return v
    b, t = divmod(v - f, p)
    return f + b * p + (t + 1) % p


def is_invariant(adj, n, p, f=1):
    for u in range(n):
        for v in range(u + 1, n):
            su, sv = sigma(n, p, u, f), sigma(n, p, v, f)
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

    def selftest(self, n, p, k, seed=1, f=1):
        out = self.run_bin("--n", n, "--p", p, "--fixed", f, "--selftest", k, "--seed", seed).stdout
        return [json.loads(line) for line in out.splitlines()]

    def check_counts(self, n, p, k, f=1):
        for rec in self.selftest(n, p, k, f=f):
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=n)
            with self.subTest(n=n, p=p, f=f, g6=rec["graph6"][:12]):
                self.assertTrue(is_invariant(adj, n, p, f), "colouring not invariant under sigma")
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

    # ---- order-2 (involution) spaces, any number of fixed points ----

    def test_involution_counts_match_brute_force(self):
        self.check_counts(13, 2, 25, f=1)
        self.check_counts(15, 2, 25, f=3)
        self.check_counts(15, 2, 10, f=5)
        self.check_counts(17, 3, 10, f=2)   # odd p with several fixed points, including fixed-fixed edges
        self.check_counts(43, 2, 2, f=1)
        self.check_counts(43, 2, 2, f=3)

    def test_involution_variable_counts_follow_burnside(self):
        # Edge orbits of an involution = (all edges + edges it fixes) / 2; it fixes the C(f,2) edges
        # between fixed points and the m edges inside its 2-cycles.
        for f in (1, 3, 5, 7):
            m = (43 - f) // 2
            expect = (43 * 42 // 2 + f * (f - 1) // 2 + m) // 2
            with self.subTest(f=f):
                self.assertEqual(self.selftest(43, 2, 1, f=f)[0]["vars"], expect)
        self.assertEqual(expect, 471)  # sanity on the formula itself for f=7: (903 + 21 + 18) / 2

    def test_involution_screen_estimate_scales_by_orbit_size(self):
        # Orbits of an involution have 1 or 2 edges; the estimate is orbit size * per-edge change.
        n, f = 15, 3
        out = self.run_bin("--n", n, "--p", 2, "--fixed", f, "--seed", 4, "--selftest", 3, "--selftest-screen").stdout
        recs = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(len(recs), 3)
        sizes = set()
        for rec in recs:
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=n)
            for o in rec["orbits"]:
                u, v = o["edge"]
                size = len({frozenset((u, v)), frozenset((sigma(n, 2, u, f), sigma(n, 2, v, f)))})
                sizes.add(size)
                with self.subTest(edge=(u, v)):
                    flipped = list(adj)
                    flipped[u] ^= 1 << v
                    flipped[v] ^= 1 << u
                    self.assertEqual(o["est"], size * (mono_k5_through(flipped, u, v) - mono_k5_through(adj, u, v)))
        self.assertEqual(sizes, {1, 2})

    def test_involution_search_finds_verified_zero_at_order_22(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_bin("--n", 22, "--p", 2, "--fixed", 2, "--seed", 5, "--steps", 3000, "--forever", "--screen", 4,
                         "--max-runs", 3, "--candidate-threshold", 0, "--out", d, "--threads-note", "t")
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
        self.assertGreaterEqual(len(cands), 1)
        for rec in cands:
            self.assertEqual(rec["fixed"], 2)
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=22)
            self.assertTrue(is_invariant(adj, 22, 2, 2))
            self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), 0)

    def test_known_two_conflict_graphs_lie_in_the_one_fixed_point_involution_space(self):
        # Positive control for the order-2, f=1 search: relabel exoo-red so its involution becomes
        # symsearch's sigma (fixed point -> 0, each 2-cycle -> 1+2b, 2+2b); it must be invariant.
        import automorphisms
        import compare_known
        g = compare_known.control([(0, 3), (9, 12), (18, 20), (26, 29), (35, 37)])
        inv = next(p for p in automorphisms.automorphisms(g) if automorphisms.perm_order(p) == 2)
        fixed = [v for v in range(43) if inv[v] == v]
        pairs = sorted({tuple(sorted((v, inv[v]))) for v in range(43) if inv[v] != v})
        self.assertEqual((len(fixed), len(pairs)), (1, 21))
        new = {fixed[0]: 0}
        for b, (x, y) in enumerate(pairs):
            new[x], new[y] = 1 + 2 * b, 2 + 2 * b
        adj = [0] * 43
        for u in range(43):
            for v in range(43):
                if (g[u] >> v) & 1:
                    adj[new[u]] |= 1 << new[v]
        self.assertTrue(is_invariant(adj, 43, 2, 1))
        self.assertFalse(is_invariant(g, 43, 2, 1))  # the check is not vacuous on the original labels

    # ---- exhaustive extension: every choice of the (fixed point, block) orbits, rest kept ----

    def exoo_red_sigma_layout(self):
        import automorphisms
        import compare_known
        import involution_starts
        g = compare_known.control([(0, 3), (9, 12), (18, 20), (26, 29), (35, 37)])
        inv = next(p for p in automorphisms.automorphisms(g) if automorphisms.perm_order(p) == 2)
        return involution_starts.to_sigma_layout(g, inv)

    def write_lines(self, d, lines):
        path = Path(d, "in.g6")
        path.write_text("".join(x + "\n" for x in lines))
        return path

    def test_extend_enumerates_every_choice_with_exact_counts(self):
        rec = self.selftest(13, 2, 1, seed=9, f=1)[0]
        base = verify_seeds.decode_graph6(rec["graph6"], expected_n=13)
        with tempfile.TemporaryDirectory() as d:
            src = self.write_lines(d, [rec["graph6"]])
            self.run_bin("--n", 13, "--p", 2, "--fixed", 1, "--extend-file", src, "--extend-all",
                         "--candidate-threshold", 10**6, "--out", d)
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
            stats = [json.loads(x) for x in Path(d, "stats.jsonl").read_text().splitlines()]
        self.assertEqual(len({c["graph6"] for c in cands}), 2 ** 6)
        for c in cands:
            adj = verify_seeds.decode_graph6(c["graph6"], expected_n=13)
            with self.subTest(g6=c["graph6"]):
                self.assertTrue(is_invariant(adj, 13, 2, 1))
                self.assertEqual([a & ~1 for a in adj[1:]], [a & ~1 for a in base[1:]])  # only vertex 0 changes
                self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), c["best_bad"])
        self.assertEqual(stats[-1]["extend_inputs"], 1)
        self.assertEqual(stats[-1]["extend_choices"], 2 ** 6)
        self.assertEqual(stats[-1]["best_bad_overall"], min(c["best_bad"] for c in cands))

    def test_extend_refinds_the_known_two_conflict_graph(self):
        # Positive control: exoo-red in sigma layout is one of the 2^21 extensions of its own 42-point
        # part, so the exhaustive pass must report a verified colouring with at most 2 conflicts.
        adj = self.exoo_red_sigma_layout()
        start = list(adj)
        for v in range(1, 43):  # wipe vertex 0's edges so the search has to find them itself
            start[0] &= ~(1 << v)
            start[v] &= ~1
        with tempfile.TemporaryDirectory() as d:
            src = self.write_lines(d, [verify_seeds.encode_graph6(start)])
            self.run_bin("--n", 43, "--p", 2, "--fixed", 1, "--extend-file", src, "--candidate-threshold", 2, "--out", d)
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
            stats = [json.loads(x) for x in Path(d, "stats.jsonl").read_text().splitlines()]
        self.assertEqual(stats[-1]["extend_choices"], 2 ** 21)
        self.assertLessEqual(stats[-1]["best_bad_overall"], 2)
        self.assertGreaterEqual(len(cands), 1)
        for c in cands:
            got = verify_seeds.decode_graph6(c["graph6"], expected_n=43)
            self.assertEqual(sum(verify_seeds.count_mono_k5(got)), c["best_bad"])
            self.assertLessEqual(c["best_bad"], 2)

    def test_extend_rejects_input_without_the_symmetry(self):
        import compare_known
        g = compare_known.control([(0, 3), (9, 12), (18, 20), (26, 29), (35, 37)])  # original labels
        with tempfile.TemporaryDirectory() as d:
            src = self.write_lines(d, [verify_seeds.encode_graph6(g)])
            r = self.run_bin("--n", 43, "--p", 2, "--fixed", 1, "--extend-file", src, "--out", d, check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not invariant", r.stderr)

    def wiped_exoo_start(self, d):
        adj = self.exoo_red_sigma_layout()
        for v in range(1, 43):
            adj[0] &= ~(1 << v)
            adj[v] &= ~1
        return self.write_lines(d, [verify_seeds.encode_graph6(adj)])

    def start_run(self, *extra, runs=2, threshold=10**6):
        with tempfile.TemporaryDirectory() as d:
            src = self.wiped_exoo_start(d)
            self.run_bin("--n", 43, "--p", 2, "--fixed", 1, "--start-file", src, "--screen", 4, "--seed", 1,
                         "--forever", "--max-runs", runs, "--candidate-threshold", threshold, "--out", d, *extra)
            cands = [json.loads(x) for x in Path(d, "candidates.jsonl").read_text().splitlines()]
            stats = [json.loads(x) for x in Path(d, "stats.jsonl").read_text().splitlines()]
        self.assertEqual(stats[-1]["runs_completed"], runs)
        for c in cands:
            got = verify_seeds.decode_graph6(c["graph6"], expected_n=43)
            with self.subTest(seed=c["seed"]):
                self.assertTrue(is_invariant(got, 43, 2, 1))
                self.assertEqual(sum(verify_seeds.count_mono_k5(got)), c["best_bad"])
                self.assertEqual(c["start_index"], 0)
        return cands, stats

    def test_start_file_runs_start_from_the_file_and_report_exact_counts(self):
        cands, _ = self.start_run("--steps", 200)
        self.assertEqual(len(cands), 2)

    def test_start_exact_completes_the_new_point_optimally_before_the_search(self):
        # --start-exact: after loading (and --start-kick K random flips of the other orbits), the
        # (fixed point, block) orbits are set to their exact best choice. From exoo-red's 42-point
        # part with no kick, that is a 2-conflict colouring at step 0.
        cands, stats = self.start_run("--steps", 50, "--start-exact", threshold=2)
        self.assertLessEqual(stats[-1]["best_bad_overall"], 2)
        self.assertEqual(len(cands), 2)
        self.assertEqual({c["best_at"] for c in cands}, {0})
        # With a kick the 42-point part changes, so runs differ (looked at after 1 step: given 50 steps
        # the search walks back to the known graph); counts must still be exact (start_run).
        cands, _ = self.start_run("--steps", 1, "--start-exact", "--start-kick", 6, runs=3)
        self.assertEqual(len({c["graph6"] for c in cands}), 3)

    def test_start_file_rejects_input_without_the_symmetry(self):
        import compare_known
        g = compare_known.control([(0, 3), (9, 12), (18, 20), (26, 29), (35, 37)])
        with tempfile.TemporaryDirectory() as d:
            src = self.write_lines(d, [verify_seeds.encode_graph6(g)])
            r = self.run_bin("--n", 43, "--p", 2, "--fixed", 1, "--start-file", src, "--steps", 10,
                             "--out", d, check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not invariant", r.stderr)

    def test_involution_starts_from_the_42_point_seed_file(self):
        import involution_starts
        rows = involution_starts.starts(ROOT / "data" / "r55_42some.g6")
        self.assertEqual(len(rows), 116)  # 116 of the 328 have a fixed-point-free involution
        for idx, g6 in rows[:3]:
            adj = verify_seeds.decode_graph6(g6, expected_n=43)
            self.assertTrue(is_invariant(adj, 43, 2, 1))
            self.assertEqual(adj[0], 0)  # the new point starts with no red edges
            src = verify_seeds.decode_graph6(
                Path(ROOT, "data", "r55_42some.g6").read_text().split()[idx], expected_n=42)
            self.assertEqual(sorted(bin(a).count("1") for a in adj[1:]), sorted(bin(a).count("1") for a in src))
            self.assertEqual(sum(verify_seeds.count_mono_k5([a >> 1 for a in adj[1:]])), 0)

    def test_rejects_impossible_orbit_structure(self):
        r = self.run_bin("--n", 44, "--p", 7, "--selftest", 1, check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("1 + p*m", r.stderr)
        r = self.run_bin("--n", 43, "--p", 4, "--selftest", 1, check=False)
        self.assertEqual(r.returncode, 2)
        r = self.run_bin("--n", 43, "--p", 2, "--fixed", 2, "--selftest", 1, check=False)  # 41 not even
        self.assertEqual(r.returncode, 2)
        self.assertIn("f + p*m", r.stderr)


if __name__ == "__main__":
    unittest.main()
