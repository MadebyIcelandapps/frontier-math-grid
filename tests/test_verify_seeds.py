import importlib.util
import itertools
from pathlib import Path
import random
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "pilot_verify_seeds", ROOT / "pilot" / "verify_seeds.py"
)
verify_seeds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_seeds)


def brute_mono_k5(adj):
    n = len(adj)
    red = 0
    blue = 0
    for grp in itertools.combinations(range(n), 5):
        first = (adj[grp[0]] >> grp[1]) & 1
        if all(((adj[u] >> v) & 1) == first for u, v in itertools.combinations(grp, 2)):
            if first:
                red += 1
            else:
                blue += 1
    return red, blue


class VerifySeedsTest(unittest.TestCase):
    def test_all_328_catalogue_seeds_verified(self):
        summary = verify_seeds.verify_seed_file(
            verify_seeds.DEFAULT_CATALOGUE,
            expected_sha256=verify_seeds.CATALOGUE_SHA256,
            expected_count=328,
            expected_n=42,
        )
        self.assertEqual(summary["count"], 328)
        self.assertEqual(summary["valid"], 328)
        self.assertEqual(summary["n"], 42)
        self.assertEqual(summary["sha256"], verify_seeds.CATALOGUE_SHA256)

    def test_exoo42_verified(self):
        summary = verify_seeds.verify_seed_file(
            verify_seeds.DEFAULT_EXOO,
            expected_count=1,
            expected_n=42,
        )
        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["valid"], 1)

    def test_count_mono_k5_matches_bruteforce_on_random_graphs(self):
        rng = random.Random(2026)
        for _ in range(15):
            n = 10
            adj = [0] * n
            for i in range(n):
                for j in range(i + 1, n):
                    if rng.randrange(2):
                        adj[i] |= 1 << j
                        adj[j] |= 1 << i
            self.assertEqual(verify_seeds.count_mono_k5(adj), brute_mono_k5(adj))
            g6 = verify_seeds.encode_graph6(adj)
            self.assertEqual(verify_seeds.decode_graph6(g6, expected_n=n), adj)

    def test_rejects_planted_k5_and_bad_sha_and_padding(self):
        base = verify_seeds.decode_graph6(
            verify_seeds.DEFAULT_EXOO.read_text(encoding="ascii").strip(),
            expected_n=42,
        )
        # Plant a red K5 on vertices 0..4
        broken = base[:]
        for i in range(5):
            for j in range(i + 1, 5):
                broken[i] |= 1 << j
                broken[j] |= 1 << i
        self.assertGreater(verify_seeds.count_mono_k5(broken)[0], 0)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.g6"
            p.write_text(verify_seeds.encode_graph6(broken) + "\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "invalid R\\(5,5\\) seed"):
                verify_seeds.verify_seed_file(p, expected_n=42)

            # Wrong SHA on real file
            with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                verify_seeds.verify_seed_file(
                    verify_seeds.DEFAULT_EXOO,
                    expected_sha256="0" * 64,
                    expected_n=42,
                )

        # Non-zero padding bits rejected
        with self.assertRaisesRegex(ValueError, "padding"):
            verify_seeds.decode_graph6("D?@", expected_n=5)


if __name__ == "__main__":
    unittest.main()
