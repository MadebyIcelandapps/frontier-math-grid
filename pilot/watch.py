"""Tail DIR/candidates.jsonl, run pilot/novelty.py on each graph, and emit alerts."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

PILOT_DIR = Path(__file__).resolve().parent
if str(PILOT_DIR) not in sys.path:
    sys.path.insert(0, str(PILOT_DIR))

import novelty
import verify_seeds

ALERT_CLASSES = ("ZERO", "ONE", "NEW_TWO")
ALERT_FILE_RE = re.compile(r"^ALERT-(\d+)\.json$")
CLAIM_TEXT = {
    "ZERO": "Verified R(5,5) >= 44 witness (0 monochromatic 5-sets)",
    "ONE": "1-conflict 43-vertex graph",
    "NEW_TWO": "New 2-conflict 43-vertex graph not isomorphic to known controls",
}


def utc_now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def existing_alert_state(out_dir):
    """Scan existing DIR/ALERT-<n>.json files so restarts keep IDs monotonic and avoid duplicate alerts."""
    out_dir = Path(out_dir)
    max_id = 0
    alerted_keys = set()
    if not out_dir.exists():
        return 1, alerted_keys
    for p in out_dir.iterdir():
        m = ALERT_FILE_RE.match(p.name)
        if not m or not p.is_file():
            continue
        max_id = max(max_id, int(m.group(1)))
        data = json.loads(p.read_text(encoding="utf-8"))
        key = data.get("proof", {}).get("canonical_key")
        if key:
            alerted_keys.add(key)
    return max_id + 1, alerted_keys


class Watcher:
    """Tail candidates.jsonl, verify novelty, append verified.jsonl, and alert on discoveries."""

    def __init__(
        self,
        out_dir,
        controls,
        notify_cmd=None,
        expected_n=43,
        poll_interval=1.0,
        notify_timeout=30.0,
    ):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.candidates_path = self.out_dir / "candidates.jsonl"
        self.verified_path = self.out_dir / "verified.jsonl"
        self.alert_text_path = self.out_dir / "ALERT"
        self.controls = dict(controls)
        self.control_names = sorted(set(self.controls.values()))
        self.notify_cmd = notify_cmd
        self.expected_n = expected_n
        self.poll_interval = float(poll_interval)
        self.notify_timeout = float(notify_timeout)
        if self.notify_timeout <= 0:
            raise ValueError("notify_timeout must be > 0")
        self.offset = 0
        self.next_alert_id, self.alerted_keys = existing_alert_state(self.out_dir)

    def _append_jsonl(self, path, obj):
        line = json.dumps(obj, separators=(",", ":")) + "\n"
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()

    def _emit_alert(self, res, rec):
        cls = res["classification"]
        canon_key = res["canonical_key"]
        if cls != "ZERO" and canon_key is not None and canon_key in self.alerted_keys:
            return None

        # Run full C(n,5) brute-force verification on every alerted graph before writing proof.
        if not res["brute_force_verified"]:
            adj = verify_seeds.decode_graph6(res["graph6"], expected_n=self.expected_n)
            bf_red, bf_blue = novelty.brute_force_count_mono_k5(adj)
            if (bf_red, bf_blue) != (res["red_bad"], res["blue_bad"]):
                raise RuntimeError(
                    f"brute-force mismatch on alert: ({res['red_bad']},{res['blue_bad']}) vs ({bf_red},{bf_blue})"
                )
            res["brute_force_verified"] = True

        alert_id = self.next_alert_id
        self.next_alert_id += 1
        if canon_key is not None:
            self.alerted_keys.add(canon_key)

        ts = utc_now_iso()
        alert_json_path = self.out_dir / f"ALERT-{alert_id}.json"
        payload = {
            "alert_id": alert_id,
            "ts_utc": ts,
            "classification": cls,
            "claim": CLAIM_TEXT[cls],
            "graph6": res["graph6"],
            "n": res["n"],
            "counts": {
                "total_bad": res["total_bad"],
                "red_bad": res["red_bad"],
                "blue_bad": res["blue_bad"],
            },
            "proof": {
                "independent_verifier": "pilot/novelty.py",
                "brute_force_verified": res["brute_force_verified"],
                "red_k5": res["red_k5"],
                "blue_k5": res["blue_k5"],
                "canonical_key": canon_key,
                "controls_checked": self.control_names,
                "matched_control": res["matched_control"],
            },
            "source": {
                "schema": rec.get("schema"),
                "seed": rec.get("seed"),
                "claimed_bad": rec.get("best_bad"),
                "count_matches_claim": res["count_matches_claim"],
                "threads_note": rec.get("threads_note"),
            },
        }
        tmp_path = self.out_dir / f".ALERT-{alert_id}.json.tmp"
        tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, alert_json_path)

        text_entry = (
            f"[{ts}] ALERT-{alert_id} {cls}: "
            f"n={res['n']} total_bad={res['total_bad']} "
            f"(red={res['red_bad']}, blue={res['blue_bad']}) "
            f"seed={rec.get('seed')} "
            f"json={alert_json_path.name} "
            f"graph6={res['graph6']}\n"
        )
        with self.alert_text_path.open("a", encoding="utf-8") as f:
            f.write(text_entry)
            f.flush()

        if self.notify_cmd:
            env = os.environ.copy()
            env["FMGRID_ALERT_ID"] = str(alert_id)
            env["FMGRID_ALERT_CLASS"] = cls
            env["FMGRID_ALERT_BAD"] = str(res["total_bad"])
            env["FMGRID_ALERT_JSON"] = str(alert_json_path.resolve())
            env["FMGRID_ALERT_TXT"] = str(self.alert_text_path.resolve())
            env["FMGRID_ALERT_GRAPH6"] = res["graph6"]
            try:
                subprocess.run(
                    self.notify_cmd,
                    shell=True,
                    env=env,
                    timeout=self.notify_timeout,
                    check=False,
                )
            except (subprocess.TimeoutExpired, OSError) as exc:
                print(
                    f"watch.py: warning: notify-cmd failed for ALERT-{alert_id}: {exc}",
                    file=sys.stderr,
                )

        return alert_json_path

    def process_line(self, raw_line):
        rec = json.loads(raw_line)
        if "graph6" not in rec:
            raise ValueError("candidate record missing graph6 field")
        res = novelty.analyze_candidate(
            rec["graph6"],
            self.controls,
            claimed_bad=rec.get("best_bad"),
            expected_n=self.expected_n,
            verify_bruteforce=False,
        )
        alert_path = None
        if res["classification"] in ALERT_CLASSES:
            alert_path = self._emit_alert(res, rec)

        verified_row = {
            "ts_utc": utc_now_iso(),
            "classification": res["classification"],
            "graph6": res["graph6"],
            "n": res["n"],
            "total_bad": res["total_bad"],
            "red_bad": res["red_bad"],
            "blue_bad": res["blue_bad"],
            "matched_control": res["matched_control"],
            "canonical_key": res["canonical_key"],
            "brute_force_verified": res["brute_force_verified"],
            "seed": rec.get("seed"),
            "claimed_bad": rec.get("best_bad"),
            "count_matches_claim": res["count_matches_claim"],
            "source_schema": rec.get("schema"),
            "threads_note": rec.get("threads_note"),
            "alert_file": alert_path.name if alert_path is not None else None,
        }
        self._append_jsonl(self.verified_path, verified_row)
        return verified_row

    def poll_once(self):
        """Process all newly appended complete lines from DIR/candidates.jsonl."""
        if not self.candidates_path.exists():
            return 0
        size = self.candidates_path.stat().st_size
        if size < self.offset:
            self.offset = 0
        if size == self.offset:
            return 0
        with self.candidates_path.open("rb") as f:
            f.seek(self.offset)
            chunk = f.read()
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            return 0
        complete = chunk[: last_nl + 1]
        processed = 0
        for raw_line in complete.splitlines(keepends=True):
            s = raw_line.decode("utf-8").strip()
            if s:
                self.process_line(s)
                processed += 1
            self.offset += len(raw_line)
        return processed

    def run_forever(self, should_stop):
        while not should_stop():
            count = self.poll_once()
            if count == 0:
                end = time.monotonic() + self.poll_interval
                while not should_stop() and time.monotonic() < end:
                    time.sleep(min(0.2, max(0.0, end - time.monotonic())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "dir_pos",
        nargs="?",
        type=Path,
        help="Run directory containing candidates.jsonl",
    )
    parser.add_argument(
        "--dir",
        dest="dir_opt",
        type=Path,
        help="Run directory containing candidates.jsonl (alternative to positional)",
    )
    parser.add_argument(
        "--notify-cmd",
        default=None,
        help="Optional shell command called on ZERO/ONE/NEW_TWO alerts (details in FMGRID_ALERT_* env vars)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=1.0,
        help="Seconds between file polls when idle (default 1.0)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process all currently available lines in candidates.jsonl and exit",
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=novelty.DEFAULT_RESULTS,
        help="Path to pilot/results.jsonl for known controls",
    )
    parser.add_argument(
        "--matches",
        type=Path,
        default=novelty.DEFAULT_MATCHES,
        help="Path to pilot/control-matches.jsonl for known controls",
    )
    args = parser.parse_args()
    if (args.dir_pos is None) == (args.dir_opt is None):
        parser.error("specify run directory either positionally or with --dir")
    if args.poll_interval <= 0:
        parser.error("--poll-interval must be > 0")
    out_dir = args.dir_pos if args.dir_pos is not None else args.dir_opt

    stop = False

    def handle_sig(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    controls = novelty.load_controls(args.results, args.matches)
    watcher = Watcher(
        out_dir=out_dir,
        controls=controls,
        notify_cmd=args.notify_cmd,
        expected_n=43,
        poll_interval=args.poll_interval,
    )
    if args.once:
        watcher.poll_once()
    else:
        watcher.run_forever(lambda: stop)


if __name__ == "__main__":
    main()
