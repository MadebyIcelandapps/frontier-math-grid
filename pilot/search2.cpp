// Upgraded R(5,5) local search with multi-core seeding, tabu search, and ILS.
// C++17, offline, single-threaded per process.
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <csignal>
#include <cstdint>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace {

using U = uint64_t;
using G = std::array<U, 43>;
using Clock = std::chrono::steady_clock;

volatile std::sig_atomic_t g_stop_signal = 0;

} // namespace

extern "C" void fmgrid_handle_signal(int sig) {
    g_stop_signal = sig;
}

namespace {

int low(U b) { return __builtin_ctzll(b); }
U bit(int i) { return U{1} << i; }

std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (unsigned char ch : s) {
        switch (ch) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (ch < 0x20) {
                    std::ostringstream oss;
                    oss << "\\u" << std::hex << std::setw(4) << std::setfill('0')
                        << static_cast<int>(ch);
                    out += oss.str();
                } else {
                    out += static_cast<char>(ch);
                }
                break;
        }
    }
    return out;
}

std::string utc_now_iso() {
    std::time_t now = std::chrono::system_clock::to_time_t(std::chrono::system_clock::now());
    std::tm tm_utc{};
    if (const std::tm* p = std::gmtime(&now)) {
        tm_utc = *p;
    }
    char buf[32];
    if (std::strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%SZ", &tm_utc) == 0) {
        return "1970-01-01T00:00:00Z";
    }
    return std::string(buf);
}

std::string trim_ascii(std::string s) {
    while (!s.empty() && (s.back() == '\r' || s.back() == '\n' || s.back() == ' ' || s.back() == '\t')) {
        s.pop_back();
    }
    size_t start = 0;
    while (start < s.size() && (s[start] == ' ' || s[start] == '\t')) {
        ++start;
    }
    return s.substr(start);
}

struct CoreRecord {
    std::string source;
    int index = 0;
    std::string g6;
};

void load_cores_from_file(const std::string& path, std::vector<CoreRecord>& out) {
    std::ifstream f(path);
    if (!f) {
        throw std::runtime_error("cannot read core file: " + path);
    }
    std::string base = std::filesystem::path(path).filename().string();
    std::string raw;
    int local_idx = 0;
    while (std::getline(f, raw)) {
        std::string line = trim_ascii(raw);
        if (line.empty() || line == ">>graph6<<") {
            continue;
        }
        const std::string prefix = ">>graph6<<";
        if (line.rfind(prefix, 0) == 0) {
            line = trim_ascii(line.substr(prefix.size()));
            if (line.empty()) continue;
        }
        if (line.size() != 145 || line[0] != 'i') {
            throw std::runtime_error("expected order-42 graph6 (145 chars starting with 'i') in " + path);
        }
        for (char ch : line) {
            if (ch < 63 || ch > 126) {
                throw std::runtime_error("bad graph6 character in " + path);
            }
        }
        if (((line[144] - 63) & 0x7) != 0) {
            throw std::runtime_error("nonzero graph6 padding bits in " + path);
        }
        out.push_back(CoreRecord{base, local_idx, line});
        ++local_idx;
    }
    if (local_idx == 0) {
        throw std::runtime_error("no graph6 records found in " + path);
    }
}

struct Config {
    int n = 43;
    U seed = 1;
    int64_t steps = 200000;
    int noise_pct = 3;
    int perturb = 0;
    int tabu_min = 7;
    int tabu_max = 20;
    int plateau = 2500;
    int kick_min = 2;
    int kick_max = 8;
    int reseed_pct = 25;
    int max_kicks_before_restart = 12;
    int candidate_threshold = 2;
    int max_cands_per_seed = 4;
    double stats_interval_sec = 60.0;
    double max_seconds = 0.0;
    int64_t max_runs = 0;
    int core_index = -1;
    std::string init_mode = "auto";
    std::string extend_mode = "auto";
    std::string color_swap_mode = "auto";
    std::vector<std::string> core_files;
    bool forever = false;
    std::string out_dir;
    std::string threads_note;
};

struct InitMeta {
    std::string init_name = "random";
    std::string core_source;
    int core_index = -1;
    bool color_swap = false;
    std::string extend = "none";
};

struct RunResult {
    int n = 43;
    U seed = 1;
    int64_t steps_budget = 0;
    int64_t performed = 0;
    int64_t kicks = 0;
    int64_t restarts = 0;
    int initial_bad = 0;
    int best_bad = 0;
    int64_t best_at = 0;
    InitMeta meta;
    std::string graph6;
    bool best_emitted = false;
};

std::string format_candidate_json(const RunResult& r, const Config& cfg) {
    std::ostringstream oss;
    oss << "{\"schema\":\"fmgrid-direct-v2\""
        << ",\"n\":" << r.n
        << ",\"seed\":\"" << r.seed << "\""
        << ",\"steps\":" << r.steps_budget
        << ",\"performed\":" << r.performed
        << ",\"kicks\":" << r.kicks
        << ",\"restarts\":" << r.restarts
        << ",\"noise_pct\":" << cfg.noise_pct
        << ",\"tabu_min\":" << cfg.tabu_min
        << ",\"tabu_max\":" << cfg.tabu_max
        << ",\"plateau\":" << cfg.plateau
        << ",\"init\":\"" << json_escape(r.meta.init_name) << "\""
        << ",\"core_source\":\"" << json_escape(r.meta.core_source) << "\""
        << ",\"core_index\":" << r.meta.core_index
        << ",\"color_swap\":" << (r.meta.color_swap ? "true" : "false")
        << ",\"extend\":\"" << json_escape(r.meta.extend) << "\""
        << ",\"perturb\":" << cfg.perturb
        << ",\"initial_bad\":" << r.initial_bad
        << ",\"best_bad\":" << r.best_bad
        << ",\"best_at\":" << r.best_at
        << ",\"threads_note\":\"" << json_escape(cfg.threads_note) << "\""
        << ",\"ts_utc\":\"" << utc_now_iso() << "\""
        << ",\"graph6\":\"" << json_escape(r.graph6) << "\"}";
    return oss.str();
}

std::string format_stats_json(
    const Config& cfg,
    double elapsed_sec,
    U start_seed,
    U current_seed,
    int64_t runs_completed,
    int64_t total_steps,
    int64_t total_kicks,
    int64_t total_restarts,
    int64_t candidates_written,
    int best_bad_overall,
    U best_seed,
    const std::string& stop_reason
) {
    double rate = (elapsed_sec > 1e-6) ? (static_cast<double>(total_steps) / elapsed_sec) : 0.0;
    std::ostringstream oss;
    oss << std::fixed << std::setprecision(2)
        << "{\"schema\":\"fmgrid-stats-v2\""
        << ",\"ts_utc\":\"" << utc_now_iso() << "\""
        << ",\"elapsed_sec\":" << elapsed_sec
        << ",\"threads_note\":\"" << json_escape(cfg.threads_note) << "\""
        << ",\"start_seed\":\"" << start_seed << "\""
        << ",\"current_seed\":\"" << current_seed << "\""
        << ",\"runs_completed\":" << runs_completed
        << ",\"total_steps\":" << total_steps
        << ",\"steps_per_sec\":" << rate
        << ",\"total_kicks\":" << total_kicks
        << ",\"total_restarts\":" << total_restarts
        << ",\"candidates_written\":" << candidates_written
        << ",\"best_bad_overall\":" << best_bad_overall
        << ",\"best_seed\":\"" << best_seed << "\""
        << ",\"stop_reason\":\"" << json_escape(stop_reason) << "\"}";
    return oss.str();
}

struct Search2 {
    int n;
    U full;
    std::mt19937_64 rng;
    G graph[2]{};
    std::vector<U> bad;
    std::unordered_map<U, size_t> where;

    Search2(int n_, U seed) : n(n_), full(bit(n_) - 1), rng(seed) {}

    // Rejection sampling makes bounded RNG draws independent of STL distributions.
    U draw(U bound_n) {
        U x;
        U limit = (U{0} - bound_n) % bound_n;
        do {
            x = rng();
        } while (x < limit);
        return x % bound_n;
    }

    static void set_edge_in(G g[2], int i, int j, int c) {
        g[c][i] |= bit(j);
        g[c][j] |= bit(i);
        g[c ^ 1][i] &= ~bit(j);
        g[c ^ 1][j] &= ~bit(i);
    }

    void set_edge(int i, int j, int c) {
        set_edge_in(graph, i, j, c);
    }

    int color(int i, int j) const {
        return (graph[1][i] & bit(j)) ? 1 : 0;
    }

    void add(U s) {
        if (!where.emplace(s, bad.size()).second) {
            throw std::logic_error("duplicate monochromatic 5-set");
        }
        bad.push_back(s);
    }

    void remove(U s) {
        auto it = where.find(s);
        if (it == where.end()) {
            throw std::logic_error("missing monochromatic 5-set");
        }
        size_t i = it->second;
        if (i + 1 < bad.size()) {
            bad[i] = bad.back();
            where.at(bad[i]) = i;
        }
        where.erase(it);
        bad.pop_back();
    }

    template <class F>
    static void cliques(const G& g, U v, int k, U chosen, F& f) {
        if (k == 1) {
            while (v) {
                U b = v & (U{0} - v);
                v ^= b;
                f(chosen | b);
            }
            return;
        }
        while (__builtin_popcountll(v) >= k) {
            int i = low(v);
            v &= v - 1;
            cliques(g, v & g[i], k - 1, chosen | bit(i), f);
        }
    }

    static int triangles(const G& g, U v) {
        int total = 0;
        while (v) {
            int i = low(v);
            v &= v - 1;
            U w = v & g[i];
            while (w) {
                int j = low(w);
                w &= w - 1;
                total += __builtin_popcountll(w & g[j]);
            }
        }
        return total;
    }

    int delta(int i, int j) const {
        int c = color(i, j);
        int rem = triangles(graph[c], graph[c][i] & graph[c][j]);
        int add_c = triangles(graph[c ^ 1], graph[c ^ 1][i] & graph[c ^ 1][j]);
        return add_c - rem;
    }

    void flip(int i, int j) {
        int c = color(i, j);
        U pair = bit(i) | bit(j);
        auto rm = [&](U s) { remove(s); };
        auto ad = [&](U s) { add(s); };
        cliques(graph[c], graph[c][i] & graph[c][j], 3, pair, rm);
        cliques(graph[c ^ 1], graph[c ^ 1][i] & graph[c ^ 1][j], 3, pair, ad);
        set_edge(i, j, c ^ 1);
    }

    void sync_to(const G target[2]) {
        for (int j = 1; j < n; ++j) {
            U diff = (graph[1][j] ^ target[1][j]) & (bit(j) - 1);
            while (diff) {
                int i = low(diff);
                diff &= diff - 1;
                flip(i, j);
            }
        }
    }

    void clear_vertex_in(G g[2], int u) const {
        U keep = ~bit(u);
        g[0][u] = 0;
        g[1][u] = 0;
        for (int v = 0; v < n; ++v) {
            g[0][v] &= keep;
            g[1][v] &= keep;
        }
    }

    void greedy_row_in(G g[2], int u) {
        clear_vertex_in(g, u);
        std::vector<int> order;
        order.reserve(static_cast<size_t>(n - 1));
        for (int v = 0; v < n; ++v) {
            if (v != u) order.push_back(v);
        }
        for (size_t idx = 0; idx < order.size(); ++idx) {
            size_t r = idx + static_cast<size_t>(draw(order.size() - idx));
            std::swap(order[idx], order[r]);
        }
        for (int v : order) {
            int c0 = triangles(g[0], g[0][u] & g[0][v]);
            int c1 = triangles(g[1], g[1][u] & g[1][v]);
            int pick = (c0 < c1) ? 0 : (c1 < c0 ? 1 : static_cast<int>(draw(2)));
            set_edge_in(g, u, v, pick);
        }
        for (int pass = 0; pass < 2; ++pass) {
            bool improved = false;
            for (size_t idx = 0; idx < order.size(); ++idx) {
                size_t r = idx + static_cast<size_t>(draw(order.size() - idx));
                std::swap(order[idx], order[r]);
            }
            for (int v : order) {
                int c = (g[1][u] & bit(v)) ? 1 : 0;
                int rem = triangles(g[c], g[c][u] & g[c][v]);
                int add_c = triangles(g[c ^ 1], g[c ^ 1][u] & g[c ^ 1][v]);
                if (add_c < rem) {
                    set_edge_in(g, u, v, c ^ 1);
                    improved = true;
                }
            }
            if (!improved) break;
        }
    }

    void populate_bad() {
        bad.clear();
        where.clear();
        auto add_fn = [&](U s) { add(s); };
        cliques(graph[0], full, 5, 0, add_fn);
        cliques(graph[1], full, 5, 0, add_fn);
    }

    void init_state(const std::vector<CoreRecord>& cores, const Config& cfg, InitMeta& meta) {
        graph[0].fill(0);
        graph[1].fill(0);
        if (cores.empty()) {
            for (int j = 1; j < n; ++j) {
                for (int i = 0; i < j; ++i) {
                    set_edge(i, j, static_cast<int>(draw(2)));
                }
            }
            meta = InitMeta{"random", "", -1, false, "none"};
        } else {
            size_t idx = (cfg.core_index >= 0)
                             ? (static_cast<size_t>(cfg.core_index) % cores.size())
                             : static_cast<size_t>(draw(cores.size()));
            bool swap_c = false;
            if (cfg.color_swap_mode == "yes") {
                swap_c = true;
            } else if (cfg.color_swap_mode == "no") {
                swap_c = false;
            } else {
                swap_c = (draw(2) == 1);
            }
            const CoreRecord& rec = cores[idx];
            int k = 0;
            for (int j = 0; j < 42; ++j) {
                for (int i = 0; i < j; ++i, ++k) {
                    int c = ((rec.g6[static_cast<size_t>(1 + k / 6)] - 63) >> (5 - k % 6)) & 1;
                    if (swap_c) c ^= 1;
                    set_edge(i, j, c);
                }
            }
            if (cfg.perturb > 0) {
                std::vector<std::pair<int, int>> core_edges;
                core_edges.reserve(861);
                for (int j = 1; j < 42; ++j) {
                    for (int i = 0; i < j; ++i) {
                        core_edges.emplace_back(i, j);
                    }
                }
                for (int q = 0; q < cfg.perturb; ++q) {
                    size_t r = static_cast<size_t>(q) + static_cast<size_t>(draw(core_edges.size() - static_cast<size_t>(q)));
                    std::swap(core_edges[static_cast<size_t>(q)], core_edges[r]);
                    int i = core_edges[static_cast<size_t>(q)].first;
                    int j = core_edges[static_cast<size_t>(q)].second;
                    set_edge(i, j, color(i, j) ^ 1);
                }
            }
            std::string ext = "none";
            if (n == 43) {
                bool use_greedy = false;
                if (cfg.extend_mode == "greedy") {
                    use_greedy = true;
                } else if (cfg.extend_mode == "random") {
                    use_greedy = false;
                } else {
                    use_greedy = (draw(2) == 1);
                }
                if (use_greedy) {
                    greedy_row_in(graph, 42);
                    ext = "greedy";
                } else {
                    for (int i = 0; i < 42; ++i) {
                        set_edge(i, 42, static_cast<int>(draw(2)));
                    }
                    ext = "random";
                }
            }
            meta = InitMeta{"core42", rec.source, rec.index, swap_c, ext};
        }
        populate_bad();
    }

    std::string encode() const {
        std::string s(1, static_cast<char>(63 + n));
        int k = 0;
        int ch = 0;
        for (int j = 1; j < n; ++j) {
            for (int i = 0; i < j; ++i) {
                ch = (ch << 1) | color(i, j);
                if (++k == 6) {
                    s += static_cast<char>(63 + ch);
                    k = 0;
                    ch = 0;
                }
            }
        }
        if (k) {
            s += static_cast<char>(63 + (ch << (6 - k)));
        }
        return s;
    }

    int random_tenure(const Config& cfg) {
        return cfg.tabu_min + static_cast<int>(draw(static_cast<U>(cfg.tabu_max - cfg.tabu_min + 1)));
    }

    void kick_vertex_row(const Config& cfg, int64_t step, int64_t (&tabu_until)[43][43]) {
        int u = static_cast<int>(draw(static_cast<U>(n)));
        if (!bad.empty() && draw(2) == 0) {
            U b = bad[static_cast<size_t>(draw(bad.size()))];
            int target_k = static_cast<int>(draw(5));
            for (int t = 0; t < target_k; ++t) {
                b &= b - 1;
            }
            u = low(b);
        }
        int changed = 0;
        if (draw(2) == 0) {
            G tmp[2] = {graph[0], graph[1]};
            greedy_row_in(tmp, u);
            U diff = (graph[1][u] ^ tmp[1][u]) & (full ^ bit(u));
            while (diff) {
                int v = low(diff);
                diff &= diff - 1;
                flip(u, v);
                int ten = random_tenure(cfg);
                tabu_until[u][v] = tabu_until[v][u] = step + ten;
                ++changed;
            }
        } else {
            for (int v = 0; v < n; ++v) {
                if (v == u) continue;
                int nc = static_cast<int>(draw(2));
                if (nc != color(u, v)) {
                    flip(u, v);
                    int ten = random_tenure(cfg);
                    tabu_until[u][v] = tabu_until[v][u] = step + ten;
                    ++changed;
                }
            }
        }
        if (changed == 0) {
            // Ensure the kick always moves away from the current state.
            int flips_needed = std::min(2, n - 1);
            std::vector<int> others;
            others.reserve(static_cast<size_t>(n - 1));
            for (int v = 0; v < n; ++v) {
                if (v != u) others.push_back(v);
            }
            for (int q = 0; q < flips_needed; ++q) {
                size_t r = static_cast<size_t>(q) + static_cast<size_t>(draw(others.size() - static_cast<size_t>(q)));
                std::swap(others[static_cast<size_t>(q)], others[r]);
                int v = others[static_cast<size_t>(q)];
                flip(u, v);
                int ten = random_tenure(cfg);
                tabu_until[u][v] = tabu_until[v][u] = step + ten;
            }
        }
    }

    void kick_k_flips(const Config& cfg, int64_t step, int64_t (&tabu_until)[43][43]) {
        int max_edges = n * (n - 1) / 2;
        int k = cfg.kick_min + static_cast<int>(draw(static_cast<U>(cfg.kick_max - cfg.kick_min + 1)));
        if (k > max_edges) k = max_edges;

        std::vector<int> bad_verts;
        if (!bad.empty()) {
            U bv = 0;
            for (U b : bad) bv |= b;
            while (bv) {
                bad_verts.push_back(low(bv));
                bv &= bv - 1;
            }
        }

        std::array<U, 43> kicked{};
        int picked = 0;
        int biased_target = bad_verts.empty() ? 0 : (k + 1) / 2;
        int attempts = 0;
        while (picked < k && attempts < 128) {
            ++attempts;
            int x = 0;
            int y = 0;
            if (picked < biased_target && !bad_verts.empty()) {
                x = bad_verts[static_cast<size_t>(draw(bad_verts.size()))];
                y = static_cast<int>(draw(static_cast<U>(n - 1)));
                if (y >= x) ++y;
            } else {
                x = static_cast<int>(draw(static_cast<U>(n)));
                y = static_cast<int>(draw(static_cast<U>(n - 1)));
                if (y >= x) ++y;
            }
            if (x > y) std::swap(x, y);
            if (kicked[x] & bit(y)) continue;
            kicked[x] |= bit(y);
            flip(x, y);
            int ten = random_tenure(cfg);
            tabu_until[x][y] = tabu_until[y][x] = step + ten;
            ++picked;
        }
        // Deterministic fallback if random draws collided on tiny n.
        for (int j = 1; j < n && picked < k; ++j) {
            for (int i = 0; i < j && picked < k; ++i) {
                if (!(kicked[i] & bit(j))) {
                    kicked[i] |= bit(j);
                    flip(i, j);
                    int ten = random_tenure(cfg);
                    tabu_until[i][j] = tabu_until[j][i] = step + ten;
                    ++picked;
                }
            }
        }
    }

    template <class OnTick, class OnLow>
    RunResult run_seed(
        const std::vector<CoreRecord>& cores,
        const Config& cfg,
        U run_seed_val,
        OnTick&& on_tick,
        OnLow&& on_low
    ) {
        InitMeta cur_meta;
        init_state(cores, cfg, cur_meta);

        int64_t tabu_until[43][43]{};
        const int initial_bad = static_cast<int>(bad.size());
        int best = initial_bad;
        int64_t best_at = 0;
        std::string best_witness = encode();
        InitMeta best_meta = cur_meta;
        std::unordered_set<std::string> emitted_g6;
        int emitted_ge2 = 0;
        G last_low_g{};
        bool has_last_low = false;

        G anchor_graph[2] = {graph[0], graph[1]};
        int anchor_bad = initial_bad;
        G phase_best_graph[2] = {graph[0], graph[1]};
        int phase_best_bad = initial_bad;

        int64_t performed = 0;
        int64_t kicks = 0;
        int64_t restarts = 0;
        int steps_since_phase_improve = 0;
        int kicks_since_best_improve = 0;

        auto make_snapshot = [&]() {
            RunResult r;
            r.n = n;
            r.seed = run_seed_val;
            r.steps_budget = cfg.steps;
            r.performed = performed;
            r.kicks = kicks;
            r.restarts = restarts;
            r.initial_bad = initial_bad;
            r.best_bad = best;
            r.best_at = best_at;
            r.meta = best_meta;
            r.graph6 = best_witness;
            r.best_emitted = (emitted_g6.count(best_witness) > 0);
            return r;
        };

        auto maybe_emit_current = [&](int64_t step_now, int now_bad) {
            if (now_bad > cfg.candidate_threshold) return;
            if (now_bad >= 2 && cfg.max_cands_per_seed > 0 && emitted_ge2 >= cfg.max_cands_per_seed) return;
            if (has_last_low && graph[1] == last_low_g) return;
            last_low_g = graph[1];
            has_last_low = true;
            std::string g6 = encode();
            if (!emitted_g6.insert(g6).second) return;
            if (now_bad >= 2) ++emitted_ge2;
            RunResult snap;
            snap.n = n;
            snap.seed = run_seed_val;
            snap.steps_budget = cfg.steps;
            snap.performed = performed;
            snap.kicks = kicks;
            snap.restarts = restarts;
            snap.initial_bad = initial_bad;
            snap.best_bad = now_bad;
            snap.best_at = step_now;
            snap.meta = cur_meta;
            snap.graph6 = std::move(g6);
            snap.best_emitted = true;
            on_low(snap);
        };

        maybe_emit_current(0, initial_bad);

        std::vector<std::pair<int, int>> cand;
        cand.reserve(160);

        for (int64_t step = 1; step <= cfg.steps && best > 0; ++step) {
            if ((step & 255) == 0 && g_stop_signal != 0) {
                break;
            }
            if ((step & 4095) == 0) {
                if (!on_tick(performed, kicks, restarts, best)) {
                    break;
                }
            }
            if (bad.empty()) {
                break;
            }
            performed = step;

            cand.clear();
            if (bad.size() <= 16) {
                std::array<U, 43> seen{};
                for (U b : bad) {
                    for (U v = b; v;) {
                        int i = low(v);
                        v &= v - 1;
                        for (U w = v; w; w &= w - 1) {
                            int j = low(w);
                            if (!(seen[i] & bit(j))) {
                                seen[i] |= bit(j);
                                cand.emplace_back(i, j);
                            }
                        }
                    }
                }
            } else {
                U b = bad[static_cast<size_t>(draw(bad.size()))];
                for (U v = b; v;) {
                    int i = low(v);
                    v &= v - 1;
                    for (U w = v; w; w &= w - 1) {
                        cand.emplace_back(i, low(w));
                    }
                }
            }

            const int cur_bad = static_cast<int>(bad.size());
            size_t pick = 0;
            if (cfg.noise_pct > 0 && draw(100) < static_cast<U>(cfg.noise_pct)) {
                U non_tabu_seen = 0;
                for (size_t idx = 0; idx < cand.size(); ++idx) {
                    int x = cand[idx].first;
                    int y = cand[idx].second;
                    if (step >= tabu_until[x][y]) {
                        if (draw(++non_tabu_seen) == 0) {
                            pick = idx;
                        }
                    }
                }
                if (non_tabu_seen == 0) {
                    pick = static_cast<size_t>(draw(cand.size()));
                }
            } else {
                bool found_adm = false;
                int best_adm_d = std::numeric_limits<int>::max();
                U adm_ties = 0;
                size_t adm_pick = 0;

                int best_all_d = std::numeric_limits<int>::max();
                int64_t best_all_tabu = std::numeric_limits<int64_t>::max();
                U all_ties = 0;
                size_t all_pick = 0;

                for (size_t idx = 0; idx < cand.size(); ++idx) {
                    int x = cand[idx].first;
                    int y = cand[idx].second;
                    int d = delta(x, y);
                    int64_t tu = tabu_until[x][y];
                    bool is_tabu = (step < tu);
                    bool aspires = (cur_bad + d < best);
                    if (!is_tabu || aspires) {
                        if (!found_adm || d < best_adm_d) {
                            found_adm = true;
                            best_adm_d = d;
                            adm_ties = 1;
                            adm_pick = idx;
                        } else if (d == best_adm_d && draw(++adm_ties) == 0) {
                            adm_pick = idx;
                        }
                    }
                    if (d < best_all_d || (d == best_all_d && tu < best_all_tabu)) {
                        best_all_d = d;
                        best_all_tabu = tu;
                        all_ties = 1;
                        all_pick = idx;
                    } else if (d == best_all_d && tu == best_all_tabu && draw(++all_ties) == 0) {
                        all_pick = idx;
                    }
                }
                pick = found_adm ? adm_pick : all_pick;
            }

            int fx = cand[pick].first;
            int fy = cand[pick].second;
            flip(fx, fy);
            int ten = random_tenure(cfg);
            tabu_until[fx][fy] = tabu_until[fy][fx] = step + ten;

            int now_bad = static_cast<int>(bad.size());
            if (now_bad < best) {
                best = now_bad;
                best_at = step;
                best_witness = encode();
                best_meta = cur_meta;
                anchor_graph[0] = graph[0];
                anchor_graph[1] = graph[1];
                anchor_bad = now_bad;
                kicks_since_best_improve = 0;
            }
            if (now_bad <= cfg.candidate_threshold) {
                maybe_emit_current(step, now_bad);
            }
            if (now_bad < phase_best_bad) {
                phase_best_bad = now_bad;
                phase_best_graph[0] = graph[0];
                phase_best_graph[1] = graph[1];
                steps_since_phase_improve = 0;
            } else {
                ++steps_since_phase_improve;
            }

            if (best > 0 && cfg.plateau > 0 && steps_since_phase_improve >= cfg.plateau) {
                ++kicks_since_best_improve;
                if (cfg.max_kicks_before_restart > 0 && kicks_since_best_improve > cfg.max_kicks_before_restart) {
                    ++restarts;
                    kicks_since_best_improve = 0;
                    init_state(cores, cfg, cur_meta);
                    for (int a = 0; a < 43; ++a) {
                        for (int b = 0; b < 43; ++b) {
                            tabu_until[a][b] = 0;
                        }
                    }
                    now_bad = static_cast<int>(bad.size());
                    if (now_bad < best) {
                        best = now_bad;
                        best_at = step;
                        best_witness = encode();
                        best_meta = cur_meta;
                    }
                    if (now_bad <= cfg.candidate_threshold) {
                        maybe_emit_current(step, now_bad);
                    }
                    anchor_graph[0] = graph[0];
                    anchor_graph[1] = graph[1];
                    anchor_bad = now_bad;
                    phase_best_graph[0] = graph[0];
                    phase_best_graph[1] = graph[1];
                    phase_best_bad = now_bad;
                    steps_since_phase_improve = 0;
                } else {
                    ++kicks;
                    bool accept_phase =
                        (phase_best_bad <= anchor_bad) ||
                        (phase_best_bad <= best + 4 && draw(100) < 25);
                    if (accept_phase) {
                        anchor_graph[0] = phase_best_graph[0];
                        anchor_graph[1] = phase_best_graph[1];
                        anchor_bad = phase_best_bad;
                    }
                    sync_to(anchor_graph);

                    if (cfg.reseed_pct > 0 && draw(100) < static_cast<U>(cfg.reseed_pct)) {
                        kick_vertex_row(cfg, step, tabu_until);
                    } else {
                        kick_k_flips(cfg, step, tabu_until);
                    }

                    now_bad = static_cast<int>(bad.size());
                    if (now_bad < best) {
                        best = now_bad;
                        best_at = step;
                        best_witness = encode();
                        best_meta = cur_meta;
                        anchor_graph[0] = graph[0];
                        anchor_graph[1] = graph[1];
                        anchor_bad = now_bad;
                        kicks_since_best_improve = 0;
                    }
                    if (now_bad <= cfg.candidate_threshold) {
                        maybe_emit_current(step, now_bad);
                    }
                    phase_best_graph[0] = graph[0];
                    phase_best_graph[1] = graph[1];
                    phase_best_bad = now_bad;
                    steps_since_phase_improve = 0;
                }
            }
        }

        return make_snapshot();
    }
};

U parse_u64(const std::string& val, const char* name) {
    if (val.empty() || val[0] == '-') {
        throw std::runtime_error(std::string("invalid unsigned integer for ") + name + ": " + val);
    }
    size_t pos = 0;
    U out = std::stoull(val, &pos);
    if (pos != val.size()) {
        throw std::runtime_error(std::string("trailing characters for ") + name + ": " + val);
    }
    return out;
}

int64_t parse_i64(const std::string& val, const char* name) {
    if (val.empty()) {
        throw std::runtime_error(std::string("empty integer for ") + name);
    }
    size_t pos = 0;
    int64_t out = std::stoll(val, &pos);
    if (pos != val.size()) {
        throw std::runtime_error(std::string("trailing characters for ") + name + ": " + val);
    }
    return out;
}

double parse_double(const std::string& val, const char* name) {
    if (val.empty()) {
        throw std::runtime_error(std::string("empty number for ") + name);
    }
    size_t pos = 0;
    double out = std::stod(val, &pos);
    if (pos != val.size()) {
        throw std::runtime_error(std::string("trailing characters for ") + name + ": " + val);
    }
    return out;
}

void print_usage(std::ostream& os) {
    os << "Usage: search2 [options]\n"
       << "  --n N                     Graph order 5..43 (default 43)\n"
       << "  --seed S                  Starting uint64 RNG seed (default 1)\n"
       << "  --steps K                 Steps per seed run (default 200000)\n"
       << "  --core-file PATH          42-vertex .g6 core file (repeatable)\n"
       << "  --core-index IDX          Fixed core index, or -1 for per-seed random (default -1)\n"
       << "  --init auto|core|random   Initialization source (default auto)\n"
       << "  --extend auto|random|greedy  Vertex-43 edge row init (default auto)\n"
       << "  --color-swap auto|yes|no  Optional core color swap (default auto)\n"
       << "  --perturb P               Core edge flips on init, 0..861 (default 0)\n"
       << "  --noise-pct P             Random move percentage 0..100 (default 3)\n"
       << "  --tabu-min A              Minimum tabu tenure (default 7)\n"
       << "  --tabu-max B              Maximum tabu tenure (default 20)\n"
       << "  --plateau N               Stuck steps before ILS kick (default 2500)\n"
       << "  --kick-min K1             Minimum random flip kick size (default 2)\n"
       << "  --kick-max K2             Maximum random flip kick size (default 8)\n"
       << "  --reseed-pct P            Percent of kicks that reseed one vertex row (default 25)\n"
       << "  --max-kicks-before-restart R  Kicks without best improvement before restart (default 12)\n"
       << "  --forever                 Run seeds S, S+1, ... until SIGTERM or limit\n"
       << "  --out DIR                 Output directory for stats.jsonl and candidates.jsonl\n"
       << "  --threads-note TEXT       Label recorded in stats and candidates\n"
       << "  --candidate-threshold T   Write candidates with best_bad <= T (default 2)\n"
       << "  --max-cands-per-seed M    Max distinct bad>=2 graphs emitted per seed, 0=unlimited (default 4; bad<=1 never capped)\n"
       << "  --stats-interval SEC      Seconds between stats.jsonl lines (default 60)\n"
       << "  --max-seconds SEC         Stop --forever cleanly after SEC seconds (0=unlimited)\n"
       << "  --max-runs R              Stop --forever cleanly after R seed runs (0=unlimited)\n"
       << "  --help                    Show this help\n";
}

Config parse_args(int argc, char** argv) {
    Config cfg;
    auto need_val = [&](int& i, const char* opt) -> std::string {
        if (i + 1 >= argc) {
            throw std::runtime_error(std::string("missing value for ") + opt);
        }
        return std::string(argv[++i]);
    };
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "--help" || a == "-h") {
            print_usage(std::cout);
            std::exit(0);
        } else if (a == "--n") {
            cfg.n = static_cast<int>(parse_i64(need_val(i, "--n"), "--n"));
        } else if (a == "--seed") {
            cfg.seed = parse_u64(need_val(i, "--seed"), "--seed");
        } else if (a == "--steps") {
            cfg.steps = parse_i64(need_val(i, "--steps"), "--steps");
        } else if (a == "--core-file") {
            cfg.core_files.push_back(need_val(i, "--core-file"));
        } else if (a == "--core-index") {
            cfg.core_index = static_cast<int>(parse_i64(need_val(i, "--core-index"), "--core-index"));
        } else if (a == "--init") {
            cfg.init_mode = need_val(i, "--init");
        } else if (a == "--extend") {
            cfg.extend_mode = need_val(i, "--extend");
        } else if (a == "--color-swap") {
            cfg.color_swap_mode = need_val(i, "--color-swap");
        } else if (a == "--perturb") {
            cfg.perturb = static_cast<int>(parse_i64(need_val(i, "--perturb"), "--perturb"));
        } else if (a == "--noise-pct") {
            cfg.noise_pct = static_cast<int>(parse_i64(need_val(i, "--noise-pct"), "--noise-pct"));
        } else if (a == "--tabu-min") {
            cfg.tabu_min = static_cast<int>(parse_i64(need_val(i, "--tabu-min"), "--tabu-min"));
        } else if (a == "--tabu-max") {
            cfg.tabu_max = static_cast<int>(parse_i64(need_val(i, "--tabu-max"), "--tabu-max"));
        } else if (a == "--plateau") {
            cfg.plateau = static_cast<int>(parse_i64(need_val(i, "--plateau"), "--plateau"));
        } else if (a == "--kick-min") {
            cfg.kick_min = static_cast<int>(parse_i64(need_val(i, "--kick-min"), "--kick-min"));
        } else if (a == "--kick-max") {
            cfg.kick_max = static_cast<int>(parse_i64(need_val(i, "--kick-max"), "--kick-max"));
        } else if (a == "--reseed-pct") {
            cfg.reseed_pct = static_cast<int>(parse_i64(need_val(i, "--reseed-pct"), "--reseed-pct"));
        } else if (a == "--max-kicks-before-restart") {
            cfg.max_kicks_before_restart = static_cast<int>(
                parse_i64(need_val(i, "--max-kicks-before-restart"), "--max-kicks-before-restart"));
        } else if (a == "--candidate-threshold") {
            cfg.candidate_threshold = static_cast<int>(
                parse_i64(need_val(i, "--candidate-threshold"), "--candidate-threshold"));
        } else if (a == "--max-cands-per-seed") {
            cfg.max_cands_per_seed = static_cast<int>(
                parse_i64(need_val(i, "--max-cands-per-seed"), "--max-cands-per-seed"));
        } else if (a == "--stats-interval") {
            cfg.stats_interval_sec = parse_double(need_val(i, "--stats-interval"), "--stats-interval");
        } else if (a == "--max-seconds") {
            cfg.max_seconds = parse_double(need_val(i, "--max-seconds"), "--max-seconds");
        } else if (a == "--max-runs") {
            cfg.max_runs = parse_i64(need_val(i, "--max-runs"), "--max-runs");
        } else if (a == "--forever") {
            cfg.forever = true;
        } else if (a == "--out") {
            cfg.out_dir = need_val(i, "--out");
        } else if (a == "--threads-note") {
            cfg.threads_note = need_val(i, "--threads-note");
        } else {
            throw std::runtime_error("unknown option: " + a);
        }
    }

    if (cfg.n < 5 || cfg.n > 43) throw std::runtime_error("--n must be in 5..43");
    if (cfg.steps < 0 || cfg.steps > 1000000000LL) throw std::runtime_error("--steps out of range");
    if (cfg.noise_pct < 0 || cfg.noise_pct > 100) throw std::runtime_error("--noise-pct must be in 0..100");
    if (cfg.perturb < 0 || cfg.perturb > 861) throw std::runtime_error("--perturb must be in 0..861");
    if (cfg.tabu_min < 0 || cfg.tabu_max < cfg.tabu_min || cfg.tabu_max > 1000000) {
        throw std::runtime_error("invalid tabu tenure range");
    }
    if (cfg.plateau < 0) throw std::runtime_error("--plateau must be >= 0");
    if (cfg.kick_min < 1 || cfg.kick_max < cfg.kick_min || cfg.kick_max > 903) {
        throw std::runtime_error("invalid kick range");
    }
    if (cfg.reseed_pct < 0 || cfg.reseed_pct > 100) throw std::runtime_error("--reseed-pct must be in 0..100");
    if (cfg.max_kicks_before_restart < 0) throw std::runtime_error("--max-kicks-before-restart must be >= 0");
    if (cfg.candidate_threshold < 0) throw std::runtime_error("--candidate-threshold must be >= 0");
    if (cfg.max_cands_per_seed < 0) throw std::runtime_error("--max-cands-per-seed must be >= 0");
    if (!std::isfinite(cfg.stats_interval_sec) || cfg.stats_interval_sec <= 0.0) {
        throw std::runtime_error("--stats-interval must be finite and > 0");
    }
    if (!std::isfinite(cfg.max_seconds) || cfg.max_seconds < 0.0) {
        throw std::runtime_error("--max-seconds must be finite and >= 0");
    }
    if (cfg.max_runs < 0) throw std::runtime_error("--max-runs must be >= 0");
    if (cfg.core_index < -1) throw std::runtime_error("--core-index must be >= -1");
    if (cfg.init_mode != "auto" && cfg.init_mode != "core" && cfg.init_mode != "random") {
        throw std::runtime_error("--init must be auto, core, or random");
    }
    if (cfg.extend_mode != "auto" && cfg.extend_mode != "random" && cfg.extend_mode != "greedy") {
        throw std::runtime_error("--extend must be auto, random, or greedy");
    }
    if (cfg.color_swap_mode != "auto" && cfg.color_swap_mode != "yes" && cfg.color_swap_mode != "no") {
        throw std::runtime_error("--color-swap must be auto, yes, or no");
    }
    if (cfg.forever && cfg.out_dir.empty()) {
        throw std::runtime_error("--forever requires --out DIR");
    }
    return cfg;
}

std::vector<CoreRecord> resolve_cores(const Config& cfg) {
    std::vector<CoreRecord> cores;
    if (!cfg.core_files.empty()) {
        if (cfg.n < 42) {
            throw std::runtime_error("42-vertex core requires --n >= 42");
        }
        if (cfg.init_mode == "random") {
            throw std::runtime_error("--core-file cannot be combined with --init random");
        }
        for (const auto& path : cfg.core_files) {
            load_cores_from_file(path, cores);
        }
    } else if (cfg.init_mode == "core" || (cfg.init_mode == "auto" && cfg.n >= 42)) {
        if (cfg.n < 42) {
            throw std::runtime_error("--init core requires --n >= 42");
        }
        const char* defaults[] = {"data/r55_42some.g6", "data/exoo42.g6"};
        for (const char* path : defaults) {
            std::ifstream probe(path);
            if (probe.good()) {
                probe.close();
                load_cores_from_file(path, cores);
            }
        }
        if (cfg.init_mode == "core" && cores.empty()) {
            throw std::runtime_error("no default 42-core file found (expected data/r55_42some.g6 or data/exoo42.g6)");
        }
    }
    if (cores.empty() && cfg.perturb != 0) {
        throw std::runtime_error("--perturb requires a 42-vertex core");
    }
    return cores;
}

void append_line(const std::filesystem::path& path, const std::string& line) {
    std::ofstream ofs(path, std::ios::app | std::ios::binary);
    if (!ofs) {
        throw std::runtime_error("cannot open for append: " + path.string());
    }
    std::string payload;
    payload.reserve(line.size() + 1);
    payload.append(line);
    payload.push_back('\n');
    ofs.write(payload.data(), static_cast<std::streamsize>(payload.size()));
    ofs.flush();
    if (!ofs) {
        throw std::runtime_error("write failed: " + path.string());
    }
}

} // namespace

int main(int argc, char** argv) {
    try {
        std::signal(SIGTERM, fmgrid_handle_signal);
        std::signal(SIGINT, fmgrid_handle_signal);

        Config cfg = parse_args(argc, argv);
        std::vector<CoreRecord> cores = resolve_cores(cfg);

        if (!cfg.forever) {
            Search2 s(cfg.n, cfg.seed);
            auto noop_tick = [](int64_t, int64_t, int64_t, int) { return g_stop_signal == 0; };
            auto noop_low = [](const RunResult&) {};
            RunResult res = s.run_seed(cores, cfg, cfg.seed, noop_tick, noop_low);
            std::string line = format_candidate_json(res, cfg);
            std::cout << line << '\n' << std::flush;
            if (!cfg.out_dir.empty()) {
                std::filesystem::path out_dir(cfg.out_dir);
                std::filesystem::create_directories(out_dir);
                if (res.best_bad <= cfg.candidate_threshold) {
                    append_line(out_dir / "candidates.jsonl", line);
                }
            }
            return 0;
        }

        std::filesystem::path out_dir(cfg.out_dir);
        std::filesystem::create_directories(out_dir);
        std::filesystem::path stats_path = out_dir / "stats.jsonl";
        std::filesystem::path cand_path = out_dir / "candidates.jsonl";

        const auto start_tp = Clock::now();
        auto last_stats_tp = start_tp;

        const U start_seed = cfg.seed;
        U current_seed = start_seed;
        U last_seed = start_seed;
        int64_t runs_completed = 0;
        int64_t completed_steps = 0;
        int64_t completed_kicks = 0;
        int64_t completed_restarts = 0;
        int64_t candidates_written = 0;
        int best_bad_overall = std::numeric_limits<int>::max();
        U best_seed = start_seed;
        bool time_limit_hit = false;

        auto elapsed_now = [&]() -> double {
            return std::chrono::duration<double>(Clock::now() - start_tp).count();
        };

        auto emit_stats = [&](U reported_seed, int64_t cur_steps, int64_t cur_kicks, int64_t cur_restarts,
                              int cur_best, const std::string& reason) {
            int overall = std::min(best_bad_overall, cur_best);
            if (overall == std::numeric_limits<int>::max()) overall = -1;
            std::string line = format_stats_json(
                cfg,
                elapsed_now(),
                start_seed,
                reported_seed,
                runs_completed,
                completed_steps + cur_steps,
                completed_kicks + cur_kicks,
                completed_restarts + cur_restarts,
                candidates_written,
                overall,
                best_seed,
                reason
            );
            append_line(stats_path, line);
        };

        while (g_stop_signal == 0) {
            if (cfg.max_runs > 0 && runs_completed >= cfg.max_runs) {
                break;
            }
            if (cfg.max_seconds > 0.0 && elapsed_now() >= cfg.max_seconds) {
                time_limit_hit = true;
                break;
            }

            last_seed = current_seed;
            Search2 s(cfg.n, current_seed);
            auto on_tick = [&](int64_t cur_steps, int64_t cur_kicks, int64_t cur_restarts, int cur_best) -> bool {
                if (g_stop_signal != 0) return false;
                auto now = Clock::now();
                double elapsed = std::chrono::duration<double>(now - start_tp).count();
                if (cfg.max_seconds > 0.0 && elapsed >= cfg.max_seconds) {
                    time_limit_hit = true;
                    return false;
                }
                double since_stats = std::chrono::duration<double>(now - last_stats_tp).count();
                if (since_stats >= cfg.stats_interval_sec) {
                    if (cur_best < best_bad_overall) {
                        best_bad_overall = cur_best;
                        best_seed = current_seed;
                    }
                    emit_stats(current_seed, cur_steps, cur_kicks, cur_restarts, cur_best, "periodic");
                    last_stats_tp = now;
                }
                return true;
            };
            auto on_low = [&](const RunResult& snap) {
                if (snap.best_bad <= cfg.candidate_threshold) {
                    append_line(cand_path, format_candidate_json(snap, cfg));
                    ++candidates_written;
                }
                if (snap.best_bad < best_bad_overall) {
                    best_bad_overall = snap.best_bad;
                    best_seed = snap.seed;
                }
            };

            RunResult res = s.run_seed(cores, cfg, current_seed, on_tick, on_low);
            completed_steps += res.performed;
            completed_kicks += res.kicks;
            completed_restarts += res.restarts;
            ++runs_completed;
            if (res.best_bad < best_bad_overall) {
                best_bad_overall = res.best_bad;
                best_seed = res.seed;
            }
            if (res.best_bad <= cfg.candidate_threshold && !res.best_emitted) {
                append_line(cand_path, format_candidate_json(res, cfg));
                ++candidates_written;
            }

            auto now = Clock::now();
            if (g_stop_signal == 0 && !time_limit_hit) {
                double since_stats = std::chrono::duration<double>(now - last_stats_tp).count();
                if (since_stats >= cfg.stats_interval_sec) {
                    emit_stats(last_seed, 0, 0, 0, best_bad_overall, "periodic");
                    last_stats_tp = now;
                }
            }

            ++current_seed;
            if (time_limit_hit) {
                break;
            }
        }

        std::string reason = "done";
        if (g_stop_signal == SIGTERM) {
            reason = "sigterm";
        } else if (g_stop_signal == SIGINT) {
            reason = "sigint";
        } else if (g_stop_signal != 0) {
            reason = "signal";
        } else if (time_limit_hit) {
            reason = "max_seconds";
        } else if (cfg.max_runs > 0 && runs_completed >= cfg.max_runs) {
            reason = "max_runs";
        }
        emit_stats(last_seed, 0, 0, 0, best_bad_overall, reason);
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 2;
    }
}
