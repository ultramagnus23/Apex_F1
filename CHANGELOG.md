# Changelog

## Unreleased (branch `phase-5/strategy-risk`)

### Added
- Strategy under uncertainty (`apex/analysis/strategy_risk.py`, `apex strategy --draws N --pit-loss-sd S`): every plan
  under bootstrap tyre models, chosen by expected loss with the chance of being best and the 90th-percentile loss;
  first-stop window as a distribution; `backtest_stops` against real stops and `scripts/strategy_backtest.py` for a
  season (in-sample, or `--fit-year` for out of sample). `bootstrap_tyre_models` returns the fit's bootstrap draws.
  C++ `enumerate_plans` and `race_times_matrix` (OpenMP) run it in seconds.

### Fixed
- Table headers ending in `[s]` printed without it (rich read `[s]` as markup); they now read `(s)`.

## Unreleased (branch `phase-5/cpp-core`, PR #8)

### Added
- C++17 simulation core with pybind11 bindings (`cpp/`, `apex/sim/native.py`, `docs/NATIVE_CORE.md`): lap simulator,
  race times, plan ranking and the safety-car Monte Carlo, identical to the Python reference on the same inputs.
  `backend="native"` on the simulator and strategy functions, `apex strategy --backend native`, `scripts/build_native.py`,
  `scripts/bench_native.py`, a `native` dependency group and a CI job that builds it and checks it against Python.

## Merged into `phase-4/drag-and-testing` (PR #6), not yet on master

### Added
- Coast-down drag fit (`fit_coast_drag`, shown by `apex car`): CdA from lift-off samples with a drag-only upper bound and a
  free-offset fit, bootstrap by lap, refuses below 40 samples from 5 laps. README rewritten around the commands with figures
  (`scripts/make_readme_figures.py`).
- Whole-season check of `apex car` (`scripts/season_car_study.py`, `docs/season_2026/car_model.csv`): 39 of 50 2026
  sessions; simulated laps a median 5% too fast, within 1 s at 5. The README car figure now shows the season.
- `scripts/grip_pooling_study.py`: pooling every lap for curvature does not change the grip fit; defaults unchanged.

### Fixed
- `apex car` warns when the grip fit implies more than 5.5 g. Melbourne's 3.7 to 5.1 s lap error traced to this;
  `scripts/grip_window_study.py` shows how sensitive every session is to the curvature pairing.
- `apex strategy` no longer plans on a compound whose fitted wear is negative (2026 Melbourne MEDIUM fitted -0.027 s/lap
  and produced a 53-lap stint plan). The compound is excluded with a warning.

### Added
- Race strategy model (`apex/analysis/stint.py`, new command `apex strategy`, `docs/RACE_STRATEGY.md`): tyre
  degradation per compound with stint-bootstrap intervals, one- and two-stop plan ranking, pit window, undercut
  test and safety-car Monte Carlo. `--demo` runs on a synthetic race with no network.

## Merged Dec 10 2026 (PR #4, branch `phase-3/uncertainty-claims`)

### Added
- Calibrated Brownian-bridge uncertainty model, 81-configuration sensitivity analysis and a four-tag claims engine
  (OBSERVED, HYPOTHESIS, INCONCLUSIVE, UNKNOWN).
- 2025 season stability study (23 of 24 qualifying sessions) and a Spa-Francorchamps follow-up.
- Race-pace inference (`apex pace`): per-driver pace posteriors, pairwise probabilities, held-out calibration checks;
  42 races across 2025 and 2026.
- Full-throttle deceleration detector (`apex ers`) and a 2025 versus 2026 qualifying study.
- Static dashboard (`docs/dashboard/index.html`, no external requests).
- Laps-only and car-only data loaders; `fetch_season.py --laps-only` and `--no-location`.
- Newcomer documentation: README, STATUS, ROADMAP, FAQ, glossary, getting started, methodology sections, CONTRIBUTING,
  issue and PR templates, MIT LICENSE file.
- CI guards: documentation links and anchors, and dashboard freshness.
- Second signal for the ERS hypothesis (`apex/analysis/ers_signal.py`, `scripts/ers_second_signal.py`): tests
  whether laps with more clipping carry lower trap and intermediate speeds within the same driver and session, with
  a within-group permutation test and a bootstrap interval. `apex ers` prints it per session.
- Reverse-engineered car model (`apex/analysis/car_model.py`): power, drag and grip per unit mass from public
  telemetry, with bootstrap intervals. Quasi-steady-state lap simulator (`apex/sim/lapsim.py`) and a lap-time
  trade-off table. New command `apex car`. New plan aimed at F1 engineering roles: `docs/ENGINEERING_TRACK.md`.
- Speed-dependent power curve (`fit_power_curve`, `apex car --power-model auto|constant|taper`), kept only when it
  predicts held-out laps better. At Austin 2026 it does not; that result is a regression test on the fixture.
- Every-car models and a conservative team ranking (`apex/analysis/field.py`, new command `apex field`).

### Changed
- Case study 01 corrected: the earlier C16 and C7 claims are withdrawn as INCONCLUSIVE.
- `flag_intervals` accepts `end_of_data`; `extract_lap` tolerates sessions without a position stream.

### Fixed
- Corner-zone export now writes fixed 4-decimal tuples; lint error in that change.
- Season study reads and writes UTF-8 explicitly.

### Known limits
- Race-pace forward prediction under-covers (it describes, not forecasts).
- ERS analysis covers qualifying only; attribution to ERS deployment is a hypothesis.
- Baku 2025 qualifying has no lap data in OpenF1.
