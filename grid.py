"""Two-edge neighborhoods of Exoo's (5,5;42) graph. Python 3.10+."""
import argparse
from bisect import bisect_right
import hashlib
import itertools
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
N = 42
FULL = (1 << N) - 1
EDGES = tuple(itertools.combinations(range(N), 2))
M = len(EDGES)
PAIR_OFFSETS = tuple(i * (2 * M - i - 1) // 2 for i in range(M))
TOTAL = 1 + M + PAIR_OFFSETS[-1]
BATCH = 256
TASKS = (TOTAL + BATCH - 1) // BATCH
DATA = ROOT / "data" / "exoo42.g6"


def bits(mask):
    while mask:
        b = mask & -mask
        yield b.bit_length() - 1
        mask ^= b


def graph6(data):
    data = data.strip().removeprefix(b">>graph6<<").strip()
    n = data[0] - 63
    size = n * (n - 1) // 2
    if not 1 <= n <= 62 or len(data) != 1 + (size + 5) // 6:
        raise ValueError("expected one small graph6 record")
    if any(not 63 <= c <= 126 for c in data):
        raise ValueError("bad graph6 byte")
    a = [0] * n
    p = 0
    for j in range(n):
        for i in range(j):
            if ((data[1 + p // 6] - 63) >> (5 - p % 6)) & 1:
                a[i] |= 1 << j
                a[j] |= 1 << i
            p += 1
    return a


def complement(a):
    full = (1 << len(a)) - 1
    return [full ^ r ^ (1 << i) for i, r in enumerate(a)]


def cliques(a, k, todo):
    if k == 0:
        yield 0
        return
    while todo.bit_count() >= k:
        bit = todo & -todo
        todo ^= bit
        v = bit.bit_length() - 1
        for rest in cliques(a, k - 1, todo & a[v]):
            yield bit | rest


def extension(negative, positive):
    """Avoid all-one negative clauses and all-zero positive clauses."""
    frequency = [sum(bool(c & (1 << i)) for c in negative + positive)
                 for i in range(N)]
    order = sorted(range(N), key=lambda i: (-frequency[i], i))

    def visit(yes, no):
        while True:
            y, n = yes, no
            for masks, chosen, other, forbid_yes in (
                    (negative, yes, no, True), (positive, no, yes, False)):
                for c in masks:
                    if c & other:
                        continue
                    rest = c & ~chosen
                    if not rest:
                        return None
                    if rest & (rest - 1) == 0:
                        if forbid_yes:
                            n |= rest
                        else:
                            y |= rest
            if y & n:
                return None
            if (y, n) == (yes, no):
                break
            yes, no = y, n
        if (yes | no) == FULL:
            return yes
        b = next(1 << i for i in order if not (yes | no) & (1 << i))
        w = visit(yes | b, no)
        return w if w is not None else visit(yes, no | b)

    return visit(0, 0)


def mutated(core, case):
    a = core.copy()
    if case <= M:
        indices = (case - 1,) if case else ()
    else:
        rank = case - M - 1
        p = bisect_right(PAIR_OFFSETS, rank) - 1
        q = p + 1 + rank - PAIR_OFFSETS[p]
        indices = (p, q)
    for e in indices:
        i, j = EDGES[e]
        a[i] ^= 1 << j
        a[j] ^= 1 << i
    return a


def witness_ok(core, case, near):
    """Independent brute-force check of all five-vertex subsets."""
    if type(case) is not int or not 0 <= case < TOTAL:
        return False
    if type(near) is not list or any(type(v) is not int or not 0 <= v < N for v in near):
        return False
    if near != sorted(set(near)):
        return False
    a = mutated(core, case)
    a.append(sum(1 << v for v in near))
    for v in near:
        a[v] |= 1 << N
    for group in itertools.combinations(range(N + 1), 5):
        i, j = group[:2]
        first = (a[i] >> j) & 1
        if all((a[u] >> v) & 1 == first for u, v in itertools.combinations(group, 2)):
            return False
    return True


def search(core, case):
    a = mutated(core, case)
    b = complement(a)
    if any(next(cliques(g, 5, FULL), None) is not None for g in (a, b)):
        return {"case": case, "status": "invalid-core"}
    w = extension(list(cliques(a, 4, FULL)), list(cliques(b, 4, FULL)))
    if w is None:
        return {"case": case, "status": "no-extension"}
    near = list(bits(w))
    if not witness_ok(core, case, near):
        raise RuntimeError("independent witness verification failed")
    return {"case": case, "status": "witness", "neighbors": near}


def core_data():
    data = DATA.read_bytes().strip()
    core = graph6(data)
    if len(core) != N:
        raise ValueError("expected 42 vertices")
    return core, hashlib.sha256(data).hexdigest()


def cases(shard):
    if type(shard) is not int or not 0 <= shard < TASKS:
        raise ValueError(f"shard must be between 0 and {TASKS - 1}")
    return range(shard * BATCH, min((shard + 1) * BATCH, TOTAL))


def run(shard):
    core, fingerprint = core_data()
    return {"schema": 1, "campaign": "exoo42-radius-two-v1",
            "input_sha256": fingerprint, "shard": shard,
            "results": [search(core, i) for i in cases(shard)]}


def verify(path, replay=False):
    with path.open("rb") as f:
        raw = f.read(262145)
    if len(raw) > 262144:
        raise ValueError("result exceeds 256 KiB")
    obj = json.loads(raw)
    core, fingerprint = core_data()
    if type(obj) is not dict or set(obj) != {"schema", "campaign", "input_sha256", "shard", "results"}:
        raise ValueError("unexpected result fields")
    if type(obj["schema"]) is not int or obj["schema"] != 1 or obj["campaign"] != "exoo42-radius-two-v1" or obj["input_sha256"] != fingerprint:
        raise ValueError("campaign, schema or input mismatch")
    shard = obj["shard"]
    ids = cases(shard)
    rows = obj["results"]
    if type(rows) is not list or len(rows) != len(ids):
        raise ValueError("wrong number of cases")
    for i, row in zip(ids, rows):
        if type(row) is not dict or type(row.get("case")) is not int or row["case"] != i:
            raise ValueError("wrong case order or identifier")
        status = row.get("status")
        if status == "witness":
            if set(row) != {"case", "status", "neighbors"} or not witness_ok(core, i, row["neighbors"]):
                raise ValueError("invalid witness")
        elif status not in ("invalid-core", "no-extension") or set(row) != {"case", "status"}:
            raise ValueError("invalid status or fields")
    if replay and obj != run(shard):
        raise ValueError("result disagrees with local replay")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tasks", help="show shards without a checked-in result")
    t.add_argument("--start", type=int, default=0)
    t.add_argument("--limit", type=int, default=25)
    r = sub.add_parser("run")
    r.add_argument("shard", type=int)
    r.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("result", type=Path)
    v.add_argument("--replay", action="store_true")
    a = p.parse_args()
    try:
        if a.cmd == "tasks":
            shown = 0
            for i in range(max(0, a.start), TASKS):
                if shown >= max(0, a.limit):
                    break
                if not (ROOT / "results" / f"shard-{i:03}.json").is_file():
                    shown += 1
                    work = cases(i)
                    print(f"{i:03} cases {work.start}-{work.stop - 1}")
        elif a.cmd == "run":
            data = run(a.shard)
            with a.out.open("x", encoding="utf-8") as f:
                f.write(json.dumps(data, indent=2) + "\n")
            print(f"Wrote shard {a.shard:03}; {len(data['results'])} cases")
        else:
            verify(a.result, a.replay)
            print("Replay agrees" if a.replay else "Format and any witnesses verified; negative claims not replayed")
    except (ValueError, OSError) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
