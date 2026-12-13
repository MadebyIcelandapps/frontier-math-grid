#!/usr/bin/env python3
"""Summarise tuning dirs: per seed keep the last (final) row, count how many runs reached <=1 and 2, list other bests."""
import json,sys,collections
for d in sys.argv[1:]:
    last={}
    for l in open(d+"/candidates.jsonl"):
        if l.strip():
            r=json.loads(l); last[r["seed"]]=r
    b=collections.Counter(r["best_bad"] for r in last.values())
    n=len(last); two=b.get(2,0); le1=sum(v for k,v in b.items() if k<=1)
    rest=sorted(k for k in b if k>2)
    print(f"{d}: runs={n} reach<=1={le1} reach2={two} ({100*two/max(n,1):.0f}%) other best={rest[:6]}")
