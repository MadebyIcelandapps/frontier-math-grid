"""All automorphisms of a small graph (adjacency rows as int bitmasks), by plain backtracking.

Used to check which symmetries the known 43-vertex 2-conflict controls have:
    python3 pilot/automorphisms.py
prints the group size and element orders for exoo-red and molnar-blue (and their complements).
Fine for graphs with small groups or n up to about 50; not a general nauty replacement.
"""
from math import lcm
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))


def automorphisms(adj):
    """Every permutation p (as a list) with u~v iff p[u]~p[v]."""
    n = len(adj)
    nb = [{j for j in range(n) if (adj[i] >> j) & 1} for i in range(n)]
    deg = [len(s) for s in nb]
    # Necessary condition for v -> w: same degree and same multiset of neighbour degrees.
    inv = [(deg[i], tuple(sorted(deg[j] for j in nb[i]))) for i in range(n)]
    size = {k: inv.count(k) for k in set(inv)}
    order = sorted(range(n), key=lambda v: (size[inv[v]], v))
    out, img, used = [], {}, set()

    def go(k):
        if k == n:
            out.append([img[i] for i in range(n)])
            return
        v = order[k]
        for w in range(n):
            if w in used or inv[w] != inv[v]:
                continue
            if all((u in nb[v]) == (img[u] in nb[w]) for u in img):
                img[v] = w
                used.add(w)
                go(k + 1)
                del img[v]
                used.discard(w)

    go(0)
    return out


def perm_order(p):
    seen, o = set(), 1
    for i in range(len(p)):
        c, j = 0, i
        while j not in seen:
            seen.add(j)
            j = p[j]
            c += 1
        if c:
            o = lcm(o, c)
    return o


def main():
    import compare_known
    for name, iv in [("exoo-red", [(0, 3), (9, 12), (18, 20), (26, 29), (35, 37)]),
                     ("molnar-blue", [(0, 3), (8, 11), (17, 20), (26, 28), (34, 37)])]:
        g = compare_known.control(iv)
        full = (1 << 43) - 1
        comp = [full & ~g[i] & ~(1 << i) for i in range(43)]
        for label, a in (("red", g), ("blue", comp)):
            auts = automorphisms(a)
            print(name, label, "group size", len(auts), "element orders", sorted({perm_order(p) for p in auts}))


if __name__ == "__main__":
    main()
