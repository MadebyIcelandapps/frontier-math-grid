import contextlib
import importlib.util
import io
import json
from pathlib import Path
import random
import sys
import tempfile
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

spec_watch = importlib.util.spec_from_file_location(
    "pilot_watch", PILOT_DIR / "watch.py"
)
watch = importlib.util.module_from_spec(spec_watch)
spec_watch.loader.exec_module(watch)


def make_synthetic_graphs():
    # n=10: K_{5,5} has 2 blue K5s, 0 red K5s.
    two = [0] * 10
    for i in range(5):
        for j in range(5, 10):
            two[i] |= 1 << j
            two[j] |= 1 << i

    def flip(g, u, v):
        out = g[:]
        out[u] ^= 1 << v
        out[v] ^= 1 << u
        return out

    one = flip(two, 0, 1)
    zero = flip(one, 5, 6)
    other = [0] * 10
    for i in range(6):
        for j in range(i + 1, 6):
            other[i] |= 1 << j
            other[j] |= 1 << i
    return zero, one, two, other


class WatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = novelty.load_controls()
        cls.real_control_rows = [
            json.loads(line)
            for line in (PILOT_DIR / "results.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        cls.real_43_two_rows = [
            r for r in cls.real_control_rows if r.get("n") == 43 and r.get("best_bad") == 2
        ]

    def test_does_not_alert_on_real_controls_from_results_jsonl(self):
        self.assertEqual(len(self.real_43_two_rows), 16)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            marker = out_dir / "notified.log"
            cand_path = out_dir / "candidates.jsonl"
            cand_path.write_text(
                "\n".join(json.dumps(r) for r in self.real_43_two_rows) + "\n",
                encoding="utf-8",
            )
            watcher = watch.Watcher(
                out_dir=out_dir,
                controls=self.controls,
                notify_cmd=f'printf "%s\\n" "$FMGRID_ALERT_CLASS" >> "{marker}"',
                expected_n=43,
            )
            processed = watcher.poll_once()
            self.assertEqual(processed, 16)
            self.assertFalse(marker.exists())
            self.assertFalse((out_dir / "ALERT").exists())
            self.assertEqual(list(out_dir.glob("ALERT-*.json")), [])

            verified = [
                json.loads(line)
                for line in (out_dir / "verified.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(verified), 16)
            for row in verified:
                self.assertEqual(row["classification"], "KNOWN_TWO")
                self.assertIn(row["matched_control"], ("exoo-red", "molnar-blue"))
                self.assertTrue(row["count_matches_claim"])
                self.assertIsNone(row["alert_file"])

    def test_alerts_on_zero_one_new_two_and_deduplicates_new_two(self):
        zero, one, two, other = make_synthetic_graphs()
        rng = random.Random(55)
        perm = list(range(10))
        rng.shuffle(perm)
        two_dup = verify_seeds.complement(novelty.relabel(two, perm))

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            marker = out_dir / "notified.log"
            cand_path = out_dir / "candidates.jsonl"
            records = [
                {"schema": "fmgrid-direct-v2", "seed": "1", "best_bad": 6, "graph6": verify_seeds.encode_graph6(other)},
                {"schema": "fmgrid-direct-v2", "seed": "2", "best_bad": 2, "graph6": verify_seeds.encode_graph6(two)},
                {"schema": "fmgrid-direct-v2", "seed": "3", "best_bad": 2, "graph6": verify_seeds.encode_graph6(two_dup)},
                {"schema": "fmgrid-direct-v2", "seed": "4", "best_bad": 1, "graph6": verify_seeds.encode_graph6(one)},
                {"schema": "fmgrid-direct-v2", "seed": "5", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)},
            ]
            cand_path.write_text(
                "\n".join(json.dumps(r) for r in records) + "\n",
                encoding="utf-8",
            )
            watcher = watch.Watcher(
                out_dir=out_dir,
                controls={},
                notify_cmd=f'printf "%s:%s:%s\\n" "$FMGRID_ALERT_ID" "$FMGRID_ALERT_CLASS" "$FMGRID_ALERT_BAD" >> "{marker}"',
                expected_n=10,
            )
            self.assertEqual(watcher.poll_once(), 5)

            alert_files = sorted(out_dir.glob("ALERT-*.json"))
            self.assertEqual([p.name for p in alert_files], ["ALERT-1.json", "ALERT-2.json", "ALERT-3.json"])

            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            p2 = json.loads((out_dir / "ALERT-2.json").read_text(encoding="utf-8"))
            p3 = json.loads((out_dir / "ALERT-3.json").read_text(encoding="utf-8"))
            self.assertEqual([p1["classification"], p2["classification"], p3["classification"]], ["NEW_TWO", "ONE", "ZERO"])
            self.assertTrue(p1["proof"]["brute_force_verified"])
            self.assertTrue(p2["proof"]["brute_force_verified"])
            self.assertTrue(p3["proof"]["brute_force_verified"])
            self.assertEqual(p3["counts"]["total_bad"], 0)

            alert_txt = (out_dir / "ALERT").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(alert_txt), 3)
            self.assertEqual(
                marker.read_text(encoding="utf-8").splitlines(),
                ["1:NEW_TWO:2", "2:ONE:1", "3:ZERO:0"],
            )

    def test_incremental_tailing_waits_for_complete_newline(self):
        zero, _, _, _ = make_synthetic_graphs()
        line = json.dumps({"seed": "9", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            # Partial write without trailing newline
            cand_path.write_text(line[:20], encoding="utf-8")
            self.assertEqual(watcher.poll_once(), 0)
            # Complete the line
            with cand_path.open("a", encoding="utf-8") as f:
                f.write(line[20:] + "\n")
            self.assertEqual(watcher.poll_once(), 1)
            self.assertEqual(watcher.poll_once(), 0)

    def test_notify_cmd_timeout_does_not_crash_watcher(self):
        zero, _, _, _ = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            cand_path.write_text(
                json.dumps({"seed": "11", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)}) + "\n",
                encoding="utf-8",
            )
            watcher = watch.Watcher(
                out_dir=out_dir,
                controls={},
                notify_cmd="sleep 2",
                expected_n=10,
                notify_timeout=0.1,
            )
            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                processed = watcher.poll_once()
            self.assertEqual(processed, 1)
            self.assertIn("notify-cmd failed", stderr_buf.getvalue())
            self.assertTrue((out_dir / "ALERT-1.json").is_file())
            self.assertTrue((out_dir / "verified.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
