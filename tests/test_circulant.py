import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pilot"))
sys.path.insert(0, str(ROOT / "tests"))

import verify_seeds  # noqa: E402
from test_search2 import find_cxx_compiler  # noqa: E402


def circulant_adj(n, dset):
    """Bitmask adjacency rows (the format verify_seeds uses): bit j of row i = red edge."""
    adj = [0] * n
    for i in range(n):
        for j in range(n):
            if i != j:
                d = (i - j) % n
                d = min(d, n - d)
                if (dset >> (d - 1)) & 1:
                    adj[i] |= 1 << j
    return adj


def brute_mono(n, dset):
    red, blue = verify_seeds.count_mono_k5(circulant_adj(n, dset))
    return red + blue


class CirculantTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = find_cxx_compiler()
        if compiler is None:
            raise unittest.SkipTest("no C++ compiler found")
        cls._tmp = tempfile.TemporaryDirectory(prefix="fmgrid-test-circ-")
        cls.bin = Path(cls._tmp.name) / "circulant"
        subprocess.run(
            compiler + ["-O3", "-std=c++17", "-Wall", "-Wextra", "-pedantic", "-Werror",
                        str(ROOT / "pilot" / "circulant.cpp"), "-o", str(cls.bin)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_bin(self, *args):
        return subprocess.run([str(self.bin), *map(str, args)], check=True,
                              capture_output=True, text=True).stdout

    def test_single_set_counts_match_brute_force(self):
        rng = random.Random(5)
        for n in (13, 17, 21):
            sets = [0, (1 << (n // 2)) - 1] + [rng.randrange(1 << (n // 2)) for _ in range(6)]
            for dset in sets:
                with self.subTest(n=n, dset=dset):
                    self.assertEqual(int(self.run_bin(n, dset)), brute_mono(n, dset))

    def test_all_red_counts_every_5_set(self):
        # n=13, every distance red: each of C(13,5)=1287 5-sets is a red K5.
        self.assertEqual(int(self.run_bin(13, (1 << 6) - 1)), 1287)

    def test_exhaustive_matches_brute_force_minimum(self):
        n = 13
        counts = [brute_mono(n, d) for d in range(1 << (n // 2))]
        out = json.loads(self.run_bin(n))
        self.assertEqual(out["distance_sets"], 1 << (n // 2))
        self.assertEqual(out["min_mono_k5"], min(counts))
        self.assertEqual(out["sets_at_min"], counts.count(min(counts)))
        self.assertEqual(out["zero"], counts.count(0))


if __name__ == "__main__":
    unittest.main()
