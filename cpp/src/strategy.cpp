#include "apex/strategy.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace apex {

namespace {
bool is_slow(const std::vector<double>& slow, int lap) {
    return lap >= 0 && static_cast<std::size_t>(lap) < slow.size() && !std::isnan(slow[lap]);
}
}  // namespace

double race_time(const TyreModel& m, const Stints& plan, double pit_loss, double start_age,
                 const std::vector<double>& slow) {
    int lap = 1;
    double total = 0.0;
    const int stops = static_cast<int>(plan.size()) - 1;
    for (int i = 0; i <= stops; ++i) {
        const int c = plan[i].first;
        const int n = plan[i].second;
        const double age0 = i == 0 ? start_age : 0.0;
        for (int j = 0; j < n; ++j) {
            if (is_slow(slow, lap)) {
                total += slow[lap];
            } else {
                total += m.lap_time(c, age0 + j, lap);
                if (i > 0 && j == 0) total += m.out_lap_penalty;
            }
            ++lap;
        }
        if (i < stops) total += pit_loss * (is_slow(slow, lap - 1) ? kScPitFactor : 1.0);
    }
    return total;
}

namespace {
// itertools.combinations(range(lo, hi, step), r) in lexicographic order.
template <class F>
void combinations(const std::vector<int>& pool, int r, F&& f) {
    const int n = static_cast<int>(pool.size());
    if (r > n) return;
    std::vector<int> idx(r);
    for (int i = 0; i < r; ++i) idx[i] = i;
    std::vector<int> pick(r);
    while (true) {
        for (int i = 0; i < r; ++i) pick[i] = pool[idx[i]];
        f(pick);
        int i = r - 1;
        while (i >= 0 && idx[i] == i + n - r) --i;
        if (i < 0) return;
        ++idx[i];
        for (int j = i + 1; j < r; ++j) idx[j] = idx[j - 1] + 1;
    }
}
}  // namespace

std::vector<Stints> enumerate_plans(int n_laps, int n_compounds, int max_stops, int min_stint, int step,
                                    bool require_two_compounds) {
    std::vector<Stints> out;
    std::vector<int> pool;
    for (int x = min_stint; x < n_laps - min_stint + 1; x += step) pool.push_back(x);
    for (int stops = 1; stops <= max_stops; ++stops) {
        const int k = stops + 1;
        std::vector<int> seq(k, 0);
        // itertools.product(compounds, repeat=k): last position varies fastest.
        while (true) {
            bool distinct = false;
            for (int i = 1; i < k; ++i) distinct |= seq[i] != seq[0];
            if (!(require_two_compounds && !distinct)) {
                combinations(pool, stops, [&](const std::vector<int>& cuts) {
                    Stints plan;
                    int prev = 0;
                    for (int i = 0; i < k; ++i) {
                        const int end = i < stops ? cuts[i] : n_laps;
                        if (end - prev < min_stint) return;
                        plan.emplace_back(seq[i], end - prev);
                        prev = end;
                    }
                    out.push_back(std::move(plan));
                });
            }
            int pos = k - 1;
            while (pos >= 0 && ++seq[pos] == n_compounds) seq[pos--] = 0;
            if (pos < 0) break;
        }
    }
    return out;
}

std::vector<double> race_times_matrix(const std::vector<TyreModel>& models, const std::vector<Stints>& plans,
                                      double pit_loss) {
    const std::vector<double> green;
    const std::size_t np = plans.size();
    std::vector<double> out(models.size() * np);
    const long nm = static_cast<long>(models.size());
#pragma omp parallel for schedule(static)
    for (long r = 0; r < nm; ++r) {
        for (std::size_t j = 0; j < np; ++j)
            out[static_cast<std::size_t>(r) * np + j] = race_time(models[r], plans[j], pit_loss, 0.0, green);
    }
    return out;
}

Ranked race_times_all(const TyreModel& m, int n_laps, int n_compounds, double pit_loss, int max_stops,
                      int min_stint, int step, bool require_two_compounds) {
    Ranked out;
    out.plans = enumerate_plans(n_laps, n_compounds, max_stops, min_stint, step, require_two_compounds);
    out.times = race_times_matrix({m}, out.plans, pit_loss);
    return out;
}

ScRuns safety_car_runs(const TyreModel& m, int c1, int n1, int c2, int n_laps, double pit_loss,
                       double hazard, int sc_length, double sc_lap_time_factor, int lo, int hi,
                       int n_sims, const std::vector<double>& uniforms) {
    if (uniforms.size() < static_cast<std::size_t>(n_sims) * static_cast<std::size_t>(n_laps))
        throw std::invalid_argument("need n_sims * n_laps uniforms");
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const double sc_time = m.lap_time(c1, 0, 1) * sc_lap_time_factor;
    const Stints plan{{c1, n1}, {c2, n_laps - n1}};
    const int p = n1;
    ScRuns out;
    out.fixed.resize(n_sims);
    out.flexible.resize(n_sims);
    std::size_t u = 0;
    std::vector<double> slow(n_laps + 1);
    for (int i = 0; i < n_sims; ++i) {
        std::fill(slow.begin(), slow.end(), nan);
        int first = -1;
        int lap = 1;
        while (lap <= n_laps) {
            if (uniforms[u++] < hazard) {
                for (int x = lap; x < std::min(lap + sc_length, n_laps + 1); ++x) slow[x] = sc_time;
                if (first < 0) first = lap;
                lap += sc_length;
            } else {
                ++lap;
            }
        }
        const double f = race_time(m, plan, pit_loss, 0.0, slow);
        out.fixed[i] = f;
        if (first >= 0 && lo <= first && first <= hi && first != p && !is_slow(slow, p)) {
            ++out.used;
            const Stints moved{{c1, first}, {c2, n_laps - first}};
            out.flexible[i] = std::min(f, race_time(m, moved, pit_loss, 0.0, slow));
        } else {
            out.flexible[i] = f;
        }
    }
    out.uniforms_used = u;
    return out;
}

}  // namespace apex
