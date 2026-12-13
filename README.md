# Frontier Math Grid

An open project for reproducible computational mathematics. Work is split into numbered shards; software, inputs, results and limitations are public.

### First campaign: a neighborhood of R(5,5)

Can 43 vertices be connected so that no five are all pairwise connected and no five are all pairwise disconnected? A single valid graph would prove R(5,5) ≥ 44. The [published upper bound](https://doi.org/10.1002/jgt.70029) is 46, and [Exoo’s checked 42-vertex graph](https://github.com/Arth-Singh/ramsey-r55-lower-bound) gives 43 as a lower bound.

We test a deliberately small neighborhood: take Exoo’s 42-vertex graph, change zero, one, or two edges, then ask if **any** choice of the 43rd vertex’s neighbors works. There are 371,092 core cases in 1,450 shards. This is a reproducible starting campaign, not a claim of novelty or a full search of all graphs. Negative results, even for all shards, don't improve the global bound.

### Campaign status

- **Exoo radius two: benchmark complete.** A separate exhaustive check found no 43-vertex witness in this neighborhood. The 11 original public shard files remain intact. See the [benchmark and reproduction steps](docs/exoo-benchmark.md).
- **Next search: local pilot.** The [direct 43-vertex worker](docs/direct-pilot.md) can change any edge. It found near misses, not a witness. We're not asking for more volunteer compute on either search right now.

The original offline Python worker remains available to reproduce the archived campaign. See the [original campaign notes](CAMPAIGN.md) and [contributor guide](CONTRIBUTING.md).

### How we check results

Any 5-clique already on the core invalidates the case, in either color. Otherwise each single-color 4-clique forbids one assignment of the added vertex's four incident edges. The worker checks those constraints by exhaustive propagation and branching. A separate brute-force verifier checks every 5-subset of any proposed 43-vertex witness. Negative reports must be replayed before recording them; a JSON assertion is not a proof. See [the campaign notes](CAMPAIGN.md).

**Privacy:** the worker doesn't collect telemetry, use the network, read home folders, or attach machine metadata. Contribution issues and their GitHub usernames are public. Keep private files, device identifiers and logs out of reports.
