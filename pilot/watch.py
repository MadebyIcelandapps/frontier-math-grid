"""Tail DIR/candidates.jsonl, run pilot/novelty.py on each graph, and emit alerts."""
import argparse
from datetime import datetime, timezone
import io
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
FINGERPRINT_LEN = 64


class VerifierMismatch(RuntimeError):
    """The brute-force C(n,5) re-count disagrees with novelty.py's fast count: a verifier bug."""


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
        compact_known=False,
    ):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.candidates_path = self.out_dir / "candidates.jsonl"
        self.verified_path = self.out_dir / "verified.jsonl"
        self.alert_text_path = self.out_dir / "ALERT"
        self.errors_path = self.out_dir / "errors.jsonl"
        self.error_text_path = self.out_dir / "ERROR"
        self.state_path = self.out_dir / "watch-state.json"
        self.heartbeat_path = self.out_dir / "watch-heartbeat.json"
        self.compact_known = bool(compact_known)
        self.controls = dict(controls)
        self.control_names = sorted(set(self.controls.values()))
        self.notify_cmd = notify_cmd
        self.expected_n = expected_n
        self.poll_interval = float(poll_interval)
        self.notify_timeout = float(notify_timeout)
        if self.notify_timeout <= 0:
            raise ValueError("notify_timeout must be > 0")
        self.offset = 0
        self.line_no = 0
        self.candidates_ino = None
        self.head_bytes = b""
        self.tail_bytes = b""
        self.stats = {"lines_processed": 0, "errors": 0, "alerts": 0, "by_class": {}}
        self._load_state()
        self.next_alert_id, self.alerted_keys = existing_alert_state(self.out_dir)

    def _write_json_atomic(self, path, obj):
        tmp = path.with_name("." + path.name + ".tmp")
        tmp.write_text(json.dumps(obj, separators=(",", ":")) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def _candidates_ino(self):
        try:
            return self.candidates_path.stat().st_ino
        except FileNotFoundError:
            return None

    def _load_state(self):
        """Resume from DIR/watch-state.json so a restart never re-verifies or re-alerts old lines."""
        if not self.state_path.exists():
            return
        st = json.loads(self.state_path.read_text(encoding="utf-8"))
        cur_ino = self._candidates_ino()
        if cur_ino is not None and st.get("candidates_ino") == cur_ino:
            self.offset = int(st.get("offset", 0))
            self.line_no = int(st.get("line_no", 0))
            self.candidates_ino = cur_ino
            head_hex = st.get("head_hex")
            tail_hex = st.get("tail_hex")
            if isinstance(head_hex, str):
                self.head_bytes = bytes.fromhex(head_hex)
            if isinstance(tail_hex, str):
                self.tail_bytes = bytes.fromhex(tail_hex)
        saved = st.get("stats")
        if isinstance(saved, dict):
            self.stats.update(saved)
            self.stats["by_class"] = dict(saved.get("by_class", {}))

    def _save_state(self):
        self._write_json_atomic(self.state_path, {
            "offset": self.offset,
            "line_no": self.line_no,
            "candidates_ino": self.candidates_ino,
            "head_hex": self.head_bytes.hex(),
            "tail_hex": self.tail_bytes.hex(),
            "stats": self.stats,
        })

    def _reset_position(self, ino):
        self.offset = 0
        self.line_no = 0
        self.candidates_ino = ino
        self.head_bytes = b""
        self.tail_bytes = b""
        self._save_state()

    def _update_fingerprint(self, raw_line):
        if self.offset < FINGERPRINT_LEN and len(self.head_bytes) == self.offset:
            need = FINGERPRINT_LEN - self.offset
            self.head_bytes += raw_line[:need]
        self.tail_bytes = (self.tail_bytes + raw_line)[-FINGERPRINT_LEN:]

    def _fingerprint_matches(self, f):
        if self.offset == 0:
            return True
        if self.head_bytes:
            if len(self.head_bytes) > self.offset:
                return False
            f.seek(0)
            if f.read(len(self.head_bytes)) != self.head_bytes:
                return False
        if self.tail_bytes:
            if len(self.tail_bytes) > self.offset:
                return False
            f.seek(self.offset - len(self.tail_bytes))
            if f.read(len(self.tail_bytes)) != self.tail_bytes:
                return False
        return True

    def _write_heartbeat(self):
        hb = {"ts_utc": utc_now_iso(), "pid": os.getpid(), "offset": self.offset}
        hb.update(self.stats)
        self._write_json_atomic(self.heartbeat_path, hb)

    def _record_error(self, line_no, raw_line, exc, kind="bad_record"):
        self.stats["errors"] += 1
        row = {
            "ts_utc": utc_now_iso(),
            "kind": kind,
            "line_no": line_no,
            "error": f"{type(exc).__name__}: {exc}",
            "line": raw_line[:2000],
        }
        self._append_jsonl(self.errors_path, row)
        with self.error_text_path.open("a", encoding="utf-8") as f:
            f.write(f"[{row['ts_utc']}] candidates.jsonl line {line_no}: {row['error']}\n")
        print(f"watch.py: error on candidates.jsonl line {line_no}: {row['error']}", file=sys.stderr)
        n = self.stats["errors"]
        # A verifier mismatch always notifies; malformed records notify on the first and every 1000th.
        if kind == "verifier_mismatch" or n == 1 or n % 1000 == 0:
            self._notify(f"ERROR line {line_no}", {
                "FMGRID_ALERT_CLASS": "ERROR",
                "FMGRID_ERROR_KIND": kind,
                "FMGRID_ERROR_COUNT": str(n),
                "FMGRID_ERROR_TEXT": row["error"],
                "FMGRID_ALERT_TXT": str(self.error_text_path.resolve()),
            })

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
                raise VerifierMismatch(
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

        self._notify(f"ALERT-{alert_id}", {
            "FMGRID_ALERT_ID": str(alert_id),
            "FMGRID_ALERT_CLASS": cls,
            "FMGRID_ALERT_BAD": str(res["total_bad"]),
            "FMGRID_ALERT_JSON": str(alert_json_path.resolve()),
            "FMGRID_ALERT_TXT": str(self.alert_text_path.resolve()),
            "FMGRID_ALERT_GRAPH6": res["graph6"],
        })
        return alert_json_path

    def _notify(self, label, extra_env):
        if not self.notify_cmd:
            return
        env = os.environ.copy()
        env.update(extra_env)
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
                f"watch.py: warning: notify-cmd failed for {label}: {exc}",
                file=sys.stderr,
            )

    def process_line(self, raw_line):
        rec = json.loads(raw_line)
        if not isinstance(rec, dict):
            raise ValueError("candidate record must be a JSON object")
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
            if alert_path is not None:
                self.stats["alerts"] += 1
        by_class = self.stats["by_class"]
        by_class[res["classification"]] = by_class.get(res["classification"], 0) + 1
        if self.compact_known and res["classification"] == "KNOWN_TWO":
            return None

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
        try:
            return self._poll_once()
        finally:
            self._write_heartbeat()

    def _poll_once(self):
        try:
            f = self.candidates_path.open("rb")
        except FileNotFoundError:
            if self.offset > 0 or self.candidates_ino is not None:
                self._reset_position(None)
            return 0
        with f:
            st = os.fstat(f.fileno())
            ino = st.st_ino
            size = st.st_size
            need_reset = (
                (self.candidates_ino is not None and ino != self.candidates_ino)
                or size < self.offset
                or not self._fingerprint_matches(f)
            )
            if need_reset:
                self._reset_position(ino)
            elif self.candidates_ino is None:
                self.candidates_ino = ino
            if size == self.offset:
                return 0
            f.seek(self.offset)
            chunk = f.read()
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            return 0
        complete = chunk[: last_nl + 1]
        processed = 0
        for raw_line in io.BytesIO(complete):
            next_line_no = self.line_no + 1
            s = raw_line.decode("utf-8", errors="replace").strip()
            if s:
                try:
                    self.process_line(s)
                except (ValueError, TypeError, KeyError) as exc:
                    # one bad line must not stop the watcher; it is logged loudly
                    self._record_error(next_line_no, s, exc)
                except VerifierMismatch as exc:
                    # deterministic: retrying would crash-loop on this line, so log it and notify every time.
                    # Other errors (OSError etc.) propagate without advancing, so a restart retries the line.
                    self._record_error(next_line_no, s, exc, kind="verifier_mismatch")
                processed += 1
                self.stats["lines_processed"] += 1
            self.line_no = next_line_no
            self._update_fingerprint(raw_line)
            self.offset += len(raw_line)
            self._save_state()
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
        "--compact-known",
        action="store_true",
        help="Do not write KNOWN_TWO rows to verified.jsonl (still counted in watch-heartbeat.json)",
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
        compact_known=args.compact_known,
    )
    if args.once:
        watcher.poll_once()
    else:
        watcher.run_forever(lambda: stop)


if __name__ == "__main__":
    main()
