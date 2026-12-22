# Engineering track: what Apex has to show, and when

Apex is being reshaped from an analysis toolkit into a portfolio that shows the work F1 engineering roles do, built on
a car reverse-engineered from public data. This page maps each role to the skills it asks for, to what Apex already
shows, and to what is still to build. Last updated 2026-12-09.

The target is a **performance engineer** role first. Strategy and vehicle-dynamics roles sit close to it and share most
of the tooling.

## Roles and evidence

| Role | Core skills the job asks for | What Apex already shows | Still to build |
|---|---|---|---|
| Performance engineer | Telemetry analysis, lap simulation, setup and upgrade trade-offs, correlation between simulation and track | Distance-aligned lap comparison, corner metrics, uncertainty on every delta; [car model and lap simulator](CAR_MODEL.md) with a lap-time trade-off table | Speed-dependent power curve; per-team car models for a whole season; simulator-to-track correlation report |
| Race strategy engineer | Tyre degradation, pit-stop windows, race simulation, decisions under uncertainty | [Race pace](RACE_PACE.md) posteriors with calibrated intervals, pairwise win probabilities | Monte Carlo race simulator with pit windows, undercut and overcut, safety-car probability |
| Vehicle dynamics engineer | Tyre and grip models, quasi-steady and transient simulation | Grip model (mechanical plus aero), quasi-steady lap simulator | Friction circle (combined braking and cornering); transient corner-entry model |
| Power unit and energy management | Deployment and harvest strategy, energy limits | [ERS clipping](ERS_CLIPPING.md) detection with a second signal | Energy-budget model per lap from the power curve |
| Data and tools engineer | Data pipelines, data quality, reproducible tooling, CI | Immutable cache, data contract, 98 offline tests, strict typing, CI reproducibility checks | Season-scale batch runner and a public results page |

## Timeline

| When | Build | Shows |
|---|---|---|
| Done, Dec 2026 | Reverse-engineered car (power, drag, grip) and lap simulator, `apex car` | Performance engineering basics |
| Done, Dec 10 2026 | Speed-dependent power curve with a held-out test (`apex car --power-model`): at Austin the taper does not beat flat power, because power, drag and taper cannot be told apart from a speed trace alone | Model selection, simulator-to-track correlation |
| Done, Dec 10 2026 | Every car in a session, ranked only where intervals separate (`apex field`): one session cannot separate the teams | Field analysis with honest intervals |
| Done, Dec 11 2026 | Race strategy model (`apex strategy`, [RACE_STRATEGY.md](RACE_STRATEGY.md)): tyre degradation with stint-bootstrap intervals, best one- and two-stop plans, pit window, undercut test, safety-car Monte Carlo | Strategy engineering |
| Done, Dec 19 2026 | C++ core with Python bindings ([NATIVE_CORE.md](NATIVE_CORE.md)): lap simulator and strategy engine in C++17, identical to the Python reference to the last bit, 44 to 78 times faster on the lap and the safety-car Monte Carlo; built and tested in CI | C++ and simulation tooling |
| Done, Dec 19 2026 | Strategy under uncertainty ([RACE_STRATEGY.md](RACE_STRATEGY.md#decisions-under-uncertainty)): every plan under 300 bootstrap tyre models and a pit-loss spread, picked by expected loss with the chance of being best and a bad-day loss; first-stop window as a distribution; a season backtest against real stops (`scripts/strategy_backtest.py`, run on a laptop) | Decisions under uncertainty |
| Jan 2027, weeks 1-2 | Pin drag on its own from lift-off and coast samples in race sessions (qualifying has too few: 7 at Austin), then refit power and the taper with drag fixed; compare with the ERS events | Simulator-to-track correlation |
| Jan 2027, weeks 3-4 | Pool every qualifying session of the 2025 and 2026 seasons per team (needs the season data, fetched on your laptop); ranking of power, drag and grip with intervals | Season-scale analysis |
| Jan 2027 | Run `scripts/strategy_backtest.py` on 2026 (in-sample) and with `--fit-year 2025` (out of sample) on a laptop, commit the tables, and fix what they show | Strategy validation |
| Mar 2027 | Setup trade-off tool: lap time for downforce against drag at each circuit, from the simulator | Setup and upgrade decisions |
| Apr 2027 | Friction circle and a transient corner-entry check | Vehicle dynamics depth |
| May 2027 | Portfolio write-ups: one short technical report per role, dashboard pages, release v1.0 | A link to send with applications |

## What helps with getting into F1 engineering

- **A correlation story.** Teams care about whether a model matches the track. The simulator check and its residuals
  are the strongest single exhibit, so they lead the portfolio.
- **Formula Student.** Most team placement and graduate schemes ask for it or something like it. If your university
  has no team, Apex's simulator and car model cover similar ground, so say so in the application.
- **Placement and graduate schemes.** Teams open student placements once a year, often in the autumn for the next
  year. Check each team's careers page for the current dates before planning around them.
- **Show the uncertainty.** Every Apex number carries an interval or a tag. That habit is rarer than the modelling and
  is worth pointing out.
