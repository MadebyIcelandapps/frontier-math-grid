import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest import mock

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

    def _write_lines(self, path, lines):
        with path.open("a", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")

    def test_bad_line_is_logged_and_does_not_stop_later_lines(self):
        zero, one, _, _ = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [
                "{not json",
                json.dumps({"seed": "12", "best_bad": 0}),  # no graph6
                json.dumps({"seed": "13", "best_bad": 1, "graph6": "garbage!!"}),
                json.dumps({"seed": "14", "best_bad": 1, "graph6": verify_seeds.encode_graph6(one)}),
            ])
            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                processed = watcher.poll_once()
            self.assertEqual(processed, 4)
            errors = [json.loads(l) for l in (out_dir / "errors.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(errors), 3)
            self.assertEqual([e["line_no"] for e in errors], [1, 2, 3])
            self.assertTrue(all(e["error"] for e in errors))
            self.assertTrue((out_dir / "ERROR").is_file())
            # The good line after the bad ones still alerted.
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "ONE")
            self.assertEqual(p1["source"]["seed"], "14")

    def test_first_error_notifies_with_error_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            marker = out_dir / "notified.log"
            self._write_lines(out_dir / "candidates.jsonl", ["{bad", "{bad2"])
            watcher = watch.Watcher(
                out_dir=out_dir, controls={}, expected_n=10,
                notify_cmd=f'printf "%s:%s\\n" "$FMGRID_ALERT_CLASS" "$FMGRID_ERROR_COUNT" >> "{marker}"',
            )
            with contextlib.redirect_stderr(io.StringIO()):
                watcher.poll_once()
            # Only the first error notifies (later ones are in errors.jsonl and the heartbeat).
            self.assertEqual(marker.read_text(encoding="utf-8").splitlines(), ["ERROR:1"])

    def test_offset_persists_across_restart_without_reprocessing(self):
        _, one, two, _ = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [json.dumps({"seed": "1", "best_bad": 2, "graph6": verify_seeds.encode_graph6(two)})])
            w1 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(w1.poll_once(), 1)
            self._write_lines(cand_path, [json.dumps({"seed": "2", "best_bad": 1, "graph6": verify_seeds.encode_graph6(one)})])
            w2 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(w2.poll_once(), 1)
            verified = (out_dir / "verified.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual([json.loads(l)["seed"] for l in verified], ["1", "2"])
            self.assertEqual(sorted(p.name for p in out_dir.glob("ALERT-*.json")), ["ALERT-1.json", "ALERT-2.json"])

    def test_heartbeat_written_each_poll_with_counts(self):
        _, one, two, other = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            watcher.poll_once()  # no candidates file yet: heartbeat still written
            hb = json.loads((out_dir / "watch-heartbeat.json").read_text(encoding="utf-8"))
            self.assertEqual(hb["lines_processed"], 0)
            self.assertEqual(hb["pid"], os.getpid())
            self._write_lines(out_dir / "candidates.jsonl", [
                json.dumps({"seed": "1", "best_bad": 6, "graph6": verify_seeds.encode_graph6(other)}),
                json.dumps({"seed": "2", "best_bad": 1, "graph6": verify_seeds.encode_graph6(one)}),
            ])
            watcher.poll_once()
            hb = json.loads((out_dir / "watch-heartbeat.json").read_text(encoding="utf-8"))
            self.assertEqual(hb["lines_processed"], 2)
            self.assertEqual(hb["by_class"], {"OTHER": 1, "ONE": 1})
            self.assertEqual(hb["errors"], 0)
            self.assertEqual(hb["alerts"], 1)

    def test_compact_known_skips_known_two_rows_but_counts_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            self._write_lines(out_dir / "candidates.jsonl", [json.dumps(r) for r in self.real_43_two_rows[:3]])
            watcher = watch.Watcher(out_dir=out_dir, controls=self.controls, expected_n=43, compact_known=True)
            self.assertEqual(watcher.poll_once(), 3)
            self.assertFalse((out_dir / "verified.jsonl").exists())
            hb = json.loads((out_dir / "watch-heartbeat.json").read_text(encoding="utf-8"))
            self.assertEqual(hb["by_class"], {"KNOWN_TWO": 3})

    def test_file_replacement_with_larger_size_does_not_skip_lines(self):
        zero, _, _, other = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [
                json.dumps({"seed": "1", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
            ])
            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(watcher.poll_once(), 1)
            self.assertEqual(list(out_dir.glob("ALERT-*.json")), [])

            new_path = out_dir / "candidates.new.jsonl"
            self._write_lines(new_path, [
                json.dumps({"seed": "2", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)}),
                json.dumps({"seed": "3", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
            ])
            self.assertNotEqual(new_path.stat().st_ino, cand_path.stat().st_ino)
            self.assertGreater(new_path.stat().st_size, cand_path.stat().st_size)
            os.replace(new_path, cand_path)

            self.assertEqual(watcher.poll_once(), 2)
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "ZERO")
            self.assertEqual(p1["source"]["seed"], "2")

    def test_truncation_to_empty_persists_reset_across_restart(self):
        zero, _, _, other = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [
                json.dumps({"seed": "1", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
            ])
            w1 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(w1.poll_once(), 1)

            with cand_path.open("wb"):
                pass
            self.assertEqual(w1.poll_once(), 0)

            self._write_lines(cand_path, [
                json.dumps({"seed": "2", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)}),
                json.dumps({"seed": "3", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
            ])
            w2 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(w2.poll_once(), 2)
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "ZERO")
            self.assertEqual(p1["source"]["seed"], "2")

    def test_inplace_truncation_and_larger_rewrite_same_inode_detected(self):
        zero, _, _, other = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [
                json.dumps({"seed": "1", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
            ])
            old_ino = cand_path.stat().st_ino
            old_size = cand_path.stat().st_size
            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(watcher.poll_once(), 1)

            with cand_path.open("w", encoding="utf-8") as f:
                f.write(json.dumps({"seed": "2", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)}) + "\n")
                f.write(json.dumps({"seed": "3", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}) + "\n")
            self.assertEqual(cand_path.stat().st_ino, old_ino)
            self.assertGreater(cand_path.stat().st_size, old_size)

            self.assertEqual(watcher.poll_once(), 2)
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "ZERO")
            self.assertEqual(p1["source"]["seed"], "2")

    def test_mid_batch_rotation_does_not_skip_new_file(self):
        zero, _, _, other = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [
                json.dumps({"seed": "1", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
                json.dumps({"seed": "2", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
            ])
            w1 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            orig_process = w1.process_line
            rotated = False

            def process_and_rotate(raw_line):
                nonlocal rotated
                out = orig_process(raw_line)
                if not rotated:
                    rotated = True
                    new_path = out_dir / "candidates.new.jsonl"
                    self._write_lines(new_path, [
                        json.dumps({"seed": "3", "best_bad": 0, "graph6": verify_seeds.encode_graph6(zero)}),
                        json.dumps({"seed": "4", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
                        json.dumps({"seed": "5", "best_bad": 12, "graph6": verify_seeds.encode_graph6(other)}),
                    ])
                    os.replace(new_path, cand_path)
                return out

            w1.process_line = process_and_rotate
            self.assertEqual(w1.poll_once(), 2)

            w2 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(w2.poll_once(), 3)
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "ZERO")
            self.assertEqual(p1["source"]["seed"], "3")

    def test_bare_cr_inside_json_record_not_split(self):
        zero, _, _, _ = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            g6 = verify_seeds.encode_graph6(zero).encode("ascii")
            cand_path.write_bytes(b'{"seed":"7",\r"best_bad":0,"graph6":"' + g6 + b'"}\n')

            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(watcher.poll_once(), 1)
            self.assertFalse((out_dir / "errors.jsonl").exists())
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "ZERO")
            self.assertEqual(p1["source"]["seed"], "7")

    def test_verifier_mismatch_is_logged_and_notified_every_time_without_crash_loop(self):
        # A brute-force vs fast-count disagreement is a verifier bug: it must never be
        # filed silently, never crash-loop the watcher, and must notify on EVERY occurrence.
        _, _, two, _ = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            marker = out_dir / "notified.log"
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, ["{bad"] + [
                json.dumps({"seed": s, "best_bad": 2, "graph6": verify_seeds.encode_graph6(two)})
                for s in ("9", "10")
            ])
            watcher = watch.Watcher(
                out_dir=out_dir, controls={}, expected_n=10,
                notify_cmd=f'printf "%s:%s\\n" "$FMGRID_ALERT_CLASS" "$FMGRID_ERROR_KIND" >> "{marker}"',
            )
            with mock.patch.object(watch.novelty, "brute_force_count_mono_k5", return_value=(99, 99)):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(watcher.poll_once(), 3)
            errors = [json.loads(l) for l in (out_dir / "errors.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([e["kind"] for e in errors], ["bad_record", "verifier_mismatch", "verifier_mismatch"])
            self.assertIn("brute-force mismatch", errors[1]["error"])
            # First bad record notifies once; each mismatch notifies again even though errors > 1.
            self.assertEqual(
                marker.read_text(encoding="utf-8").splitlines(),
                ["ERROR:bad_record", "ERROR:verifier_mismatch", "ERROR:verifier_mismatch"],
            )
            self.assertEqual(list(out_dir.glob("ALERT-*.json")), [])

    def test_oserror_during_alert_propagates_and_does_not_advance_offset(self):
        # A transient I/O failure (disk full) must not lose the line: crash, and retry it on restart.
        _, _, two, _ = make_synthetic_graphs()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            cand_path = out_dir / "candidates.jsonl"
            self._write_lines(cand_path, [
                json.dumps({"seed": "9", "best_bad": 2, "graph6": verify_seeds.encode_graph6(two)}),
            ])
            watcher = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            with mock.patch.object(watch.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    watcher.poll_once()
            self.assertEqual(watcher.offset, 0)
            self.assertFalse((out_dir / "errors.jsonl").exists())
            w2 = watch.Watcher(out_dir=out_dir, controls={}, expected_n=10)
            self.assertEqual(w2.poll_once(), 1)
            p1 = json.loads((out_dir / "ALERT-1.json").read_text(encoding="utf-8"))
            self.assertEqual(p1["classification"], "NEW_TWO")
            self.assertEqual(p1["source"]["seed"], "9")

if __name__ == "__main__":
    unittest.main()
