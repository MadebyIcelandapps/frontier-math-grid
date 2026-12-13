import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import grid
check=json.load((Path(__file__).resolve().with_name("recount.json")).open())
keep=check["survivors"]
assert grid.core_data()[1]==check["seed_sha256"]
total=0
for sh in sorted(set(range(11)) | {c//256 for c in keep}):
    out=grid.run(sh)
    got=[r["case"] for r in out["results"] if r["status"]=="no-extension"]
    other=[r for r in out["results"] if r["status"] not in {"invalid-core","no-extension"}]
    assert got==[c for c in keep if c//256==sh] and not other,(sh,got,other)
    print(sh,len(out["results"]),got,flush=True)
    total+=len(out["results"])
print("AGREED",total,"worker cases")
