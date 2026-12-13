"""Check catalogue certificates against externally sourced graph6 data."""
import argparse
import csv
import hashlib
import itertools as it
import json
from pathlib import Path
import string
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import grid

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("catalogue",type=Path)
    p.add_argument("exact_three_output",type=Path, help="stdout from benchmark/triples.cpp")
    args=p.parse_args()
    raw=args.catalogue.read_bytes()
    expected="067902e853d87b49bcef0d1d4c0e3bbadd238ee18bc65341b079a3ca4780eccb"
    if hashlib.sha256(raw).hexdigest()!=expected:
        p.error("catalogue hash differs; check source and ordering")
    cat=[grid.graph6(row) for row in raw.splitlines() if row.strip() and row.strip()!=b">>graph6<<"]
    assert len(cat)==328 and all(len(g)==42 for g in cat)
    alphabet=string.digits+string.ascii_uppercase+string.ascii_lowercase
    g,fp=grid.core_data()
    files=ROOT/"benchmark"
    radius=json.loads((files/"recount.json").read_text())
    assert fp==radius["seed_sha256"]
    tasks=[
        ("radius-two", {int(i):grid.mutated(g,int(i)) for i in radius["survivors"]}),
        ("triples", {tuple(map(int,r)):None for r in csv.reader(args.exact_three_output.open())}),
    ]
    for name, targets in tasks:
        seen=set(); catalogue_ids=set()
        for row in csv.reader((files/(name+"-mappings.csv")).open()):
            *edges,line,code=row
            key=int(edges[0]) if name=="radius-two" else tuple(map(int,edges))
            assert key in targets and key not in seen
            seen.add(key)
            core=targets[key]
            if core is None:
                core=g[:]
                for k in key:
                    i,j=grid.EDGES[k]
                    core[i]^=1<<j
                    core[j]^=1<<i
            line=int(line)
            assert 1<=abs(line)<=len(cat)
            mapped=cat[abs(line)-1]
            catalogue_ids.add(abs(line))
            perm=list(map(alphabet.index,code))
            assert sorted(perm)==list(range(42))
            for i,j in grid.EDGES:
                assert (core[i]>>j)&1 == ((mapped[perm[i]]>>perm[j])&1)^(line<0)
        assert seen==set(targets)
        print(name,len(seen),"certificates;",len(catalogue_ids),"catalogue entries modulo complement")

if __name__=="__main__":
    main()
