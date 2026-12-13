"""Start graphs for symsearch's order-2 (involution) space with one fixed point at 43 vertices.

For every 42-vertex graph in a seed file that has a fixed-point-free involution, relabel it so the
involution becomes symsearch's sigma (pairs -> vertices 1+2b, 2+2b) and add a new vertex 0 with no red
edges. symsearch --extend-file then tries every symmetric way to join vertex 0 (2^21 choices).

    python3 pilot/involution_starts.py data/r55_42some.g6 > /tmp/inv-starts.g6
prints one graph6 per line; the source line number (0-based) goes to stderr as "index<TAB>graph6".
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import automorphisms  # noqa: E402
import verify_seeds  # noqa: E402


def to_sigma_layout(adj, inv, extra_fixed=0):
    """Relabel adj so involution inv becomes sigma: fixed points first (after extra_fixed new vertices,
    which get no edges), then each 2-cycle as two consecutive vertices."""
    n = len(adj)
    fixed = [v for v in range(n) if inv[v] == v]
    pairs = sorted({tuple(sorted((v, inv[v]))) for v in range(n) if inv[v] != v})
    new = {}
    for i, v in enumerate(fixed):
        new[v] = extra_fixed + i
    base = extra_fixed + len(fixed)
    for b, (x, y) in enumerate(pairs):
        new[x], new[y] = base + 2 * b, base + 2 * b + 1
    out = [0] * (n + extra_fixed)
    for u in range(n):
        for v in range(n):
            if (adj[u] >> v) & 1:
                out[new[u]] |= 1 << new[v]
    return out


def starts(path):
    """[(source index, 43-vertex graph6)] for each graph with a fixed-point-free involution."""
    rows = []
    for idx, line in enumerate(x.strip() for x in Path(path).read_text().splitlines()):
        if not line:
            continue
        adj = verify_seeds.decode_graph6(line, expected_n=42)
        inv = next((p for p in automorphisms.automorphisms(adj)
                    if automorphisms.perm_order(p) == 2 and all(p[v] != v for v in range(42))), None)
        if inv is not None:
            rows.append((idx, verify_seeds.encode_graph6(to_sigma_layout(adj, inv, extra_fixed=1))))
    return rows


def main():
    for idx, g6 in starts(sys.argv[1]):
        print(g6)
        print(f"{idx}\t{g6}", file=sys.stderr)


if __name__ == "__main__":
    main()
