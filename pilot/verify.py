"""Count every monochromatic five-set independently of the C++ search."""
import argparse
import itertools
import json
from pathlib import Path

def audit(record):
    g = record["graph6"]
    n = record["n"]
    m = n * (n - 1) // 2
    if (record["schema"] != "fmgrid-direct-v1" or type(n) is not int
        or not 5 <= n <= 43 or len(g) != 1 + (m + 5) // 6
        or ord(g[0]) != 63 + n or any(not 63 <= ord(c) <= 126 for c in g)):
        raise ValueError("invalid result or graph6")
    if m % 6 and (ord(g[-1])-63) & ((1 << (6-m%6))-1):
        raise ValueError("nonzero graph6 padding")
    edges = [[0]*n for _ in range(n)]
    degree = [0]*n
    for k, (i, j) in enumerate((i, j) for j in range(n) for i in range(j)):
        c = ((ord(g[1+k//6])-63) >> (5-k%6)) & 1
        edges[i][j] = c
        degree[i] += c
        degree[j] += c
    # Fast early exits inside an explicit combination scan, not clique recursion.
    score = 0
    for a,b,c,d,e in itertools.combinations(range(n),5):
        z = edges[a][b]
        if (edges[a][c] == edges[b][c] == z
            and edges[a][d] == edges[b][d] == edges[c][d] == z
            and edges[a][e] == edges[b][e] == edges[c][e] == edges[d][e] == z):
            score += 1
    if type(record["best_bad"]) is not int or score != record["best_bad"]:
        raise ValueError(f"claimed {record['best_bad']} conflicts but found {score}")
    # Unequal signatures prove distinctness up to relabeling and complement.
    signature = min(tuple(sorted(degree)), tuple(sorted(n-1-d for d in degree)))
    return score, signature

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    args = p.parse_args()
    records = [json.loads(line) for line in args.input.read_text().splitlines() if line.strip()]
    if not records:
        p.error("expected at least one record")
    groups = {}
    for row in records:
        score, sig = audit(row)
        key = (row["n"], row["init"], row["perturb"], row["noise_pct"])
        groups.setdefault(key, []).append((score, sig, row))
    for key, rows in sorted(groups.items()):
        print(key, "runs:",len(rows),"valid:",sum(s==0 for s,_,_ in rows),
              "best:",min(s for s,_,_ in rows), "scores:",sorted(s for s,_,_ in rows),
              "distinct degree signatures:",len({sig for _,sig,_ in rows}))
    for n in sorted({row["n"] for row in records}):
        rows = [item for group in groups.values() for item in group if item[2]["n"]==n]
        best = min(s for s,_,_ in rows)
        print(n, "best",best,"signatures among ties",len({sig for s,sig,_ in rows if s==best}))
if __name__ == "__main__":
    main()
