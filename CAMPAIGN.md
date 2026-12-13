# Campaign: exoo42-radius-two-v1

**Archived as a completed benchmark.** See the [independent audit](docs/exoo-benchmark.md). The case and shard definitions below remain unchanged for reproduction.

The core has vertices 0–41 in the input graph6 order. Case 0 means unchanged. Cases 1–861 toggle one edge, ordered lexicographically by endpoint pair. Cases 862–371091 toggle two distinct edges, ordered lexicographically by the pair of edge indices. Shard i covers cases [256i, min(256(i+1),371092)). New vertex 42 must be assigned one color for its edge to each core vertex.

Search exactness for this neighborhood: every monochromatic five-set either lies in the core or equals a monochromatic core four-set plus vertex 42. The former invalidates the core; the latter is precisely the family of constraints checked by the worker. Each search node either detects a violated constraint, applies a forced value, tries both values for a variable, or returns a full satisfying assignment. The verification routine for positive results is separate and checks every five-set directly. Negative results are computational findings within this input family, not formal proof logs.

Input: Exoo (1989), obtained as public graph6 data from Daniel Munro's [Leaps in Bounds certificate collection](https://github.com/daniel-munro/leaps-in-bounds/tree/main/certificates/ramsey). The input's SHA-256 is based on its single graph6 record without surrounding whitespace. The dataset file and upstream notice are included in data/. The worker and texts are independently written.

The next experiment is the separate [direct-search pilot](docs/direct-pilot.md). Do not silently change a published campaign's shard definition; version it.

Pinned source revision: https://github.com/daniel-munro/leaps-in-bounds/tree/93833b6f2c697956957f94de6450ac470493652e
