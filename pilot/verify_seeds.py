"""Verify 42-vertex R(5,5) seed catalogues by exact monochromatic 5-set counting."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOGUE = ROOT / "data" / "r55_42some.g6"
DEFAULT_EXOO = ROOT / "data" / "exoo42.g6"
CATALOGUE_SHA256 = "067902e853d87b49bcef0d1d4c0e3bbadd238ee18bc65341b079a3ca4780eccb"
CATALOGUE_COUNT = 328


def decode_graph6(raw, expected_n=None):
    """Strictly decode a single small (n <= 62) graph6 record into adjacency bitmasks."""
    if isinstance(raw, bytes):
        text = raw.decode("ascii")
    elif isinstance(raw, str):
        text = raw
    else:
        raise ValueError("graph6 input must be str or bytes")
    text = text.strip()
    if text.startswith(">>graph6<<"):
        text = text[len(">>graph6<<"):].strip()
    if not text:
        raise ValueError("empty graph6 record")
    n = ord(text[0]) - 63
    if not 1 <= n <= 62:
        raise ValueError(f"unsupported graph6 order {n}")
    if expected_n is not None and n != expected_n:
        raise ValueError(f"expected {expected_n} vertices, got {n}")
    m = n * (n - 1) // 2
    expected_len = 1 + (m + 5) // 6
    if len(text) != expected_len:
        raise ValueError(f"expected graph6 length {expected_len}, got {len(text)}")
    if any(not 63 <= ord(ch) <= 126 for ch in text):
        raise ValueError("graph6 character out of range [63, 126]")
    rem = m % 6
    if rem and ((ord(text[-1]) - 63) & ((1 << (6 - rem)) - 1)):
        raise ValueError("nonzero graph6 padding bits")
    adj = [0] * n
    p = 0
    for j in range(1, n):
        for i in range(j):
            if ((ord(text[1 + p // 6]) - 63) >> (5 - p % 6)) & 1:
                adj[i] |= 1 << j
                adj[j] |= 1 << i
            p += 1
    return adj


def encode_graph6(adj):
    """Encode an adjacency-bitmask graph (1 <= n <= 62) into a graph6 string."""
    n = len(adj)
    if not 1 <= n <= 62:
        raise ValueError(f"unsupported graph6 order {n}")
    chars = [chr(63 + n)]
    acc = 0
    bits_in_acc = 0
    for j in range(1, n):
        row = adj[j]
        for i in range(j):
            acc = (acc << 1) | ((row >> i) & 1)
            bits_in_acc += 1
            if bits_in_acc == 6:
                chars.append(chr(63 + acc))
                acc = 0
                bits_in_acc = 0
    if bits_in_acc:
        chars.append(chr(63 + (acc << (6 - bits_in_acc))))
    return "".join(chars)


def complement(adj):
    """Return the complement graph as adjacency bitmasks."""
    n = len(adj)
    full = (1 << n) - 1
    return [full ^ row ^ (1 << i) for i, row in enumerate(adj)]


def count_k5(adj):
    """Exact count of 5-cliques in adj by bitmask enumeration."""
    n = len(adj)
    if n < 5:
        return 0
    full = (1 << n) - 1
    total = 0
    for i in range(n - 4):
        m1 = adj[i] & (full ^ ((1 << (i + 1)) - 1))
        while m1:
            b1 = m1 & -m1
            m1 ^= b1
            j = b1.bit_length() - 1
            m2 = m1 & adj[j]
            while m2:
                b2 = m2 & -m2
                m2 ^= b2
                k = b2.bit_length() - 1
                m3 = m2 & adj[k]
                while m3 & (m3 - 1):
                    b3 = m3 & -m3
                    m3 ^= b3
                    l = b3.bit_length() - 1
                    total += (m3 & adj[l]).bit_count()
    return total


def count_mono_k5(adj):
    """Return (red_k5_count, blue_k5_count) counted exactly."""
    return count_k5(adj), count_k5(complement(adj))


def verify_seed_file(path, expected_sha256=None, expected_count=None, expected_n=42):
    """Verify every graph in a .g6 seed file has no K5 and no independent 5-set."""
    path = Path(path)
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and sha != expected_sha256:
        raise ValueError(f"{path}: sha256 mismatch: expected {expected_sha256}, got {sha}")
    lines = [
        line.strip()
        for line in raw.decode("ascii").splitlines()
        if line.strip() and line.strip() != ">>graph6<<"
    ]
    if not lines:
        raise ValueError(f"{path}: no graph6 records found")
    if expected_count is not None and len(lines) != expected_count:
        raise ValueError(f"{path}: expected {expected_count} records, got {len(lines)}")
    for idx, line in enumerate(lines, start=1):
        adj = decode_graph6(line, expected_n=expected_n)
        red, blue = count_mono_k5(adj)
        if red != 0 or blue != 0:
            raise ValueError(
                f"{path}:{idx}: invalid R(5,5) seed (red_k5={red}, blue_k5={blue})"
            )
    return {
        "path": str(path),
        "sha256": sha,
        "count": len(lines),
        "n": expected_n,
        "valid": len(lines),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "catalogue",
        nargs="?",
        type=Path,
        default=DEFAULT_CATALOGUE,
        help="Path to 42-vertex .g6 seed catalogue (default: data/r55_42some.g6)",
    )
    parser.add_argument(
        "--no-sha-check",
        action="store_true",
        help="Skip SHA-256 and 328-record checks (for custom seed files)",
    )
    parser.add_argument(
        "--include-exoo",
        action="store_true",
        help="Also verify data/exoo42.g6",
    )
    args = parser.parse_args()
    check_default = (not args.no_sha_check) and (
        args.catalogue.resolve() == DEFAULT_CATALOGUE.resolve()
    )
    summary = verify_seed_file(
        args.catalogue,
        expected_sha256=CATALOGUE_SHA256 if check_default else None,
        expected_count=CATALOGUE_COUNT if check_default else None,
        expected_n=42,
    )
    print(json.dumps(summary, separators=(",", ":")))
    if args.include_exoo:
        exoo_summary = verify_seed_file(DEFAULT_EXOO, expected_count=1, expected_n=42)
        print(json.dumps(exoo_summary, separators=(",", ":")))


if __name__ == "__main__":
    main()
