// Lower-symmetry R(5,5) search: 2-colourings of K_n that are invariant under a permutation sigma of
// prime order p with f fixed points (n = f + p*m; default f = 1, e.g. 43 = 1 + 7*6 = 1 + 3*14 = 1 + 2*21).
//
// Vertices 0..f-1 are fixed. Vertex f + b*p + t is position t of block b; sigma maps t -> t+1 mod p.
// Every edge orbit under <sigma> is one binary variable:
//   (fixed a, block b)                     f*m variables (p edges each)
//   inside block b, distance d=1..p/2      m*floor(p/2) variables (p edges; p/2 edges when 2d = p)
//   blocks b<c, shift s=0..p-1             C(m,2)*p variables     (edge (b,t)-(c,t+s))
//   between two fixed points               C(f,2) variables (1 edge each)
// For n=43, f=1: p=7 gives 129 variables, p=3 gives 301, p=2 (involution) gives 462 (instead of 903).
//
// The monochromatic K5 count is exact: every vertex in an orbit lies in the same number of mono K5s,
// so total = (sum over fixed a of c(a) + p * sum_b c(first vertex of block b)) / 5, with c(v) = K4s in
// v's red neighbourhood (red graph) + K4s in its blue neighbourhood (blue graph).
//
// Search: tabu over orbit flips (full neighbourhood), random noise moves, kicks on plateaus,
// random restarts; runs seeds S, S+1, ... with --forever. Candidates (best graph of a run with
// best_bad <= --candidate-threshold) go to OUT/candidates.jsonl in a form pilot/watch.py verifies.
//
// --extend-file FILE: exact mode. Each line is a graph6 colouring that is already invariant under sigma.
// The (fixed point, block) orbits are its free part: every one of the 2^(f*m) choices for them is
// counted (Gray code order), the rest of the colouring stays as given. Choices with <= --candidate-
// threshold conflicts go to candidates.jsonl (up to 1000 per input; --extend-all writes every choice).
// pilot/involution_starts.py makes such inputs from the 42-vertex seeds (p = 2, f = 1: 2^21 choices).
//
// --start-file FILE: tabu runs start from line (seed mod lines) of FILE (sigma-invariant graph6, e.g.
// from pilot/involution_starts.py) with the (fixed point, block) orbits randomised, instead of from a
// random colouring; restarts go back to the same line. All orbits may change during the run.
// --start-kick K flips K random other orbits first; --start-exact then sets the free orbits to their
// exact best choice (2^(f*m) counts, about 1 s at n=43, p=2, f=1) instead of random values.
//
// Build: c++ -O3 -std=c++17 -Wall -Wextra -pedantic pilot/symsearch.cpp -o /tmp/fmgrid-symsearch
// Self-test: /tmp/fmgrid-symsearch --n 13 --p 3 --selftest 20   (prints graph6 + fast count per line)
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cerrno>
#include <cinttypes>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using U64 = uint64_t;

static std::atomic<bool> g_stop{false};
static void on_signal(int) { g_stop = true; }

struct Rng {  // splitmix64
    U64 s;
    explicit Rng(U64 seed) : s(seed) {}
    U64 next() {
        U64 z = (s += 0x9E3779B97F4A7C15ULL);
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        return z ^ (z >> 31);
    }
    int below(int k) { return static_cast<int>(next() % static_cast<U64>(k)); }
};

struct Cfg {
    int n = 43, p = 7, f = 1;
    U64 seed = 1;
    long long steps = 200000;
    int tabu_min = 5, tabu_max = 15, noise_pct = 2, plateau = 300, kick_min = 2, kick_max = 6;
    int max_kicks_before_restart = 10, candidate_threshold = 2, screen = 0;
    bool selftest_screen = false, extend_all = false, start_exact = false;
    int start_kick = 0;
    std::string extend_file, start_file;
    bool forever = false;
    double max_seconds = 0, stats_interval = 60;
    long long max_runs = 0;
    int selftest = 0;
    std::string out, note;
};

struct Sym {
    int n, p, f, m, nv;
    std::vector<int> orbit_of;                 // n*n -> variable index (-1 on diagonal)
    std::vector<std::vector<std::pair<int, int>>> edges;  // variable -> its edges
    std::vector<int> reps;                     // representative vertices: the f fixed points, then first of each block
    std::vector<U64> red;                      // adjacency rows of the red graph
    std::vector<int> var;                      // current colour of each variable (1 = red)

    static bool is_prime(int k) {
        if (k < 2) return false;
        for (int d = 2; d * d <= k; ++d) if (k % d == 0) return false;
        return true;
    }

    Sym(int n_, int p_, int f_) : n(n_), p(p_), f(f_) {
        if (!is_prime(p)) throw std::runtime_error("--p must be a prime (2, 3, 5, 7, ...)");
        if (f < 0 || f > n || n > 63 || (n - f) % p != 0 || n - f < p)
            throw std::runtime_error("--n must be f + p*m with m >= 1 and n <= 63 (default --fixed 1: 1 + p*m)");
        m = (n - f) / p;
        orbit_of.assign(n * n, -1);
        auto vx = [&](int b, int t) { return f + b * p + ((t % p) + p) % p; };
        auto add = [&](int u, int v, int id) {
            if (orbit_of[u * n + v] == id) return;  // edge already in this orbit (2d = p: orbit of size p/2)
            if (orbit_of[u * n + v] != -1) throw std::runtime_error("orbit overlap (bug)");
            orbit_of[u * n + v] = orbit_of[v * n + u] = id;
            edges[id].push_back({u, v});
        };
        int id = 0;
        for (int a = 0; a < f; ++a)
            for (int b = 0; b < m; ++b, ++id) {
                edges.emplace_back();
                for (int t = 0; t < p; ++t) add(a, vx(b, t), id);
            }
        for (int b = 0; b < m; ++b)
            for (int d = 1; d <= p / 2; ++d, ++id) {
                edges.emplace_back();
                for (int t = 0; t < p; ++t) add(vx(b, t), vx(b, t + d), id);
            }
        for (int b = 0; b < m; ++b)
            for (int c = b + 1; c < m; ++c)
                for (int s = 0; s < p; ++s, ++id) {
                    edges.emplace_back();
                    for (int t = 0; t < p; ++t) add(vx(b, t), vx(c, t + s), id);
                }
        for (int a = 0; a < f; ++a)
            for (int a2 = a + 1; a2 < f; ++a2, ++id) {
                edges.emplace_back();
                add(a, a2, id);
            }
        nv = id;
        for (int u = 0; u < n; ++u)
            for (int v = 0; v < n; ++v)
                if (u != v && orbit_of[u * n + v] < 0) throw std::runtime_error("edge without orbit (bug)");
        for (int a = 0; a < f; ++a) reps.push_back(a);
        for (int b = 0; b < m; ++b) reps.push_back(vx(b, 0));
        red.assign(n, 0);
        var.assign(nv, 0);
    }

    void set_all(const std::vector<int>& vals) {
        var = vals;
        std::fill(red.begin(), red.end(), 0);
        for (int i = 0; i < nv; ++i)
            if (var[i])
                for (auto& e : edges[i]) { red[e.first] |= U64(1) << e.second; red[e.second] |= U64(1) << e.first; }
    }
    void flip(int i) {
        var[i] ^= 1;
        for (auto& e : edges[i]) { red[e.first] ^= U64(1) << e.second; red[e.second] ^= U64(1) << e.first; }
    }

    static long long k4_in(const U64* adj, U64 nb) {
        long long total = 0;
        for (U64 as = nb; as; as &= as - 1) {
            int a = __builtin_ctzll(as);
            U64 na = adj[a] & nb & ~((U64(2) << a) - 1);
            for (U64 bs = na; bs; bs &= bs - 1) {
                int b = __builtin_ctzll(bs);
                U64 nab = na & adj[b] & ~((U64(2) << b) - 1);
                for (U64 cs = nab; cs; cs &= cs - 1) {
                    int c = __builtin_ctzll(cs);
                    total += __builtin_popcountll(nab & adj[c] & ~((U64(2) << c) - 1));
                }
            }
        }
        return total;
    }

    static long long k3_in(const U64* adj, U64 nb) {
        long long total = 0;
        for (U64 as = nb; as; as &= as - 1) {
            int a = __builtin_ctzll(as);
            U64 na = adj[a] & nb & ~((U64(2) << a) - 1);
            for (U64 bs = na; bs; bs &= bs - 1) {
                int b = __builtin_ctzll(bs);
                total += __builtin_popcountll(na & adj[b] & ~((U64(2) << b) - 1));
            }
        }
        return total;
    }

    // Cheap estimate of count-after-flip minus count-now for orbit i: orbit size times the change in
    // mono K5s through its first edge alone. Exact when no mono K5 holds two edges of the orbit; only used to
    // rank moves, never reported.
    long long estimate(int i, U64* blue) const {
        U64 full = (n == 64) ? ~U64(0) : ((U64(1) << n) - 1);
        for (int v = 0; v < n; ++v) blue[v] = full & ~red[v] & ~(U64(1) << v);
        return estimate_with(i, blue);
    }
    long long estimate_with(int i, const U64* blue) const {
        int u = edges[i][0].first, v = edges[i][0].second;
        U64 bu = U64(1) << u, bv = U64(1) << v;
        U64 rc = red[u] & red[v] & ~bu & ~bv, bc = blue[u] & blue[v] & ~bu & ~bv;
        long long through_red = k3_in(red.data(), rc), through_blue = k3_in(blue, bc);
        long long size = static_cast<long long>(edges[i].size());
        return var[i] ? size * (through_blue - through_red) : size * (through_red - through_blue);
    }

    long long count() const {
        U64 full = (n == 64) ? ~U64(0) : ((U64(1) << n) - 1);
        U64 blue[64];
        for (int v = 0; v < n; ++v) blue[v] = full & ~red[v] & ~(U64(1) << v);
        long long s = 0;
        for (size_t r = 0; r < reps.size(); ++r) {
            int v = reps[r];
            long long cv = k4_in(red.data(), red[v]) + k4_in(blue, blue[v]);
            s += (static_cast<int>(r) < f) ? cv : cv * p;
        }
        if (s % 5 != 0) throw std::runtime_error("count not divisible by 5 (bug)");
        return s / 5;
    }

    // Load a graph6 colouring of K_n; false if it is not invariant under sigma.
    bool load_graph6(const std::string& g6) {
        if (g6.empty() || g6[0] - 63 != n) throw std::runtime_error("graph6 has the wrong number of vertices");
        size_t need = 1 + (static_cast<size_t>(n) * (n - 1) / 2 + 5) / 6;
        if (g6.size() != need) throw std::runtime_error("graph6 has the wrong length");
        std::vector<U64> adj(n, 0);
        int k = 0;
        for (int j = 1; j < n; ++j)
            for (int i = 0; i < j; ++i, ++k) {
                int ch = g6[1 + k / 6] - 63;
                if (ch < 0 || ch > 63) throw std::runtime_error("bad graph6 character");
                if ((ch >> (5 - k % 6)) & 1) { adj[i] |= U64(1) << j; adj[j] |= U64(1) << i; }
            }
        std::vector<int> vals(nv);
        for (int i = 0; i < nv; ++i) {
            int col = static_cast<int>((adj[edges[i][0].first] >> edges[i][0].second) & 1);
            for (auto& e : edges[i])
                if (static_cast<int>((adj[e.first] >> e.second) & 1) != col) return false;
            vals[i] = col;
        }
        set_all(vals);
        return true;
    }

    std::string graph6() const {
        std::string g(1, static_cast<char>(n + 63));
        int acc = 0, nb = 0;
        for (int j = 1; j < n; ++j)
            for (int i = 0; i < j; ++i) {
                acc = (acc << 1) | static_cast<int>((red[i] >> j) & 1);
                if (++nb == 6) { g.push_back(static_cast<char>(acc + 63)); acc = 0; nb = 0; }
            }
        if (nb) g.push_back(static_cast<char>((acc << (6 - nb)) + 63));
        return g;
    }
};

// JSON string body: graph6 uses chars 63..126, which include '\\' (92); notes may hold anything.
static std::string json_esc(const std::string& s) {
    std::string o;
    for (unsigned char ch : s) {
        if (ch == '"' || ch == '\\') { o.push_back('\\'); o.push_back(static_cast<char>(ch)); }
        else if (ch < 0x20) { char b[8]; std::snprintf(b, sizeof b, "\\u%04x", ch); o += b; }
        else o.push_back(static_cast<char>(ch));
    }
    return o;
}

static std::string now_utc() {
    char buf[32];
    std::time_t t = std::time(nullptr);
    std::strftime(buf, sizeof buf, "%Y-%m-%dT%H:%M:%SZ", std::gmtime(&t));
    return buf;
}

// Mono K5s through vertex 0 (with blue scratch rows); used for the f == 1 fast path.
static long long through0(const Sym& S, U64* blue) {
    const U64 full = (S.n == 64) ? ~U64(0) : ((U64(1) << S.n) - 1);
    for (int v = 0; v < S.n; ++v) blue[v] = full & ~S.red[v] & ~(U64(1) << v);
    return Sym::k4_in(S.red.data(), S.red[0]) + Sym::k4_in(blue, blue[0]);
}

// Set the (fixed point, block) orbits 0..f*m-1 to the choice with the fewest conflicts; returns it.
static long long best_free(Sym& S) {
    const int K = S.f * S.m;
    if (K > 26) throw std::runtime_error("--start-exact: too many free orbits (f*m > 26)");
    U64 blue[64];
    const long long rest = S.f == 1 ? S.count() - through0(S, blue) : 0;
    const std::vector<int> init(S.var.begin(), S.var.begin() + K);
    long long best = -1;
    U64 best_code = 0;
    for (U64 g = 0; g < (U64(1) << K); ++g) {
        if (g) S.flip(__builtin_ctzll(g));
        long long v = S.f == 1 ? rest + through0(S, blue) : S.count();
        if (best < 0 || v < best) { best = v; best_code = g ^ (g >> 1); }
    }
    std::vector<int> vals = S.var;
    for (int i = 0; i < K; ++i) vals[i] = init[i] ^ static_cast<int>((best_code >> i) & 1);
    S.set_all(vals);
    return best;
}

struct RunOut { long long start_index = -1, best = -1, best_at = 0, performed = 0, kicks = 0, restarts = 0; bool timed_out = false; std::string g6; };

using Clock = std::chrono::steady_clock;

// deadline: stop inside the run once it passes (has_deadline false = no limit)
static RunOut run_seed(Sym& S, const Cfg& c, U64 seed, bool has_deadline, Clock::time_point deadline,
                       const std::vector<std::string>& starts) {
    Rng rng(seed * 0x2545F4914F6CDD1DULL + 0x1234567ULL);
    RunOut out;
    if (!starts.empty()) out.start_index = static_cast<long long>(seed % starts.size());
    auto randomize = [&]() {
        if (starts.empty()) {
            std::vector<int> v(S.nv);
            for (auto& x : v) x = static_cast<int>(rng.next() & 1);
            S.set_all(v);
            return;
        }
        S.load_graph6(starts[static_cast<size_t>(out.start_index)]);  // checked invariant at startup
        const int K = S.f * S.m;
        for (int j = 0; j < c.start_kick && S.nv > K; ++j) S.flip(K + rng.below(S.nv - K));
        if (c.start_exact) { best_free(S); return; }
        std::vector<int> v = S.var;
        for (int i = 0; i < K; ++i) v[i] = static_cast<int>(rng.next() & 1);
        S.set_all(v);
    };
    randomize();
    long long cur = S.count();
    out.best = cur; out.g6 = S.graph6();
    std::vector<long long> tabu_until(S.nv, 0);
    struct Ranked { long long est, tie; int i; bool operator<(const Ranked& o) const { return est != o.est ? est < o.est : tie < o.tie; } };
    std::vector<Ranked> ranked;
    ranked.reserve(static_cast<size_t>(S.nv));
    U64 blue[64];
    long long since_improve = 0, kicks_no_gain = 0, run_best = cur;
    for (long long step = 1; step <= c.steps && !g_stop; ++step) {
        if (has_deadline && (step & 63) == 0 && Clock::now() >= deadline) { out.timed_out = true; break; }
        out.performed = step;
        int pick = -1; long long pick_val = 0;
        if (rng.below(100) < c.noise_pct) {
            pick = rng.below(S.nv);
            S.flip(pick); pick_val = S.count(); S.flip(pick);
        } else if (c.screen > 0) {
            // rank allowed moves by the cheap estimate, count only the best c.screen exactly
            U64 full = (S.n == 64) ? ~U64(0) : ((U64(1) << S.n) - 1);
            for (int v = 0; v < S.n; ++v) blue[v] = full & ~S.red[v] & ~(U64(1) << v);
            ranked.clear();
            for (int i = 0; i < S.nv; ++i) {
                long long e = S.estimate_with(i, blue);
                bool allowed = tabu_until[i] <= step || cur + e < out.best;
                if (allowed) ranked.push_back({e, static_cast<long long>(rng.next() >> 1), i});
            }
            size_t k = std::min(ranked.size(), static_cast<size_t>(c.screen));
            std::partial_sort(ranked.begin(), ranked.begin() + static_cast<long>(k), ranked.end());
            int ties = 0;
            for (size_t r = 0; r < k; ++r) {
                int i = ranked[r].i;
                S.flip(i); long long v = S.count(); S.flip(i);
                if (pick < 0 || v < pick_val) { pick = i; pick_val = v; ties = 1; }
                else if (v == pick_val && rng.below(++ties) == 0) pick = i;
            }
            if (pick < 0) pick = rng.below(S.nv), S.flip(pick), pick_val = S.count(), S.flip(pick);
        } else {
            int ties = 0;
            for (int i = 0; i < S.nv; ++i) {
                S.flip(i); long long v = S.count(); S.flip(i);
                bool allowed = tabu_until[i] <= step || v < out.best;
                if (!allowed) continue;
                if (pick < 0 || v < pick_val) { pick = i; pick_val = v; ties = 1; }
                else if (v == pick_val && rng.below(++ties) == 0) pick = i;
            }
            if (pick < 0) pick = rng.below(S.nv), S.flip(pick), pick_val = S.count(), S.flip(pick);
        }
        S.flip(pick); cur = pick_val;
        tabu_until[pick] = step + c.tabu_min + rng.below(c.tabu_max - c.tabu_min + 1);
        if (cur < out.best) { out.best = cur; out.best_at = step; out.g6 = S.graph6(); }
        if (cur < run_best) { run_best = cur; since_improve = 0; kicks_no_gain = 0; } else ++since_improve;
        if (out.best == 0) break;
        if (since_improve >= c.plateau) {
            if (++kicks_no_gain > c.max_kicks_before_restart) {
                randomize(); ++out.restarts; kicks_no_gain = 0;
            } else {
                int k = c.kick_min + rng.below(c.kick_max - c.kick_min + 1);
                for (int j = 0; j < k; ++j) S.flip(rng.below(S.nv));
                ++out.kicks;
            }
            cur = S.count(); run_best = cur; since_improve = 0;
            std::fill(tabu_until.begin(), tabu_until.end(), 0);
        }
    }
    return out;
}

// Exact pass over every choice of the (fixed point, block) orbits; see the header comment.
static int run_extend(Sym& S, const Cfg& c) {
    const int K = S.f * S.m;  // those orbits are variables 0..K-1
    if (K > 30) throw std::runtime_error("--extend-file: too many free orbits (f*m > 30)");
    std::ifstream in(c.extend_file);
    if (!in) throw std::runtime_error("cannot read " + c.extend_file);
    std::ofstream cand(c.out + "/candidates.jsonl", std::ios::app);
    std::ofstream stats(c.out + "/stats.jsonl", std::ios::app);
    if (!cand || !stats) throw std::runtime_error("cannot open output files in " + c.out);
    std::signal(SIGTERM, on_signal);
    std::signal(SIGINT, on_signal);
    const U64 full = (S.n == 64) ? ~U64(0) : ((U64(1) << S.n) - 1);
    U64 blue[64];
    auto c0 = [&]() {  // mono K5s through vertex 0 (f == 1 fast path)
        for (int v = 0; v < S.n; ++v) blue[v] = full & ~S.red[v] & ~(U64(1) << v);
        return Sym::k4_in(S.red.data(), S.red[0]) + Sym::k4_in(blue, blue[0]);
    };
    auto total = [&](long long rest) { return S.f == 1 ? rest + c0() : S.count(); };
    std::string line;
    long long inputs = 0, choices = 0, cands = 0, best_overall = -1;
    while (!g_stop && std::getline(in, line)) {
        while (!line.empty() && (line.back() == '\r' || line.back() == ' ')) line.pop_back();
        if (line.empty()) continue;
        if (!S.load_graph6(line))
            throw std::runtime_error("input " + std::to_string(inputs) + " is not invariant under sigma");
        long long rest = S.count() - (S.f == 1 ? c0() : 0);
        long long best = -1, at_best = 0, written = 0;
        const U64 lim = U64(1) << K;
        for (U64 g = 0; g < lim && !g_stop; ++g) {
            if (g) S.flip(__builtin_ctzll(g));
            long long v = total(rest);
            ++choices;
            if (best < 0 || v < best) { best = v; at_best = 1; } else if (v == best) ++at_best;
            if (c.extend_all || (v <= c.candidate_threshold && written < 1000)) {
                cand << "{\"schema\":\"fmgrid-sym-v1\",\"mode\":\"extend\",\"n\":" << c.n << ",\"p\":" << c.p
                     << ",\"fixed\":" << c.f << ",\"input_index\":" << inputs << ",\"best_bad\":" << v
                     << ",\"graph6\":\"" << json_esc(S.graph6()) << "\",\"threads_note\":\"" << json_esc(c.note)
                     << "\",\"ts_utc\":\"" << now_utc() << "\"}\n";
                ++written; ++cands;
            }
        }
        cand.flush();
        if (best_overall < 0 || best < best_overall) best_overall = best;
        stats << "{\"schema\":\"fmgrid-sym-extend-v1\",\"input_index\":" << inputs << ",\"min_bad\":" << best
              << ",\"choices_at_min\":" << at_best << ",\"ts_utc\":\"" << now_utc() << "\"}\n";
        stats.flush();
        ++inputs;
    }
    stats << "{\"schema\":\"fmgrid-sym-stats-v1\",\"mode\":\"extend\",\"n\":" << c.n << ",\"p\":" << c.p
          << ",\"fixed\":" << c.f << ",\"threads_note\":\"" << json_esc(c.note) << "\",\"extend_inputs\":" << inputs
          << ",\"extend_choices\":" << choices << ",\"candidates_written\":" << cands
          << ",\"best_bad_overall\":" << best_overall << ",\"stop_reason\":\"" << (g_stop ? "sigterm" : "done")
          << "\",\"ts_utc\":\"" << now_utc() << "\"}\n";
    return 0;
}

static long long parse_ll(const char* s, const char* name) {
    char* e = nullptr; errno = 0;
    long long v = std::strtoll(s, &e, 10);
    if (errno || !e || *e) throw std::runtime_error(std::string("bad integer for ") + name);
    return v;
}

int main(int argc, char** argv) {
    try {
        Cfg c;
        for (int i = 1; i < argc; ++i) {
            std::string a = argv[i];
            auto val = [&](const char* nm) { if (i + 1 >= argc) throw std::runtime_error(std::string("missing value for ") + nm); return argv[++i]; };
            if (a == "--n") c.n = static_cast<int>(parse_ll(val("--n"), "--n"));
            else if (a == "--p") c.p = static_cast<int>(parse_ll(val("--p"), "--p"));
            else if (a == "--fixed") c.f = static_cast<int>(parse_ll(val("--fixed"), "--fixed"));
            else if (a == "--seed") c.seed = static_cast<U64>(parse_ll(val("--seed"), "--seed"));
            else if (a == "--steps") c.steps = parse_ll(val("--steps"), "--steps");
            else if (a == "--tabu-min") c.tabu_min = static_cast<int>(parse_ll(val("--tabu-min"), "--tabu-min"));
            else if (a == "--tabu-max") c.tabu_max = static_cast<int>(parse_ll(val("--tabu-max"), "--tabu-max"));
            else if (a == "--noise-pct") c.noise_pct = static_cast<int>(parse_ll(val("--noise-pct"), "--noise-pct"));
            else if (a == "--plateau") c.plateau = static_cast<int>(parse_ll(val("--plateau"), "--plateau"));
            else if (a == "--kick-min") c.kick_min = static_cast<int>(parse_ll(val("--kick-min"), "--kick-min"));
            else if (a == "--kick-max") c.kick_max = static_cast<int>(parse_ll(val("--kick-max"), "--kick-max"));
            else if (a == "--max-kicks-before-restart") c.max_kicks_before_restart = static_cast<int>(parse_ll(val("--max-kicks-before-restart"), "--max-kicks-before-restart"));
            else if (a == "--candidate-threshold") c.candidate_threshold = static_cast<int>(parse_ll(val("--candidate-threshold"), "--candidate-threshold"));
            else if (a == "--screen") c.screen = static_cast<int>(parse_ll(val("--screen"), "--screen"));
            else if (a == "--selftest-screen") c.selftest_screen = true;
            else if (a == "--extend-file") c.extend_file = val("--extend-file");
            else if (a == "--extend-all") c.extend_all = true;
            else if (a == "--start-file") c.start_file = val("--start-file");
            else if (a == "--start-exact") c.start_exact = true;
            else if (a == "--start-kick") c.start_kick = static_cast<int>(parse_ll(val("--start-kick"), "--start-kick"));
            else if (a == "--forever") c.forever = true;
            else if (a == "--max-seconds") c.max_seconds = std::atof(val("--max-seconds"));
            else if (a == "--max-runs") c.max_runs = parse_ll(val("--max-runs"), "--max-runs");
            else if (a == "--stats-interval") c.stats_interval = std::atof(val("--stats-interval"));
            else if (a == "--out") c.out = val("--out");
            else if (a == "--threads-note") c.note = val("--threads-note");
            else if (a == "--selftest") c.selftest = static_cast<int>(parse_ll(val("--selftest"), "--selftest"));
            else throw std::runtime_error("unknown option " + a);
        }
        if (c.tabu_min < 0 || c.tabu_max < c.tabu_min) throw std::runtime_error("bad tabu range");
        if (c.kick_min < 1 || c.kick_max < c.kick_min) throw std::runtime_error("bad kick range");
        if (c.noise_pct < 0 || c.noise_pct > 100) throw std::runtime_error("--noise-pct must be 0..100");
        if (c.screen < 0) throw std::runtime_error("--screen must be >= 0 (0 = count every move exactly)");
        if (c.plateau < 1 || c.steps < 1) throw std::runtime_error("--plateau and --steps must be >= 1");
        Sym S(c.n, c.p, c.f);

        if (c.selftest > 0) {  // random symmetric colourings: graph6 and fast count, one JSON per line
            Rng rng(c.seed);
            for (int k = 0; k < c.selftest; ++k) {
                std::vector<int> v(S.nv);
                int dens = 1 + rng.below(99);
                for (auto& x : v) x = rng.below(100) < dens ? 1 : 0;
                S.set_all(v);
                if (c.selftest_screen) {  // estimate per orbit, with the edge it is based on
                    U64 blue[64];
                    std::printf("{\"graph6\":\"%s\",\"orbits\":[", json_esc(S.graph6()).c_str());
                    for (int i = 0; i < S.nv; ++i)
                        std::printf("%s{\"edge\":[%d,%d],\"est\":%lld}", i ? "," : "", S.edges[i][0].first,
                                    S.edges[i][0].second, S.estimate(i, blue));
                    std::printf("]}\n");
                    continue;
                }
                std::printf("{\"graph6\":\"%s\",\"count\":%lld,\"vars\":%d}\n", json_esc(S.graph6()).c_str(), S.count(), S.nv);
            }
            return 0;
        }
        if (c.out.empty()) throw std::runtime_error("--out DIR is required");
        if (!c.extend_file.empty()) return run_extend(S, c);
        std::vector<std::string> starts;
        if (!c.start_file.empty()) {
            std::ifstream sf(c.start_file);
            if (!sf) throw std::runtime_error("cannot read " + c.start_file);
            for (std::string line; std::getline(sf, line);) {
                while (!line.empty() && (line.back() == '\r' || line.back() == ' ')) line.pop_back();
                if (line.empty()) continue;
                if (!S.load_graph6(line))
                    throw std::runtime_error("start " + std::to_string(starts.size()) + " is not invariant under sigma");
                starts.push_back(line);
            }
            if (starts.empty()) throw std::runtime_error("--start-file has no graphs");
        }
        std::signal(SIGTERM, on_signal);
        std::signal(SIGINT, on_signal);
        std::ofstream cand(c.out + "/candidates.jsonl", std::ios::app);
        std::ofstream stats(c.out + "/stats.jsonl", std::ios::app);
        if (!cand || !stats) throw std::runtime_error("cannot open output files in " + c.out);

        auto t0 = std::chrono::steady_clock::now();
        auto secs = [&]() { return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count(); };
        double last_stats = 0;
        long long runs = 0, total_steps = 0, cands = 0, best_overall = -1;
        U64 best_seed = c.seed, seed = c.seed;
        std::vector<long long> hist(16, 0);  // run bests: 0..14, 15 = 15 or more
        auto write_stats = [&](const char* reason) {
            stats << "{\"schema\":\"fmgrid-sym-stats-v1\",\"ts_utc\":\"" << now_utc() << "\",\"n\":" << c.n << ",\"p\":" << c.p << ",\"fixed\":" << c.f
                  << ",\"vars\":" << S.nv << ",\"elapsed_sec\":" << secs() << ",\"threads_note\":\"" << json_esc(c.note)
                  << "\",\"start_seed\":\"" << c.seed << "\",\"current_seed\":\"" << seed << "\",\"runs_completed\":" << runs
                  << ",\"total_steps\":" << total_steps << ",\"candidates_written\":" << cands
                  << ",\"best_bad_overall\":" << best_overall << ",\"best_seed\":\"" << best_seed << "\",\"run_best_hist\":[";
            for (size_t i = 0; i < hist.size(); ++i) stats << (i ? "," : "") << hist[i];
            stats << "],\"stop_reason\":\"" << reason << "\"}\n";
            stats.flush();
        };
        const bool has_deadline = c.max_seconds > 0;
        const auto deadline = t0 + std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(c.max_seconds));
        bool timed_out = false;
        while (!g_stop) {
            RunOut r = run_seed(S, c, seed, has_deadline, deadline, starts);
            timed_out = r.timed_out;
            ++runs; total_steps += r.performed;
            ++hist[r.best < 15 ? r.best : 15];
            if (best_overall < 0 || r.best < best_overall) { best_overall = r.best; best_seed = seed; }
            if (r.best <= c.candidate_threshold) {
                cand << "{\"schema\":\"fmgrid-sym-v1\",\"n\":" << c.n << ",\"p\":" << c.p << ",\"fixed\":" << c.f << ",\"start_index\":" << r.start_index << ",\"seed\":\"" << seed
                     << "\",\"steps\":" << c.steps << ",\"performed\":" << r.performed << ",\"kicks\":" << r.kicks
                     << ",\"restarts\":" << r.restarts << ",\"timed_out\":" << (r.timed_out ? "true" : "false") << ",\"best_bad\":" << r.best << ",\"best_at\":" << r.best_at
                     << ",\"graph6\":\"" << json_esc(r.g6) << "\",\"threads_note\":\"" << json_esc(c.note) << "\",\"ts_utc\":\"" << now_utc() << "\"}\n";
                cand.flush();
                ++cands;
            }
            if (timed_out || !c.forever) break;
            ++seed;
            if (c.max_runs && runs >= c.max_runs) break;
            if (has_deadline && secs() >= c.max_seconds) { timed_out = true; break; }
            if (secs() - last_stats >= c.stats_interval) { write_stats("periodic"); last_stats = secs(); }
        }
        write_stats(g_stop ? "sigterm" : timed_out ? "time" : "done");
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "symsearch: error: %s\n", e.what());
        return 2;
    }
}
