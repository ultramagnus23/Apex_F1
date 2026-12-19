# C++ simulation core

`cpp/` holds a C++17 port of the lap simulator and the race-strategy engine, with Python bindings
(pybind11). It is the first part of Apex_F1 v2: the job ads for F1 simulation and tools roles name
C++, and the strategy work needs thousands of simulated races per decision.

## What it covers

| C++ | Python reference | What it does |
|---|---|---|
| `apex::CarParams` (`car.hpp`) | `apex.sim.params.CarParams` | Power with the speed taper, acceleration, grip, top speed |
| `apex::simulate` (`lapsim.cpp`) | `apex.sim.lapsim.simulate` | Quasi-steady-state lap: corner limit, forward and backward passes |
| `apex::race_time`, `race_times_all` (`strategy.cpp`) | `apex.analysis.stint.race_time`, `rank_strategies` | Race time for a plan; every legal one- and two-stop plan |
| `apex::enumerate_plans`, `race_times_matrix` (`strategy.cpp`) | `apex.analysis.strategy_risk.race_time_matrix` | Every plan under every tyre-model draw, in parallel (OpenMP) |
| `apex::safety_car_runs` (`strategy.cpp`) | `apex.analysis.stint.safety_car_value` | Monte Carlo races with random safety cars |

The Python code stays the reference and the default. The C++ code follows it operation for operation
and is compiled without fused multiply-add, so on the same inputs it gives the same numbers to the last
bit (only the order of the final lap-time sum differs, by under 1e-13 relative). The safety-car Monte
Carlo takes its random numbers from the same NumPy generator in the same order, so a seed gives the same
races in both. `tests/unit/test_native.py` checks all of this, including on the Austin 2026 track.

## Build and use

```bash
uv sync --group native                          # pybind11 and CMake
uv run python scripts/build_native.py --test    # builds apex/sim/_apex_native, runs the C++ tests
uv run apex strategy --demo --backend native
uv run python scripts/bench_native.py           # Python against C++ on this machine
```

In code, pass `backend="native"` (fails if not built) or `backend="auto"` (uses C++ when built) to
`simulate`, `sensitivities`, `rank_strategies`, `pit_window` and `safety_car_value`.

## Speed

`scripts/bench_native.py` on the cloud build machine (x86_64, Python 3.12), 19 Dec 2026:

| Job | Python | C++ | Speed-up |
|---|---|---|---|
| One lap, Austin (5,419 points) | 27.3 ms | 0.35 ms | 78x |
| Trade-off table (5 laps) | 135.5 ms | 1.76 ms | 77x |
| All 1- and 2-stop plans, 57 laps | 589.3 ms | 207.96 ms | 3x |
| Every plan under 10 tyre-model draws, 57 laps | 2,803.7 ms | 102.24 ms | 27x |
| Safety-car Monte Carlo, 5,000 races | 138.6 ms | 3.14 ms | 44x |

Plan ranking gains least because most of its time is spent building the Python table of plans, not
summing race times; moving that table into C++ is the next step if strategy runs over bootstrapped tyre
models get slow.

## Next

- Done Dec 19: the strategy engine runs over the bootstrap draws of the tyre model ([RACE_STRATEGY.md](RACE_STRATEGY.md#decisions-under-uncertainty)).
- Move the car-model fits (`apex/analysis/car_model.py`) only if profiling shows they matter; they run
  once per session.
