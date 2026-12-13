"""Exact relabeling/complement checks against two published score-two controls."""
from collections import Counter, defaultdict
import itertools
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import grid

def control(intervals):
    lengths={1,2,7,10,12,13,14,16,18,20,21}
    removed={tuple(sorted((i,(i+1)%43))) for a,b in intervals for i in range(a,b+1)}
    graph=[0]*43
    for i,j in itertools.combinations(range(43),2):
        if min(j-i,43-j+i) in lengths and (i,j) not in removed:
            graph[i]|=1<<j
            graph[j]|=1<<i
    return graph

def isomorphism(a,b):
    """Individualize one vertex of a smallest cell, refine jointly, backtrack."""
    n=len(a)
    def classes(colors):
        out=defaultdict(list)
        for i,c in enumerate(colors):
            out[c].append(i)
        return out
    def refine(x,y):
        while True:
            label={}
            def sig(g,z):
                result=[]
                for i, adj in enumerate(g):
                    key=z[i],tuple(sorted(z[j] for j in grid.bits(adj)))
                    result.append(label.setdefault(key,len(label)))
                return result
            xx,yy=sig(a,x),sig(b,y)
            if Counter(xx)!=Counter(yy):
                return None
            if len(set(xx))==len(set(x)):
                return xx,yy
            x,y=xx,yy
    def visit(x,y):
        refined=refine(x,y)
        if refined is None:
            return None
        x,y=refined
        A,B=classes(x),classes(y)
        if len(A)==n:
            return [B[c][0] for c in x]
        _,c=min((len(v),k) for k,v in A.items() if len(v)>1)
        i=A[c][0]
        label=max(x)+1
        x[i]=label
        for j in B[c]:
            yy=y[:]; yy[j]=label
            result=visit(x,yy)
            if result is not None:
                return result
        return None
    return visit([r.bit_count() for r in a],[r.bit_count() for r in b])

def match(a,b):
    for swapped,g in enumerate((b,grid.complement(b))):
        p=isomorphism(a,g)
        if p is not None:
            assert sorted(p)==list(range(len(a)))
            for i,j in itertools.combinations(range(len(a)),2):
                assert ((a[i]>>j)&1)==((g[p[i]]>>p[j])&1)
            return swapped,p
    return None

def defects(g):
    full=(1<<len(g))-1
    return [[list(grid.bits(s)) for s in grid.cliques(t,5,full)] for t in (g,grid.complement(g))]

def main():
    controls={
        'exoo-red':control([(0,3),(9,12),(18,20),(26,29),(35,37)]),
        'molnar-blue':control([(0,3),(8,11),(17,20),(26,28),(34,37)]),
    }
    assert defects(controls['exoo-red'])==[[[16,17,18,38,39],[17,18,38,39,40]],[]]
    assert defects(controls['molnar-blue'])==[[],[[0,3,4,8,9],[3,4,8,9,12]]]
    assert match(*controls.values()) is None
    exoo,_=grid.core_data()
    rows=[json.loads(x) for x in (ROOT/'pilot/results.jsonl').read_text().splitlines()]
    for r in rows:
        n=r['n']
        if (n,r['best_bad']) not in ((42,0),(43,2)):
            continue
        graph=grid.graph6(r['graph6'].encode())
        score=sum(map(len,defects(graph)))
        assert score==r['best_bad']
        refs={'exoo42':exoo} if n==42 else controls
        hits=[]
        for name,target in refs.items():
            found=match(graph,target)
            if found is not None:
                swap,p=found
                hits.append(dict(control=name,complement=bool(swap),permutation=p))
        print(json.dumps(dict(n=n,init=r['init'],perturb=r['perturb'],seed=r['seed'],
                              score=score,matches=hits),separators=(',',':')))

if __name__=='__main__':
    main()
