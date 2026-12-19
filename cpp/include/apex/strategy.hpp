// Race strategy arithmetic. Mirrors apex/analysis/stint.py (race_time, enumerate_strategies,
// safety_car_value) operation for operation, so results agree with Python to the last bit.
#pragma once

#include <cstdint>
#include <utility>
#include <vector>

namespace apex {

constexpr double kScPitFactor = 0.5;  // a stop under a safety car costs about half

// Compounds are indices 0..k-1; the caller maps names.
struct TyreModel {
    double base;
    std::vector<double> offset, deg, cliff;
    double fuel = 0.0;
    double out_lap_penalty = 1.0;

    double lap_time(int c, double age, int lap) const {
        return base + offset[c] + deg[c] * age + cliff[c] * age * age + fuel * lap;
    }
};

using Stints = std::vector<std::pair<int, int>>;  // (compound, laps)

// slow[lap] is the safety-car lap time for that lap, or NaN for a green lap (index 0 unused).
double race_time(const TyreModel& m, const Stints& plan, double pit_loss, double start_age,
                 const std::vector<double>& slow);

struct Ranked {
    std::vector<Stints> plans;  // in Python's enumeration order
    std::vector<double> times;
};

// Every legal plan, in Python's enumeration order (apex.analysis.stint.enumerate_strategies).
std::vector<Stints> enumerate_plans(int n_laps, int n_compounds, int max_stops, int min_stint, int step,
                                    bool require_two_compounds);

// Race time of every plan under every model, row-major [model][plan]. Runs on all cores.
std::vector<double> race_times_matrix(const std::vector<TyreModel>& models, const std::vector<Stints>& plans,
                                      double pit_loss);

Ranked race_times_all(const TyreModel& m, int n_laps, int n_compounds, double pit_loss, int max_stops,
                      int min_stint, int step, bool require_two_compounds);

struct ScRuns {
    std::vector<double> fixed, flexible;
    int used = 0;
    std::size_t uniforms_used = 0;
};

// One-stop plan (c1 for n1 laps, then c2). `uniforms` must hold at least n_sims * n_laps
// draws; they are consumed in the same order as Python's rng.random() calls.
ScRuns safety_car_runs(const TyreModel& m, int c1, int n1, int c2, int n_laps, double pit_loss,
                       double hazard, int sc_length, double sc_lap_time_factor, int lo, int hi,
                       int n_sims, const std::vector<double>& uniforms);

}  // namespace apex
