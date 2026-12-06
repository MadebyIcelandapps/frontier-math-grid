import itertools
import json
from pathlib import Path
import random
import tempfile
import unittest

import grid


class GridTest(unittest.TestCase):
    def test_shards(self):
        self.assertEqual([i for t in range(grid.TASKS) for i in grid.cases(t)],
                         list(range(371092)))

    def test_case_indexing(self):
        core = [0] * grid.N
        for t, ids in ((0, ()), (1, (0,)), (861, (860,)),
                       (862, (0, 1)), (1721, (0, 860)), (1722, (1, 2)),
                       (grid.TOTAL - 1, (859, 860))):
            g = grid.mutated(core, t)
            self.assertEqual(tuple(p for p,(i,j) in enumerate(grid.EDGES) if g[i] & 1 << j), ids)

    def test_graph6_and_cliques(self):
        self.assertEqual(grid.graph6(b"Bw"), [6, 5, 3])
        rng = random.Random(19)
        mask = (1 << 8) - 1
        for _ in range(12):
            a = [0] * 8
            for u, v in itertools.combinations(range(8), 2):
                if rng.randrange(2):
                    a[u] |= 1 << v
                    a[v] |= 1 << u
            for k in (3, 4, 5):
                want = {sum(1 << i for i in g)
                        for g in itertools.combinations(range(8), k)
                        if all(a[u] & (1 << v) for u, v in itertools.combinations(g, 2))}
                self.assertEqual(set(grid.cliques(a, k, mask)), want)

    def test_exoo_certificate(self):
        a, _ = grid.core_data()
        # Brute-force check the public input independently of clique recursion.
        for g in itertools.combinations(range(grid.N), 5):
            colors = iter((a[u] >> v) & 1 for u, v in itertools.combinations(g, 2))
            first = next(colors)
            self.assertTrue(any(c != first for c in colors))

    def test_solver_against_small_bruteforce(self):
        rng = random.Random(5)
        masks = [sum(1 << v for v in x) for x in itertools.combinations(range(6), 3)]
        full = 63
        for _ in range(20):
            a, b = rng.sample(masks, 10), rng.sample(masks, 10)
            def ok(w):
                return all(c & (w ^ full) for c in a) and all(c & w for c in b)
            got = grid.extension(a, b)
            self.assertEqual(got is not None, any(ok(w) for w in range(64)))
            if got is not None:
                self.assertTrue(ok(got & full))
        self.assertIsNone(grid.extension([1], [1]))

    def test_result_rejects_wrong_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "result.json"
            data = grid.run(0)
            p.write_text(json.dumps(data), encoding="utf-8")
            grid.verify(p)
            data["input_sha256"] = "wrong"
            p.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                grid.verify(p)


if __name__ == "__main__":
    unittest.main()
