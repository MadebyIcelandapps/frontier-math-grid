from pathlib import Path
import itertools as it
import json
import hashlib
from collections import Counter

seed=(Path(__file__).resolve().parents[1]/"data"/"exoo42.g6").read_bytes().strip()
n=seed[0]-63
assert n==42 and len(seed)==145
edge=list(it.combinations(range(n),2))
lookup={e:k for k,e in enumerate(edge)}
m=len(edge)
bits=[-1]*m
for p,(i,j) in enumerate((i,j) for j in range(n) for i in range(j)):
    bits[lookup[i,j]]=((seed[1+p//6]-63)>>(5-p%6))&1
assert -1 not in bits
bm=[1<<i for i in range(m)]
single_blocked=set()
allow_second=[(1<<m)-1]*m
forbidden_two=[0]*m
hist=Counter()
for a,b,c,d,e in it.combinations(range(n),5):
    es=(lookup[a,b],lookup[a,c],lookup[a,d],lookup[a,e],lookup[b,c],lookup[b,d],lookup[b,e],lookup[c,d],lookup[c,e],lookup[d,e])
    w=sum(bits[k] for k in es)
    hist[w]+=1
    if w not in (1,2,8,9): continue
    opposite=0 if w>5 else 1
    minority=[k for k in es if bits[k]==opposite]
    if len(minority)==1:
        x,=minority
        single_blocked.add(x)
        allow_second[x]&=sum(bm[k] for k in es if k!=x)
    else:
        x,y=minority
        forbidden_two[x]|=bm[y]
        forbidden_two[y]|=bm[x]
assert hist[0]==hist[10]==0 and sum(hist.values())==850668
case=1+m
keep=[0]+[i+1 for i in range(m) if i not in single_blocked]
for x,y in it.combinations(range(m),2):
    if (allow_second[x]&bm[y] and allow_second[y]&bm[x] and not forbidden_two[x]&bm[y]):
        keep.append(case)
    case+=1
assert case==371092
print(json.dumps(dict(seed_sha256=hashlib.sha256(seed).hexdigest(),checked_cases=case,core_histogram=hist,survivors=keep)))
