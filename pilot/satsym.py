"""SAT search for 2-colourings of K_n fixed by a symmetry sigma of order p (default 2), with no monochromatic K_k.

Layout (same as symsearch and involution_starts.py): vertices 0..F-1 are fixed, then pairs (F+2b, F+2b+1)
are swapped. One boolean per edge orbit under sigma (true = red); at n=43, F=1 that is 462 variables instead
of 903. For every k-set S, its edge orbits must not be all red and not all blue: two clauses per distinct
orbit set (k-sets with the same orbit set, e.g. S and sigma(S), share them; the count is kept as a weight).

    PYTHONPATH=~/data/frontier-math-grid/pylib python3 pilot/satsym.py --n 43 --fixed 1 --time-limit 3600

prints one JSON line: status SAT (with graph6, verified by direct count), UNSAT (no such colouring exists
for this n, F: complete for this symmetric space only) or UNKNOWN (time limit).
A SAT answer is always re-checked by counting every k-set directly before it is reported.
"""
import argparse
import itertools
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


class Space:
    """Colourings fixed by sigma of the given order: vertices 0..F-1 fixed, then cycles
    (F+p*b, ..., F+p*b+p-1) with sigma(F+p*b+j) = F+p*b+(j+1) mod p. order=2 is the involution layout."""

    def __init__(self, n, fixed, order=2):
        if order < 2:
            raise ValueError("order must be >= 2")
        if fixed < 0 or (n - fixed) % order:
            raise ValueError("n - fixed must be a non-negative multiple of order")
        self.n, self.fixed, self.order = n, fixed, order
        p = order
        self.sigma = list(range(fixed)) + [fixed + (v - fixed) // p * p + ((v - fixed) % p + 1) % p
                                           for v in range(fixed, n)]
        self.orbit = [[-1] * n for _ in range(n)]
        self.reps = []
        for u, v in itertools.combinations(range(n), 2):
            if self.orbit[u][v] >= 0:
                continue
            i = len(self.reps)
            self.reps.append((u, v))
            a, b = u, v
            for _ in range(p):
                self.orbit[a][b] = self.orbit[b][a] = i
                a, b = self.sigma[a], self.sigma[b]
        self.num_orbits = len(self.reps)

    def to_adj(self, val):
        """val[i] true = orbit i red. Returns adjacency bitmasks of the red graph."""
        adj = [0] * self.n
        for u, v in itertools.combinations(range(self.n), 2):
            if val[self.orbit[u][v]]:
                adj[u] |= 1 << v
                adj[v] |= 1 << u
        return adj

    def from_adj(self, adj):
        """Orbit values of a sigma-invariant red graph; ValueError if it is not invariant."""
        val = [None] * self.num_orbits
        for u, v in itertools.combinations(range(self.n), 2):
            x = bool((adj[u] >> v) & 1)
            i = self.orbit[u][v]
            if val[i] is None:
                val[i] = x
            elif val[i] != x:
                raise ValueError(f"graph is not invariant under sigma (edge {u},{v})")
        return val


def clauses(space, k):
    """{tuple of 0-based orbit ids: number of k-sets with exactly that orbit set}."""
    out = {}
    orb = space.orbit
    for s in itertools.combinations(range(space.n), k):
        key = tuple(sorted({orb[u][v] for u, v in itertools.combinations(s, 2)}))
        out[key] = out.get(key, 0) + 1
    return out


def weighted_violations(cl, val):
    """Number of monochromatic k-sets for orbit values val (sum of weights of violated clause pairs)."""
    total = 0
    for key, w in cl.items():
        first = val[key[0]]
        if all(val[i] == first for i in key):
            total += w
    return total


def _run_solver(cl, num_orbits, phases, solver_name, conn):
    """Child process: returns ("SAT", model values) or ("UNSAT", None) through conn."""
    from pysat.solvers import Solver

    with Solver(name=solver_name) as s:
        for key in cl:
            s.add_clause([i + 1 for i in key])
            s.add_clause([-(i + 1) for i in key])
        s.add_clause([1])  # swapping colours maps solutions to solutions, so orbit 0 can be red
        if phases is not None:
            s.set_phases([(i + 1) if x else -(i + 1) for i, x in enumerate(phases)])
        if s.solve():
            val = [False] * num_orbits
            for lit in s.get_model():
                if 0 < abs(lit) <= num_orbits:
                    val[abs(lit) - 1] = lit > 0
            conn.send(("SAT", val))
        else:
            conn.send(("UNSAT", None))
    conn.close()


def solve(n, fixed, k, time_limit=None, phases=None, solver_name="cadical195", order=2):
    """The solver runs in a child process, stopped (by its own PID) at time_limit: CaDiCaL in python-sat
    cannot be interrupted, so a thread timer would never fire (status then UNKNOWN)."""
    import multiprocessing as mp

    sp = Space(n, fixed, order)
    cl = clauses(sp, k)
    t0 = time.time()
    ctx = mp.get_context("fork")
    recv, send = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_run_solver, args=(cl, sp.num_orbits, phases, solver_name, send), daemon=True)
    child.start()
    send.close()
    msg = None
    if recv.poll(time_limit):
        try:
            msg = recv.recv()
        except EOFError:  # the solver process died without an answer: say so, never report it as UNKNOWN
            msg = ("ERROR", None)
    if msg is None:
        child.terminate()  # the child we just started, by PID
    child.join(10)
    if child.is_alive():
        child.kill()
        child.join()
    out = {"n": n, "fixed": fixed, "order": order, "k": k, "orbits": sp.num_orbits, "clause_pairs": len(cl),
           "solver": solver_name, "seconds": round(time.time() - t0, 3)}
    if msg is None:
        out["status"] = "UNKNOWN"
    elif msg[0] in ("UNSAT", "ERROR"):
        out["status"] = msg[0]
        if msg[0] == "ERROR":
            out["exitcode"] = child.exitcode
    else:
        adj = sp.to_adj(msg[1])
        out["status"] = "SAT"
        out["adj"] = adj
        out["mono_count_check"] = direct_mono_count(adj, n, k)
        if out["mono_count_check"] != 0:
            out["status"] = "SAT_BUT_CHECK_FAILED"
    return out


def direct_mono_count(adj, n, k):
    """Counts monochromatic k-sets directly from the graph, independent of the encoding."""
    c = 0
    for s in itertools.combinations(range(n), k):
        first = (adj[s[0]] >> s[1]) & 1
        if all(((adj[u] >> v) & 1) == first for u, v in itertools.combinations(s, 2)):
            c += 1
    return c


def should_alert(r):
    """True only for a checked 0-conflict answer to the real question (n=43, k=5). Controls such as R(4,4) at
    n=17 must never reach the alert path: it rings Helgi."""
    return (r.get("n") == 43 and r.get("k") == 5 and r.get("status") == "SAT"
            and r.get("mono_count_check") == 0)


def send_alert(r, notify_cmd, run_name, proof):
    """Runs notify_cmd (run/notify.sh) with the FMGRID_* env it reads, only when should_alert(r).
    Returns True when it was sent."""
    import os
    import subprocess

    if not notify_cmd or not should_alert(r):
        return False
    env = dict(os.environ, FMGRID_ALERT_CLASS="ZERO", FMGRID_ALERT_BAD="0", FMGRID_RUN_NAME=run_name,
               FMGRID_ALERT_JSON=proof)
    subprocess.run([notify_cmd], env=env, check=False)
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=43)
    ap.add_argument("--fixed", type=int, default=1)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--order", type=int, default=2, help="order of the symmetry sigma (2 = involution)")
    ap.add_argument("--time-limit", type=float, default=None, help="seconds; UNKNOWN when reached")
    ap.add_argument("--solver", default="cadical195")
    ap.add_argument("--phases-file", help="graph6 file; line --phases-line (sigma-invariant) sets the initial phases")
    ap.add_argument("--phases-line", type=int, default=0)
    ap.add_argument("--out", help="append the JSON line here too")
    ap.add_argument("--notify-cmd", help="alert command (run/notify.sh); called only for a checked n=43, k=5 SAT")
    ap.add_argument("--run-name", default="sat")
    a = ap.parse_args()
    import verify_seeds

    phases = None
    if a.phases_file:
        lines = [x.strip() for x in Path(a.phases_file).read_text().splitlines() if x.strip()]
        phases = Space(a.n, a.fixed, a.order).from_adj(
            verify_seeds.decode_graph6(lines[a.phases_line], expected_n=a.n))
    r = solve(a.n, a.fixed, a.k, a.time_limit, phases, a.solver, a.order)
    adj = r.pop("adj", None)
    if adj is not None:
        r["graph6"] = verify_seeds.encode_graph6(adj)
    r["ts_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if a.phases_file:
        r["phases"] = f"{a.phases_file}:{a.phases_line}"
    line = json.dumps(r)
    print(line, flush=True)
    if a.out:
        with open(a.out, "a") as f:
            f.write(line + "\n")
    send_alert(r, a.notify_cmd, a.run_name, a.out or line)


if __name__ == "__main__":
    main()
