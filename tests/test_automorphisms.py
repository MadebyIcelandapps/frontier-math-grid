from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pilot"))

import automorphisms  # noqa: E402
import compare_known  # noqa: E402


def cycle(n):
    return [(1 << ((i + 1) % n)) | (1 << ((i - 1) % n)) for i in range(n)]


class AutomorphismTest(unittest.TestCase):
    def test_small_known_groups(self):
        self.assertEqual(len(automorphisms.automorphisms(cycle(7))), 14)  # dihedral D7
        k4 = [0b1111 & ~(1 << i) for i in range(4)]
        self.assertEqual(len(automorphisms.automorphisms(k4)), 24)
        path = [0b10, 0b101, 0b10]
        self.assertEqual(len(automorphisms.automorphisms(path)), 2)

    def test_every_result_is_an_automorphism(self):
        g = compare_known.control([])
        for p in automorphisms.automorphisms(g)[:10]:
            for u in range(43):
                for v in range(43):
                    self.assertEqual((g[u] >> v) & 1, (g[p[u]] >> p[v]) & 1)

    def test_plain_circulant_43_has_dihedral_group(self):
        auts = automorphisms.automorphisms(compare_known.control([]))
        self.assertEqual(len(auts), 86)
        self.assertEqual(sorted({automorphisms.perm_order(p) for p in auts}), [1, 2, 43])

    def test_known_two_conflict_controls_have_only_order_two(self):
        for iv in ([(0, 3), (9, 12), (18, 20), (26, 29), (35, 37)], [(0, 3), (8, 11), (17, 20), (26, 28), (34, 37)]):
            auts = automorphisms.automorphisms(compare_known.control(iv))
            self.assertEqual(len(auts), 2)
            self.assertEqual(sorted({automorphisms.perm_order(p) for p in auts}), [1, 2])


if __name__ == "__main__":
    unittest.main()
