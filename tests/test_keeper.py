"""pilot/keeper.sh: relaunches a supervisor whose PID is dead, leaves live ones alone, skips STOPPED runs."""
import os
import pathlib
import subprocess
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEEPER = ROOT / "pilot" / "keeper.sh"

FAKE_SUP = """#!/usr/bin/env bash
# fake supervisor: records its start and stays alive until killed
NAME="$1"; mkdir -p "$NAME"; echo "start $*" >> "$NAME/starts.log"; echo $$ > "$NAME/supervisor.pid"
sleep 300 & s=$!; trap 'kill $s; exit 0' TERM; wait
"""


class KeeperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = pathlib.Path(self.tmp.name)
        sup = self.run_dir / "fake-sup.sh"
        sup.write_text(FAKE_SUP)
        sup.chmod(0o755)
        self.started = []

    def tearDown(self):
        for name in ("a", "b"):
            p = self.run_dir / name / "supervisor.pid"
            if p.exists():
                try:
                    pid = int(p.read_text().strip())
                    if pid != os.getpid():  # the reused-PID test plants our own PID
                        os.kill(pid, 15)
                except (ProcessLookupError, ValueError):
                    pass
        self.tmp.cleanup()

    def jobs(self, *lines):
        f = self.run_dir / "jobs.txt"
        f.write_text("# comment\n\n" + "\n".join(lines) + "\n")
        return f

    def keep(self, jobs):
        r = subprocess.run(["bash", str(KEEPER), str(self.run_dir), str(jobs)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def wait_pid(self, name, old=None):
        p = self.run_dir / name / "supervisor.pid"
        for _ in range(100):
            if p.exists():
                txt = p.read_text().strip()
                if txt and txt != old:
                    return int(txt)
            time.sleep(0.05)
        self.fail(f"{name} never wrote a new supervisor.pid")

    def alive(self, pid):
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False

    def starts(self, name):
        f = self.run_dir / name / "starts.log"
        return f.read_text().splitlines() if f.exists() else []

    def test_starts_missing_then_leaves_alive_alone(self):
        jobs = self.jobs("a ./fake-sup.sh a 100 --x 1")
        self.keep(jobs)
        pid = self.wait_pid("a")
        self.assertTrue(self.alive(pid))
        self.keep(jobs)
        time.sleep(0.3)
        self.assertEqual(len(self.starts("a")), 1, "a live supervisor must not be started twice")
        self.assertEqual(self.starts("a")[0], "start a 100 --x 1")

    def test_restarts_after_kill_by_pid(self):
        jobs = self.jobs("a ./fake-sup.sh a 100")
        self.keep(jobs)
        pid = self.wait_pid("a")
        os.kill(pid, 15)
        for _ in range(100):
            if not self.alive(pid):
                break
            time.sleep(0.05)
        r = self.keep(jobs)
        new = self.wait_pid("a", old=str(pid))
        self.assertNotEqual(new, pid)
        self.assertTrue(self.alive(new))
        self.assertIn("restart a", (self.run_dir / "keeper.log").read_text())
        self.assertEqual(len(self.starts("a")), 2, r.stdout)

    def test_reused_pid_of_other_program_counts_as_dead(self):
        (self.run_dir / "a").mkdir()
        (self.run_dir / "a" / "supervisor.pid").write_text(str(os.getpid()))  # alive, but not a supervisor
        self.keep(self.jobs("a ./fake-sup.sh a 100"))
        self.wait_pid("a", old=str(os.getpid()))
        self.assertEqual(len(self.starts("a")), 1)

    def test_restart_while_another_run_is_alive(self):
        # launched runs must not inherit the keeper's lock, or every later pass silently does nothing
        jobs = self.jobs("a ./fake-sup.sh a 1", "b ./fake-sup.sh b 2")
        self.keep(jobs)
        pid_a = self.wait_pid("a")
        self.wait_pid("b")
        os.kill(pid_a, 15)
        for _ in range(100):
            if not self.alive(pid_a):
                break
            time.sleep(0.05)
        self.keep(jobs)
        self.wait_pid("a", old=str(pid_a))
        self.assertEqual(len(self.starts("a")), 2)
        self.assertEqual(len(self.starts("b")), 1)

    def test_env_prefixed_command_is_not_started_twice(self):
        # real jobs lines start with "env VAR=..."; the identity check must look for the script, not "env"
        jobs = self.jobs("a env FMG_X=1 FMG_Y=2 ./fake-sup.sh a 100")
        self.keep(jobs)
        self.wait_pid("a")
        self.keep(jobs)
        time.sleep(0.3)
        self.assertEqual(self.starts("a"), ["start a 100"])

    def test_stopped_run_is_skipped(self):
        (self.run_dir / "b").mkdir()
        (self.run_dir / "b" / "STOPPED").write_text("dropped\n")
        self.keep(self.jobs("b ./fake-sup.sh b 5"))
        time.sleep(0.3)
        self.assertEqual(self.starts("b"), [])


if __name__ == "__main__":
    unittest.main()
