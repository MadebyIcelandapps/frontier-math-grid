import importlib.util
import json
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
PILOT_DIR = ROOT / "pilot"
if str(PILOT_DIR) not in sys.path:
    sys.path.insert(0, str(PILOT_DIR))

spec_vs = importlib.util.spec_from_file_location(
    "pilot_verify_seeds", PILOT_DIR / "verify_seeds.py"
)
verify_seeds = importlib.util.module_from_spec(spec_vs)
spec_vs.loader.exec_module(verify_seeds)

spec_nov = importlib.util.spec_from_file_location(
    "pilot_novelty", PILOT_DIR / "novelty.py"
)
novelty = importlib.util.module_from_spec(spec_nov)
spec_nov.loader.exec_module(novelty)


def from_edges(n, edges):
    adj = [0] * n
    for u, v in edges:
        adj[u] |= 1 << v
        adj[v] |= 1 << u
    return adj


def k5_5_graph():
    """10-vertex complete bipartite K_{5,5}: 0 red K5s, 2 blue K5s ({0..4}, {5..9})."""
    edges = [(i, j) for i in range(5) for j in range(5, 10)]
    return from_edges(10, edges)


def flip_edge(adj, u, v):
    out = adj[:]
    out[u] ^= 1 << v
    out[v] ^= 1 << u
    return out


class NoveltyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = novelty.load_controls()
        cls.control_examples = {}
        results_by_key = {}
        for line in (PILOT_DIR / "results.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("n") == 43 and row.get("best_bad") == 2:
                k = (row["n"], row["init"], row["perturb"], str(row["seed"]))
                results_by_key[k] = row["graph6"]
        for line in (PILOT_DIR / "control-matches.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("n") == 43 and row.get("score") == 2:
                k = (row["n"], row["init"], row["perturb"], str(row["seed"]))
                name = row["matches"][0]["control"]
                cls.control_examples.setdefault(name, results_by_key[k])

    def test_controls_loaded_and_distinct(self):
        self.assertEqual(set(self.controls.values()), {"exoo-red", "molnar-blue"})
        self.assertEqual(len(self.controls), 2)
        self.assertEqual(set(self.control_examples.keys()), {"exoo-red", "molnar-blue"})

    def test_relabeled_and_color_swapped_controls_detected_known(self):
        rng = random.Random(77)
        for name, g6 in self.control_examples.items():
            adj = verify_seeds.decode_graph6(g6, expected_n=43)
            for do_swap in (False, True):
                for _ in range(3):
                    perm = list(range(43))
                    rng.shuffle(perm)
                    mutated = novelty.relabel(adj, perm)
                    if do_swap:
                        mutated = verify_seeds.complement(mutated)
                    mutated_g6 = verify_seeds.encode_graph6(mutated)
                    res = novelty.analyze_candidate(mutated_g6, self.controls, expected_n=43)
                    self.assertEqual(res["classification"], "KNOWN_TWO")
                    self.assertEqual(res["matched_control"], name)
                    self.assertEqual(res["total_bad"], 2)

    def test_one_flipped_edge_not_known(self):
        for name, g6 in self.control_examples.items():
            adj = verify_seeds.decode_graph6(g6, expected_n=43)
            flipped = flip_edge(adj, 0, 1)
            flipped_key = novelty.canonical_key_mod_complement(flipped)
            self.assertNotIn(flipped_key, self.controls)
            res = novelty.analyze_candidate(
                verify_seeds.encode_graph6(flipped), self.controls, expected_n=43
            )
            self.assertNotEqual(res["classification"], "KNOWN_TWO")
            self.assertIsNone(res["matched_control"])

    def test_classifications_zero_one_new_two_known_two_other_synthetic(self):
        # K_{5,5} on 10 vertices has 2 blue K5s and 0 red K5s.
        two_graph = k5_5_graph()
        one_graph = flip_edge(two_graph, 0, 1)
        zero_graph = flip_edge(one_graph, 5, 6)
        # Complete K_6 inside 10 vertices gives C(6,5) = 6 red K5s -> OTHER.
        other_graph = from_edges(10, [(i, j) for i in range(6) for j in range(i + 1, 6)])

        # Put a relabeled + color-swapped copy of a DIFFERENT 2-conflict graph as the only control.
        # Construct another 10-vertex 2-conflict graph: K_{5,5} with edge (0, 5) flipped?
        # Check: flipping (0, 5) keeps both blue K5s intact and adds no new blue K5 since 0 only
        # becomes non-adjacent to 5 (need 4 more in {5..9}, and 0 is adjacent to 6,7,8,9).
        # Better: use K_{5,5} as known control for KNOWN_TWO, and test NEW_TWO with empty controls.
        rng = random.Random(99)
        perm = list(range(10))
        rng.shuffle(perm)
        known_ctrl_key = novelty.canonical_key_mod_complement(
            verify_seeds.complement(novelty.relabel(two_graph, perm))
        )
        synth_controls = {known_ctrl_key: "synth-k55"}

        res_zero = novelty.analyze_candidate(
            verify_seeds.encode_graph6(zero_graph), synth_controls, claimed_bad=0, expected_n=10
        )
        self.assertEqual(res_zero["classification"], "ZERO")
        self.assertEqual(res_zero["total_bad"], 0)
        self.assertTrue(res_zero["brute_force_verified"])
        self.assertTrue(res_zero["count_matches_claim"])

        res_one = novelty.analyze_candidate(
            verify_seeds.encode_graph6(one_graph), synth_controls, claimed_bad=1, expected_n=10
        )
        self.assertEqual(res_one["classification"], "ONE")
        self.assertEqual(res_one["total_bad"], 1)
        self.assertTrue(res_one["brute_force_verified"])
        self.assertTrue(res_one["count_matches_claim"])

        res_known = novelty.analyze_candidate(
            verify_seeds.encode_graph6(two_graph), synth_controls, claimed_bad=2, expected_n=10
        )
        self.assertEqual(res_known["classification"], "KNOWN_TWO")
        self.assertEqual(res_known["matched_control"], "synth-k55")

        res_new_two = novelty.analyze_candidate(
            verify_seeds.encode_graph6(two_graph), {}, claimed_bad=2, expected_n=10
        )
        self.assertEqual(res_new_two["classification"], "NEW_TWO")
        self.assertIsNone(res_new_two["matched_control"])

        res_other = novelty.analyze_candidate(
            verify_seeds.encode_graph6(other_graph), synth_controls, claimed_bad=6, expected_n=10
        )
        self.assertEqual(res_other["classification"], "OTHER")
        self.assertGreaterEqual(res_other["total_bad"], 3)

        # Also check real 43-vertex NEW_TWO when holding out molnar-blue from controls
        exoo_only = {k: v for k, v in self.controls.items() if v == "exoo-red"}
        res_43_new = novelty.analyze_candidate(
            self.control_examples["molnar-blue"], exoo_only, claimed_bad=2, expected_n=43
        )
        self.assertEqual(res_43_new["classification"], "NEW_TWO")
        self.assertEqual(res_43_new["total_bad"], 2)

    def test_canonical_distinguishes_strongly_regular_cospectral_pair(self):
        # Rook(4) vs Shrikhande: both strongly regular (16, 6, 2, 2), non-isomorphic.
        rook4 = from_edges(
            16,
            [(r * 4 + c, r * 4 + c2) for r in range(4) for c in range(4) for c2 in range(c + 1, 4)]
            + [(r * 4 + c, r2 * 4 + c) for c in range(4) for r in range(4) for r2 in range(r + 1, 4)],
        )
        shrikhande = from_edges(
            16,
            [
                (r * 4 + c, ((r + dr) % 4) * 4 + ((c + dc) % 4))
                for r in range(4)
                for c in range(4)
                for dr, dc in ((0, 1), (1, 0), (1, 1))
            ],
        )
        c_rook = novelty.canonical_graph6(rook4)
        c_shrik = novelty.canonical_graph6(shrikhande)
        self.assertNotEqual(c_rook, c_shrik)

        rng = random.Random(314)
        for g, expected in ((rook4, c_rook), (shrikhande, c_shrik)):
            perm = list(range(16))
            rng.shuffle(perm)
            self.assertEqual(novelty.canonical_graph6(novelty.relabel(g, perm)), expected)

    def test_backjump_guard_rejects_mismatched_automorphism(self):
        # Regression guard: backjumping in canonical_labeling must only return level k
        # when the discovered automorphism maps ref_path[:k+1] to path[:k+1].
        self.assertTrue(
            hasattr(novelty, "_backjump_level"),
            "novelty._backjump_level helper should validate automorphism path alignment",
        )
        # phi swaps 0 <-> 1 and fixes 2, 3.
        phi = [1, 0, 2, 3]
        # ref_path=[2], path=[3]: phi[2]=2 != 3 -> must NOT backjump to 0!
        self.assertIsNone(novelty._backjump_level(phi, [2], [3]))
        # ref_path=[2, 0], path=[2, 1]: phi fixes 2 and maps 0 -> 1 -> valid backjump to 1!
        self.assertEqual(novelty._backjump_level(phi, [2, 0], [2, 1]), 1)


if __name__ == "__main__":
    unittest.main()
