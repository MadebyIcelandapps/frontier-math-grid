"""Independent 5-set verifier and canonical-form novelty classifier for 43-vertex candidates.

Control set construction:
The known 2-conflict controls (Exoo-derived "exoo-red" and Molnar-derived "molnar-blue")
are built directly from the verified pilot runs in pilot/results.jsonl paired with their
audited match records in pilot/control-matches.jsonl:
  1. Index every n=43, best_bad=2 record from pilot/results.jsonl by (n, init, perturb, seed).
  2. Read every n=43, score=2 record from pilot/control-matches.jsonl and look up its graph6.
  3. Verify each graph independently has exactly 2 monochromatic 5-sets.
  4. Compute its canonical key under vertex relabeling AND color swap:
       min(canonical_graph6(G), canonical_graph6(complement(G))).
  5. Confirm every graph matched to the same control name yields the identical canonical key,
     and that distinct control names yield distinct canonical keys.
"""
import argparse
import itertools
import json
from pathlib import Path
import sys

PILOT_DIR = Path(__file__).resolve().parent
ROOT = PILOT_DIR.parent
if str(PILOT_DIR) not in sys.path:
    sys.path.insert(0, str(PILOT_DIR))

import verify_seeds

DEFAULT_RESULTS = PILOT_DIR / "results.jsonl"
DEFAULT_MATCHES = PILOT_DIR / "control-matches.jsonl"


def enumerate_k5(adj):
    """Return a sorted list of all 5-clique vertex 5-tuples in adj."""
    n = len(adj)
    if n < 5:
        return []
    full = (1 << n) - 1
    out = []
    for i in range(n - 4):
        m1 = adj[i] & (full ^ ((1 << (i + 1)) - 1))
        while m1:
            b1 = m1 & -m1
            m1 ^= b1
            j = b1.bit_length() - 1
            m2 = m1 & adj[j]
            while m2:
                b2 = m2 & -m2
                m2 ^= b2
                k = b2.bit_length() - 1
                m3 = m2 & adj[k]
                while m3 & (m3 - 1):
                    b3 = m3 & -m3
                    m3 ^= b3
                    l = b3.bit_length() - 1
                    m4 = m3 & adj[l]
                    while m4:
                        b4 = m4 & -m4
                        m4 ^= b4
                        m = b4.bit_length() - 1
                        out.append((i, j, k, l, m))
    return out


def enumerate_mono_k5(adj):
    """Return (red_k5_tuples, blue_k5_tuples) counted independently by direct enumeration."""
    return enumerate_k5(adj), enumerate_k5(verify_seeds.complement(adj))


def brute_force_count_mono_k5(adj):
    """Independent brute-force scan over all C(n, 5) five-vertex subsets."""
    n = len(adj)
    red = 0
    blue = 0
    for a, b, c, d, e in itertools.combinations(range(n), 5):
        ra = adj[a]
        rb = adj[b]
        rc = adj[c]
        rd = adj[d]
        z = (ra >> b) & 1
        if (
            ((ra >> c) & 1) == z
            and ((rb >> c) & 1) == z
            and ((ra >> d) & 1) == z
            and ((rb >> d) & 1) == z
            and ((rc >> d) & 1) == z
            and ((ra >> e) & 1) == z
            and ((rb >> e) & 1) == z
            and ((rc >> e) & 1) == z
            and ((rd >> e) & 1) == z
        ):
            if z:
                red += 1
            else:
                blue += 1
    return red, blue


def relabel(adj, perm):
    """Return graph H where vertex perm[u] in H corresponds to vertex u in adj."""
    n = len(adj)
    if len(perm) != n or sorted(perm) != list(range(n)):
        raise ValueError("perm must be a permutation of range(n)")
    out = [0] * n
    for u in range(n):
        nu = perm[u]
        mask = adj[u]
        while mask:
            b = mask & -mask
            mask ^= b
            v = b.bit_length() - 1
            out[nu] |= 1 << perm[v]
    return out


def _refine(adj, cells):
    """Equitable 1-WL color refinement in label-independent canonical order."""
    n = len(adj)
    while True:
        masks = []
        for cell in cells:
            m = 0
            for v in cell:
                m |= 1 << v
            masks.append(m)
        new_cells = []
        changed = False
        for cell in cells:
            if len(cell) == 1:
                new_cells.append(cell)
                continue
            buckets = {}
            for v in cell:
                av = adj[v]
                sig = tuple((av & m).bit_count() for m in masks)
                buckets.setdefault(sig, []).append(v)
            if len(buckets) == 1:
                new_cells.append(cell)
            else:
                changed = True
                for sig in sorted(buckets):
                    new_cells.append(buckets[sig])
        cells = new_cells
        if not changed or len(cells) == n:
            return cells


def _certificate(adj, order):
    """Pack upper-triangular adjacency bits in graph6 order under vertex ordering."""
    code = 0
    for j in range(1, len(order)):
        row = adj[order[j]]
        for i in range(j):
            code = (code << 1) | ((row >> order[i]) & 1)
    return code


def _code_to_graph6(n, code):
    """Convert an order-n upper-triangular adjacency integer into a graph6 string."""
    if not 1 <= n <= 62:
        raise ValueError(f"unsupported graph6 order {n}")
    m = n * (n - 1) // 2
    pad = (6 - (m % 6)) % 6
    padded = code << pad
    num_chars = (m + 5) // 6
    chars = [chr(63 + n)]
    for idx in range(num_chars - 1, -1, -1):
        chars.append(chr(63 + ((padded >> (6 * idx)) & 63)))
    return "".join(chars)


def _backjump_level(phi, ref_path, path):
    """Return divergence depth k only if phi fixes path[:k] and maps ref_path[k] -> path[k]."""
    for k, (a, b) in enumerate(zip(ref_path, path)):
        if a != b:
            if all(phi[ref_path[i]] == path[i] for i in range(k + 1)):
                return k
            return None
    return None


def canonical_labeling(adj):
    """Compute a canonical vertex ordering and adjacency certificate.

    Uses equitable color refinement + individualisation backtracking with
    exact partition-trace pruning and automorphism-orbit pruning/backjumping.
    """
    n = len(adj)
    if n <= 1:
        return list(range(n)), 0

    best_invs = None
    best_code = None
    best_order = None
    best_path = None
    first_code = None
    first_order = None
    first_path = None
    auts = []

    def record_aut(ref_order, order, ref_path, path):
        phi = [0] * n
        for u, v in zip(ref_order, order):
            phi[u] = v
        auts.append(phi)
        return _backjump_level(phi, ref_path, path)

    def dfs(cells, path, cur_invs):
        nonlocal best_invs, best_code, best_order, best_path
        nonlocal first_code, first_order, first_path
        cells = _refine(adj, cells)
        is_leaf = len(cells) == n
        inv = (0 if is_leaf else 1, tuple(len(c) for c in cells))
        cur_invs.append(inv)
        try:
            if best_invs is not None:
                k = min(len(cur_invs), len(best_invs))
                if cur_invs[:k] > best_invs[:k]:
                    return None
            if is_leaf:
                order = [c[0] for c in cells]
                code = _certificate(adj, order)
                if first_order is None:
                    first_code = code
                    first_order = order
                    first_path = path[:]
                    best_invs = cur_invs[:]
                    best_code = code
                    best_order = order
                    best_path = path[:]
                    return None
                if cur_invs < best_invs or (cur_invs == best_invs and code < best_code):
                    best_invs = cur_invs[:]
                    best_code = code
                    best_order = order
                    best_path = path[:]
                    return None
                if cur_invs == best_invs and code == best_code:
                    return record_aut(best_order, order, best_path, path)
                if code == first_code:
                    return record_aut(first_order, order, first_path, path)
                return None

            depth = len(path)
            target_idx = min(
                (i for i, c in enumerate(cells) if len(c) > 1),
                key=lambda i: (len(cells[i]), i),
            )
            target = cells[target_idx]
            prefix = cells[:target_idx]
            suffix = cells[target_idx + 1:]
            done = set()

            def close_orbits(seeds):
                stab = [phi for phi in auts if all(phi[w] == w for w in path)]
                if not stab:
                    return
                queue = list(seeds)
                while queue:
                    x = queue.pop()
                    for phi in stab:
                        y = phi[x]
                        if y not in done:
                            done.add(y)
                            queue.append(y)

            for v in target:
                if v in done:
                    continue
                rest = [u for u in target if u != v]
                next_cells = prefix + [[v], rest] + suffix
                path.append(v)
                aut_before = len(auts)
                bj = dfs(next_cells, path, cur_invs)
                path.pop()
                if bj is not None and bj < depth:
                    return bj
                done.add(v)
                if len(auts) > aut_before:
                    close_orbits(done)
                else:
                    close_orbits((v,))
            return None
        finally:
            cur_invs.pop()

    dfs([list(range(n))], [], [])
    return best_order, best_code


def canonical_graph6(adj):
    """Return the canonical graph6 certificate of adj under vertex relabeling."""
    _, code = canonical_labeling(adj)
    return _code_to_graph6(len(adj), code)


def canonical_key_mod_complement(adj):
    """Return the canonical certificate invariant under relabeling AND color swap."""
    c1 = canonical_graph6(adj)
    c2 = canonical_graph6(verify_seeds.complement(adj))
    return c1 if c1 <= c2 else c2


def load_controls(results_path=DEFAULT_RESULTS, matches_path=DEFAULT_MATCHES):
    """Build the known 43-vertex 2-conflict control map {canonical_key: control_name}.

    Reads pilot/results.jsonl and pilot/control-matches.jsonl, pairs each matched
    order-43 score-2 run with its graph6 record, verifies its exact conflict count,
    and checks that every run matched to a control name shares one canonical key.
    """
    results_path = Path(results_path)
    matches_path = Path(matches_path)
    by_run = {}
    for line in results_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("n") == 43 and row.get("best_bad") == 2:
            key = (row["n"], row["init"], row["perturb"], str(row["seed"]))
            by_run[key] = row["graph6"]

    name_to_key = {}
    key_to_name = {}
    for line in matches_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("n") != 43 or row.get("score") != 2:
            continue
        run_key = (row["n"], row["init"], row["perturb"], str(row["seed"]))
        if run_key not in by_run:
            raise ValueError(f"control match {run_key} missing from {results_path}")
        g6 = by_run[run_key]
        adj = verify_seeds.decode_graph6(g6, expected_n=43)
        red, blue = verify_seeds.count_mono_k5(adj)
        if red + blue != 2:
            raise ValueError(f"control {run_key} has {red + blue} conflicts, expected 2")
        canon = canonical_key_mod_complement(adj)
        for hit in row.get("matches", []):
            name = hit["control"]
            if name in name_to_key and name_to_key[name] != canon:
                raise ValueError(f"control {name} produced inconsistent canonical keys")
            if canon in key_to_name and key_to_name[canon] != name:
                raise ValueError(
                    f"controls {key_to_name[canon]} and {name} collided on canonical key"
                )
            name_to_key[name] = canon
            key_to_name[canon] = name

    if not key_to_name:
        raise ValueError("no order-43 score-2 controls found")
    return key_to_name


def analyze_candidate(
    graph6,
    controls,
    claimed_bad=None,
    expected_n=43,
    verify_bruteforce=False,
):
    """Verify monochromatic 5-sets and classify a candidate graph6 string.

    Classifications:
      ZERO      - 0 conflicts (verified R(5,5) >= 44 claim when n == 43)
      ONE       - 1 conflict
      NEW_TWO   - 2 conflicts, not isomorphic (mod complement) to any known control
      KNOWN_TWO - 2 conflicts, isomorphic (mod complement) to a known control
      OTHER     - 3 or more conflicts
    """
    adj = verify_seeds.decode_graph6(graph6, expected_n=expected_n)
    red_k5s, blue_k5s = enumerate_mono_k5(adj)
    red_bad = len(red_k5s)
    blue_bad = len(blue_k5s)
    total_bad = red_bad + blue_bad

    bf_verified = False
    if verify_bruteforce or total_bad <= 1:
        bf_red, bf_blue = brute_force_count_mono_k5(adj)
        if (bf_red, bf_blue) != (red_bad, blue_bad):
            raise RuntimeError(
                f"enumeration/bruteforce mismatch: ({red_bad},{blue_bad}) vs ({bf_red},{bf_blue})"
            )
        bf_verified = True

    canon_key = None
    matched_control = None
    if total_bad == 0:
        classification = "ZERO"
        canon_key = canonical_key_mod_complement(adj)
    elif total_bad == 1:
        classification = "ONE"
        canon_key = canonical_key_mod_complement(adj)
    elif total_bad == 2:
        canon_key = canonical_key_mod_complement(adj)
        matched_control = controls.get(canon_key)
        classification = "KNOWN_TWO" if matched_control is not None else "NEW_TWO"
    else:
        classification = "OTHER"

    count_matches_claim = None if claimed_bad is None else (claimed_bad == total_bad)
    return {
        "graph6": graph6.strip(),
        "n": len(adj),
        "classification": classification,
        "total_bad": total_bad,
        "red_bad": red_bad,
        "blue_bad": blue_bad,
        "red_k5": [list(t) for t in red_k5s],
        "blue_k5": [list(t) for t in blue_k5s],
        "matched_control": matched_control,
        "canonical_key": canon_key,
        "brute_force_verified": bf_verified,
        "claimed_bad": claimed_bad,
        "count_matches_claim": count_matches_claim,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        help="JSONL file of candidate records (with 'graph6') or plain .g6 file",
    )
    parser.add_argument("--g6", help="Single graph6 string to classify")
    parser.add_argument(
        "--results",
        type=Path,
        default=DEFAULT_RESULTS,
        help="Path to pilot/results.jsonl for building known controls",
    )
    parser.add_argument(
        "--matches",
        type=Path,
        default=DEFAULT_MATCHES,
        help="Path to pilot/control-matches.jsonl for building known controls",
    )
    parser.add_argument(
        "--brute-force",
        action="store_true",
        help="Force full C(n,5) brute-force cross-check on every candidate",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if a record's claimed best_bad disagrees with exact count",
    )
    args = parser.parse_args()
    if bool(args.input) == bool(args.g6):
        parser.error("provide either an input file or --g6")

    controls = load_controls(args.results, args.matches)
    items = []
    if args.g6:
        items.append((args.g6, None, None))
    else:
        for line in args.input.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("{"):
                rec = json.loads(s)
                if rec.get("n", 43) != 43:
                    continue
                items.append((rec["graph6"], rec.get("best_bad"), rec.get("seed")))
            else:
                items.append((s, None, None))

    for g6, claimed, seed in items:
        res = analyze_candidate(
            g6,
            controls,
            claimed_bad=claimed,
            expected_n=43,
            verify_bruteforce=args.brute_force,
        )
        if seed is not None:
            res["seed"] = seed
        if args.strict and res["count_matches_claim"] is False:
            raise SystemExit(
                f"count mismatch: claimed {claimed}, verified {res['total_bad']}"
            )
        print(json.dumps(res, separators=(",", ":")))


if __name__ == "__main__":
    main()
