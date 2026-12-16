# Changelog

## Unreleased (branch `phase-4/drag-and-testing`)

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
