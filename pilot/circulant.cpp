// Exhaustive circulant check for R(5,5) at order n (default 43).
// A circulant 2-colouring of K_n is given by a set D of distances 1..n/2: edge {i,j} is red iff
// min(|i-j|, n-|i-j|) is in D. By vertex transitivity the number of monochromatic K5s is
// n * (K4s in the red neighbourhood of 0 + K4s in the blue neighbourhood of 0) / 5.
// Prints the minimum count found, how many distance sets reach it, the first few such sets,
// and the number of sets with zero monochromatic K5s.
//
// Build: c++ -O3 -std=c++17 -Wall -Wextra -pedantic pilot/circulant.cpp -o /tmp/fmgrid-circulant
// Run:   /tmp/fmgrid-circulant [n]            exhaustive over all 2^(n/2) distance sets
//        /tmp/fmgrid-circulant n DSET_BITS    count for one set (bit d-1 = distance d is red)
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

using U64 = uint64_t;

static int popc(U64 x) { return __builtin_popcountll(x); }

// K4s in the subgraph induced on vertex mask `nb`, adjacency rows adj[v] (bitmasks).
static long long count_k4(const std::vector<U64>& adj, U64 nb) {
    long long total = 0;
    for (U64 a_set = nb; a_set; a_set &= a_set - 1) {
        int a = __builtin_ctzll(a_set);
        U64 na = adj[a] & nb & ~((U64(2) << a) - 1);  // neighbours of a above a
        for (U64 b_set = na; b_set; b_set &= b_set - 1) {
            int b = __builtin_ctzll(b_set);
            U64 nab = na & adj[b] & ~((U64(2) << b) - 1);
            for (U64 c_set = nab; c_set; c_set &= c_set - 1) {
                int c = __builtin_ctzll(c_set);
                total += popc(nab & adj[c] & ~((U64(2) << c) - 1));
            }
        }
    }
    return total;
}

long long mono_k5_count(int n, U64 dset) {
    std::vector<U64> red(n, 0), blue(n, 0);
    for (int i = 0; i < n; ++i)
        for (int j = 0; j < n; ++j) {
            if (i == j) continue;
            int d = (i - j + n) % n;
            if (d > n / 2) d = n - d;
            if ((dset >> (d - 1)) & 1) red[i] |= U64(1) << j; else blue[i] |= U64(1) << j;
        }
    long long k0 = count_k4(red, red[0]) + count_k4(blue, blue[0]);
    return k0 * n / 5;
}

int main(int argc, char** argv) {
    int n = argc > 1 ? std::atoi(argv[1]) : 43;
    if (n < 5 || n > 63 || n % 2 == 0) { std::fprintf(stderr, "n must be odd, 5..63\n"); return 2; }
    int h = n / 2;
    if (argc > 2) {  // single distance-set mode: bit d-1 set means distance d is red
        U64 dset = std::strtoull(argv[2], nullptr, 10);
        std::printf("%lld\n", mono_k5_count(n, dset));
        return 0;
    }
    long long best = -1, best_count = 0, zero = 0;
    std::vector<U64> best_sets;
    for (U64 dset = 0; dset < (U64(1) << h); ++dset) {
        long long c = mono_k5_count(n, dset);
        if (c == 0) ++zero;
        if (best < 0 || c < best) { best = c; best_count = 0; best_sets.clear(); }
        if (c == best) { ++best_count; if (best_sets.size() < 8) best_sets.push_back(dset); }
    }
    std::printf("{\"n\":%d,\"distance_sets\":%llu,\"zero\":%lld,\"min_mono_k5\":%lld,\"sets_at_min\":%lld,\"examples\":[",
                n, (unsigned long long)(U64(1) << h), zero, best, best_count);
    for (size_t i = 0; i < best_sets.size(); ++i) {
        std::printf("%s[", i ? "," : "");
        bool first = true;
        for (int d = 1; d <= h; ++d)
            if ((best_sets[i] >> (d - 1)) & 1) { std::printf("%s%d", first ? "" : ",", d); first = false; }
        std::printf("]");
    }
    std::printf("]}\n");
    return 0;
}
