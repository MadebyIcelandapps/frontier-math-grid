"""Replay the fixed pilot schedule with a locally built, trusted worker."""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
GROUPS = [(42,"core42",6,3,30000),(42,"random",0,3,100000),
          (43,"random",0,3,100000),(43,"core42",0,3,100000),
          (43,"core42",12,3,100000)]
SEEDS = range(1,9)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("worker",type=Path)
    a = p.parse_args()
    for n,init,perturb,noise,steps in GROUPS:
        for seed in SEEDS:
            args = [str(a.worker.resolve()), *map(str,(n,seed,steps,noise,perturb))]
            if init == "core42":
                args += [str(ROOT/"data"/"exoo42.g6")]
            row = json.loads(subprocess.check_output(args, text=True, timeout=60))
            print(json.dumps(row,separators=(",",":")),flush=True)

if __name__ == "__main__":
    main()
