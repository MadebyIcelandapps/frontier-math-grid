import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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


def find_cxx_compiler():
    """Find a C++17 compiler via CXX, PATH, $HOME/opt/zig/zig, or /home/bifrost/opt/zig/zig."""
    env_cxx = os.environ.get("CXX", "").strip()
    if env_cxx:
        parts = shlex.split(env_cxx)
        if parts and (Path(parts[0]).is_file() or shutil.which(parts[0])):
            return parts
    for name in ("c++", "clang++", "g++"):
        path = shutil.which(name)
        if path:
            return [path]
    zig = shutil.which("zig")
    if zig:
        return [zig, "c++"]
    for candidate in (
        Path.home() / "opt" / "zig" / "zig",
        Path("/home/bifrost/opt/zig/zig"),
    ):
        if candidate.is_file():
            return [str(candidate), "c++"]
    return None


class Search2Test(unittest.TestCase):
    _tmpdir = None
    _bin = None

    @classmethod
    def setUpClass(cls):
        compiler = find_cxx_compiler()
        if compiler is None:
            raise unittest.SkipTest("no C++ compiler found (set CXX or install c++/zig)")
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="fmgrid-test-search2-")
        cls._bin = Path(cls._tmpdir.name) / "search2"
        cmd = compiler + [
            "-O3",
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-pedantic",
            "-Werror",
            str(PILOT_DIR / "search2.cpp"),
            "-o",
            str(cls._bin),
        ]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            cls._tmpdir.cleanup()
            raise AssertionError(
                f"failed to compile search2.cpp ({' '.join(cmd)}):\n{proc.stderr}"
            )

    @classmethod
    def tearDownClass(cls):
        if cls._tmpdir is not None:
            cls._tmpdir.cleanup()

    def test_short_run_recount_matches_reported_best_bad(self):
        proc = subprocess.run(
            [
                str(self._bin),
                "--n",
                "43",
                "--seed",
                "7",
                "--steps",
                "4000",
                "--plateau",
                "200",
                "--max-kicks-before-restart",
                "4",
                "--core-file",
                str(ROOT / "data" / "r55_42some.g6"),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rec = json.loads(proc.stdout.strip())
        self.assertEqual(rec["schema"], "fmgrid-direct-v2")
        self.assertEqual(rec["n"], 43)
        self.assertEqual(rec["init"], "core42")
        self.assertEqual(rec["core_source"], "r55_42some.g6")
        self.assertGreater(rec["kicks"], 0)
        self.assertGreater(rec["restarts"], 0)

        adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=43)
        red_k5, blue_k5 = novelty.enumerate_mono_k5(adj)
        bf_red, bf_blue = novelty.brute_force_count_mono_k5(adj)
        self.assertEqual((len(red_k5), len(blue_k5)), (bf_red, bf_blue))
        self.assertEqual(len(red_k5) + len(blue_k5), rec["best_bad"])

    def test_seed_selects_different_cores_and_supports_exoo_and_options(self):
        # Explicit core indices 0 and 327 from r55_42some.g6
        seen_indices = set()
        for idx, ext, swap in ((0, "greedy", "yes"), (327, "random", "no")):
            proc = subprocess.run(
                [
                    str(self._bin),
                    "--n",
                    "43",
                    "--seed",
                    "42",
                    "--steps",
                    "200",
                    "--core-file",
                    str(ROOT / "data" / "r55_42some.g6"),
                    "--core-index",
                    str(idx),
                    "--extend",
                    ext,
                    "--color-swap",
                    swap,
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rec = json.loads(proc.stdout.strip())
            self.assertEqual(rec["core_index"], idx)
            self.assertEqual(rec["extend"], ext)
            self.assertEqual(rec["color_swap"], swap == "yes")
            adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=43)
            self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), rec["best_bad"])
            seen_indices.add(rec["core_index"])
        self.assertEqual(seen_indices, {0, 327})

        # Also works with exoo42.g6 explicitly
        proc_exoo = subprocess.run(
            [
                str(self._bin),
                "--n",
                "43",
                "--seed",
                "13",
                "--steps",
                "500",
                "--core-file",
                str(ROOT / "data" / "exoo42.g6"),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc_exoo.returncode, 0, proc_exoo.stderr)
        rec_exoo = json.loads(proc_exoo.stdout.strip())
        self.assertEqual(rec_exoo["core_source"], "exoo42.g6")
        adj = verify_seeds.decode_graph6(rec_exoo["graph6"], expected_n=43)
        self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), rec_exoo["best_bad"])

    def test_forever_sigterm_flushes_stats_and_valid_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            proc = subprocess.Popen(
                [
                    str(self._bin),
                    "--forever",
                    "--out",
                    str(out_dir),
                    "--seed",
                    "500",
                    "--steps",
                    "200000",
                    "--stats-interval",
                    "60",
                    "--threads-note",
                    "sigterm-test",
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                time.sleep(0.5)
                proc.send_signal(signal.SIGTERM)
                _, stderr = proc.communicate(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)

            self.assertEqual(proc.returncode, 0, stderr)
            stats_path = out_dir / "stats.jsonl"
            self.assertTrue(stats_path.is_file())
            stats_rows = [
                json.loads(line)
                for line in stats_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertGreaterEqual(len(stats_rows), 1)
            last = stats_rows[-1]
            self.assertEqual(last["schema"], "fmgrid-stats-v2")
            self.assertEqual(last["stop_reason"], "sigterm")
            self.assertEqual(last["threads_note"], "sigterm-test")
            self.assertGreater(last["total_steps"], 0)

            cand_path = out_dir / "candidates.jsonl"
            if cand_path.is_file():
                for line in cand_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    self.assertEqual(rec["schema"], "fmgrid-direct-v2")
                    self.assertLessEqual(rec["best_bad"], 2)
                    adj = verify_seeds.decode_graph6(rec["graph6"], expected_n=43)
                    self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), rec["best_bad"])

    def test_forever_max_runs_reports_last_executed_seed_and_feeds_watch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            proc = subprocess.run(
                [
                    str(self._bin),
                    "--forever",
                    "--out",
                    str(out_dir),
                    "--seed",
                    "100",
                    "--steps",
                    "15000",
                    "--max-runs",
                    "2",
                    "--threads-note",
                    "end-to-end",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            stats_rows = [
                json.loads(line)
                for line in (out_dir / "stats.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(stats_rows[-1]["runs_completed"], 2)
            self.assertEqual(stats_rows[-1]["stop_reason"], "max_runs")
            # Last executed seed was 101 (seeds 100 and 101), not unstarted 102.
            self.assertEqual(stats_rows[-1]["current_seed"], "101")

            cand_path = out_dir / "candidates.jsonl"
            if cand_path.is_file():
                controls = novelty.load_controls()
                watcher = watch.Watcher(out_dir=out_dir, controls=controls, expected_n=43)
                n_proc = watcher.poll_once()
                self.assertGreater(n_proc, 0)
                verified = [
                    json.loads(line)
                    for line in (out_dir / "verified.jsonl").read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(verified), n_proc)
                for row in verified:
                    self.assertTrue(row["count_matches_claim"])

    def test_forever_emits_distinct_low_conflict_graphs_across_restarts(self):
        # At n=42 with perturb=2 and restarts enabled, different restarts pick different
        # 42-vertex cores (each valid with 0 conflicts) so multiple distinct best_bad<=2
        # graphs should be emitted during a single seed run when restarted.
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            proc = subprocess.run(
                [
                    str(self._bin),
                    "--forever",
                    "--out",
                    str(out_dir),
                    "--n",
                    "43",
                    "--seed",
                    "1",
                    "--steps",
                    "60000",
                    "--plateau",
                    "1500",
                    "--max-kicks-before-restart",
                    "3",
                    "--max-runs",
                    "1",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            cand_path = out_dir / "candidates.jsonl"
            self.assertTrue(cand_path.is_file())
            rows = [
                json.loads(line)
                for line in cand_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            # Multiple restarts on different cores reach distinct 2-conflict graph6 encodings
            # within one seed run; all should be captured (not just the very first one).
            self.assertGreater(len(rows), 1)
            self.assertEqual(len({r["graph6"] for r in rows}), len(rows))
            for r in rows:
                self.assertLessEqual(r["best_bad"], 2)
                adj = verify_seeds.decode_graph6(r["graph6"], expected_n=43)
                self.assertEqual(sum(verify_seeds.count_mono_k5(adj)), r["best_bad"])

    def test_rejects_nonfinite_float_options(self):
        for flag in ("--stats-interval", "--max-seconds"):
            proc = subprocess.run(
                [str(self._bin), flag, "nan"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertNotEqual(proc.returncode, 0, f"{flag} nan should be rejected")


if __name__ == "__main__":
    unittest.main()
