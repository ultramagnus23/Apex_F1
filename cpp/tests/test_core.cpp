// Plain C++ unit tests for the core (no framework, so the build needs nothing but a compiler).
#include <cmath>
#include <cstdio>
#include <limits>
#include <vector>

#include "apex/car.hpp"
#include "apex/lapsim.hpp"
#include "apex/strategy.hpp"

namespace {
int failures = 0;
void check(bool ok, const char* what) {
    if (!ok) {
        std::printf("FAIL: %s\n", what);
        ++failures;
    }
}
bool near(double a, double b, double tol) { return std::fabs(a - b) <= tol; }

apex::CarParams car() { return {450.0, 6.0e-4, 0.15, 14.0, 4.5e-3}; }

void test_top_speed_balances_power_and_drag() {
    const auto p = car();
    const double v = p.v_max();
    check(near(p.accel(v), 0.0, 1e-6), "accel is zero at v_max");
    check(v > 80 && v < 110, "v_max in a plausible F1 range");
}

void test_taper_lowers_top_speed() {
    auto p = car();
    auto q = p;
    q.v_taper = 70.0;
    q.taper_slope = 5.0;
    check(q.v_max() < p.v_max(), "a taper lowers top speed");
    check(q.power(60.0) == p.power(60.0), "no change below the taper speed");
    check(q.power(1e4) == 0.0, "power never negative");
}

void test_straight_reaches_top_speed() {
    const int n = 4000;
    std::vector<double> s(n), k(n, 0.0);
    for (int i = 0; i < n; ++i) s[i] = 2.0 * i;
    const auto r = apex::simulate(car(), s, k);
    const double vmax = car().v_max();
    for (double v : r.v) check(near(v, vmax, 1e-9), "constant top speed on an endless straight");
    check(near(r.lap_time, n * 2.0 / vmax, 1e-6), "lap time is distance over speed");
}

void test_corner_is_braked_into() {
    const int n = 3000;
    std::vector<double> s(n), k(n, 0.0);
    for (int i = 0; i < n; ++i) s[i] = 2.0 * i;
    for (int i = 1400; i < 1500; ++i) k[i] = 1.0 / 60.0;  // 60 m radius hairpin-ish
    const auto r = apex::simulate(car(), s, k);
    check(r.v[1450] <= r.v_corner[1450] + 1e-12, "speed never exceeds the corner limit");
    check(r.limited_by[1390] == static_cast<std::int8_t>(apex::Limit::Brake), "braking before the corner");
    check(r.v[1300] > r.v[1450], "faster on the approach than in the corner");
}

void test_median_step_matches_numpy() {
    check(apex::median_step({0, 1, 3, 6}) == 2.0, "odd count of steps");
    check(apex::median_step({0, 1, 3, 6, 10}) == 2.5, "even count of steps averages the middle two");
}

apex::TyreModel tyres() {
    return {95.0, {0.0, 0.5, 1.0}, {0.12, 0.06, 0.03}, {0.0, 0.0, 0.0}, -0.05, 1.5};
}

void test_race_time_counts_pit_and_out_lap() {
    apex::TyreModel flat{90.0, {0.0, 0.0}, {0.0, 0.0}, {0.0, 0.0}, 0.0, 2.0};
    const apex::Stints plan{{0, 10}, {1, 10}};
    check(near(apex::race_time(flat, plan, 20.0, 0.0, {}), 20 * 90 + 20 + 2, 1e-9), "green race");
    std::vector<double> slow(21, std::numeric_limits<double>::quiet_NaN());
    slow[10] = 120.0;
    check(near(apex::race_time(flat, plan, 20.0, 0.0, slow), 19 * 90 + 120 + 10 + 2, 1e-9),
          "pit under the safety car costs half");
}

void test_enumeration_covers_legal_plans() {
    const auto r = apex::race_times_all(tyres(), 20, 2, 22.0, 1, 5, 1, true);
    // one stop on laps 5..15, two compound orders
    check(r.plans.size() == 22, "11 stop laps x 2 compound orders");
    for (const auto& p : r.plans) check(p[0].first != p[1].first, "two different compounds");
}

void test_matrix_matches_single_runs() {
    auto a = tyres();
    auto b = tyres();
    b.deg = {0.2, 0.1, 0.05};
    const auto plans = apex::enumerate_plans(30, 3, 2, 5, 1, true);
    const auto mat = apex::race_times_matrix({a, b}, plans, 21.0);
    check(mat.size() == 2 * plans.size(), "one row per model");
    for (std::size_t j = 0; j < plans.size(); ++j) {
        check(mat[j] == apex::race_time(a, plans[j], 21.0, 0.0, {}), "row 0 equals single runs");
        check(mat[plans.size() + j] == apex::race_time(b, plans[j], 21.0, 0.0, {}), "row 1 equals single runs");
    }
}

void test_safety_car_never_hurts_the_flexible_plan() {
    const int n = 50, sims = 300;
    std::vector<double> u(static_cast<std::size_t>(n) * sims);
    unsigned long x = 12345;
    for (auto& v : u) {
        x = x * 6364136223846793005UL + 1442695040888963407UL;
        v = static_cast<double>(x >> 11) / 9007199254740992.0;
    }
    const auto r = apex::safety_car_runs(tyres(), 1, 25, 2, n, 22.0, 0.03, 4, 1.35, 17, 33, sims, u);
    for (int i = 0; i < sims; ++i) check(r.flexible[i] <= r.fixed[i], "reacting never loses time");
    check(r.used > 0 && r.used < sims, "the window is used in some races");
    const auto none = apex::safety_car_runs(tyres(), 1, 25, 2, n, 22.0, 0.0, 4, 1.35, 17, 33, 10, u);
    check(none.used == 0, "no safety car, nothing to react to");
}
}  // namespace

int main() {
    test_top_speed_balances_power_and_drag();
    test_taper_lowers_top_speed();
    test_straight_reaches_top_speed();
    test_corner_is_braked_into();
    test_median_step_matches_numpy();
    test_race_time_counts_pit_and_out_lap();
    test_enumeration_covers_legal_plans();
    test_matrix_matches_single_runs();
    test_safety_car_never_hurts_the_flexible_plan();
    if (failures) {
        std::printf("%d check(s) failed\n", failures);
        return 1;
    }
    std::printf("all C++ core checks passed\n");
    return 0;
}
