# Apex: reverse-engineering an F1 car from public telemetry

[![CI](https://github.com/ultramagnus23/Apex_F1/actions/workflows/ci.yml/badge.svg)](https://github.com/ultramagnus23/Apex_F1/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![License MIT](https://img.shields.io/badge/license-MIT-green)

Apex fits a physical car model (power, drag, grip, tyre wear) to public OpenF1 timing and telemetry, runs it in a lap
simulator and a race strategy model, and says plainly where it matches real lap times and where it does not.
Every number carries an interval, and every output is tagged OBSERVED, HYPOTHESIS, INCONCLUSIVE, UNKNOWN or
MODEL OUTPUT. Unofficial project, not associated with Formula 1 companies.

## What it does, in two minutes

| Command | Question it answers | Headline result (2026) |
|---|---|---|
| `apex car` | What power, drag and grip reproduce this car's telemetry? Does a simulated lap match the real one? | Across 39 sessions of the 2026 season the simulated lap is a median 5% too fast, within 1 s at only 5 (Austin, Monza, Zandvoort) |
| `apex field` | How do the teams compare on power and drag? | Intervals overlap for every team in all six sessions, so no team is ranked |
| `apex pace` | How fast was each driver in clean air, and how sure are we? | Held-out stint coverage 83% to 94% against a 90% target |
| `apex strategy` | Tyre wear, best one- and two-stop plans, pit window, safety-car value | Wear is resolved at Austin (0.05 to 0.08 s/lap), not at Monza; 22 s pit loss is assumed |
| `apex compare`, `apex ers` | Corner-level lap deltas with stability tags; full-throttle deceleration events | See [case study 01](docs/CASE_STUDY_01.md) and [ERS clipping](docs/ERS_CLIPPING.md) |

### `apex car`: how well does it predict a real lap?

![car](docs/figures/car.png)

Left: the fitted car driven round each 2026 circuit, against the fastest real lap
([data](docs/season_2026/car_model.csv), `uv run python scripts/season_car_study.py`). Right: drag area from
lift-and-coast samples in three races (800 kg assumed). Details in [docs/CAR_MODEL.md](docs/CAR_MODEL.md).

**How well it predicts.** Not well enough to forecast lap times. Over 39 sessions the simulator is too fast in 35:
median -3.8 s (-5.0%), worst Shanghai (-11.9 s) and Monte Carlo (-10.1 s), only Spa slower than real. It is within
1 s at Austin (both sessions), Monza (both) and Zandvoort race. The error tracks fitted power (correlation -0.65),
and fitted power swings from 287 to 685 W/kg between circuits, so power absorbs things the model leaves out. The
leading hypothesis, not yet tested, is energy-limited electric deployment: power fitted on hard accelerations is
then applied for the whole lap. Impossible corner loads (up to 6.9 g, which `apex car` now warns about) occur in 7
sessions but do not explain the pattern ([details](docs/CAR_MODEL.md#the-whole-2026-season-dec-13)).

The three races studied in depth:

| Session | Simulated minus real lap | Speed RMSE | Held-out accel. error | Power model chosen |
|---|---|---|---|---|
| Austin race | +0.74 s | 27 km/h | 2.37 m/s² | constant |
| Monza race | -0.27 s | 22 km/h | 1.78 m/s² | taper |
| Melbourne race | -5.06 s | 30 km/h | 2.03 m/s² | taper |
| Austin qualifying | -0.46 s | 28 km/h | 2.90 m/s² | constant |
| Monza qualifying | +0.69 s | 39 km/h | 1.65 m/s² | taper |
| Melbourne qualifying | -3.66 s | 30 km/h | 2.41 m/s² | constant |

**Drag test (coast-down, race laps).** Lift-off samples give deceleration that is drag plus engine braking and energy
harvest. Two fits bracket the answer:

| Race | Coast samples (laps) | CdA, drag only (upper bound) | CdA, with constant offset | Full-throttle fit |
|---|---|---|---|---|
| Melbourne | 459 (220) | 1.32 m² (1.23 to 1.41) | 0.56 m² (0.37 to 0.75) | 0.42 m² (0.36 to 0.48) |
| Austin | 127 (87) | 1.83 m² (1.57 to 2.19) | 0.21 m² (-0.21 to 0.54) | 0.57 m² (0.55 to 0.59) |
| Monza | 55 (32) | 1.18 m² (1.08 to 1.33) | 0.30 m² (0.13 to 0.49) | 0.37 m² (0.01 to 0.40) |

All values assume 800 kg and 1.2 kg/m³ air; CdA scales linearly with the mass assumption. Reading: with a constant
offset of 3 to 5 m/s² the coast fit lands on the same 0.2 to 0.6 m² as the full-throttle fit, so the two methods agree
once harvest is allowed. Drag-only numbers (1.2 to 1.8 m²) are an upper bound because they put all of that
deceleration into drag. Austin's offset fit has an interval that includes zero. Coasting alone cannot separate drag
from harvest. Qualifying has too few coast samples (1 to 3 laps), so the fit refuses.

### `apex field`: every car, ranked only where the data allows

![field](docs/figures/field.png)

Per-driver fits use a few laps, so power intervals are 60 to 220 W/kg wide and exceed the spread between teams. Equal
ranks mean "not separable".

### `apex pace`: clean-air race pace with intervals

![pace](docs/figures/pace.png)

Austin race: LEC 99.47 s, ANT 99.53, VER 99.54, HAM 99.58 on a fresh HARD tyre. The top four overlap. Holding out whole
stints, 90% intervals covered 90% of laps at Austin, 83% at Melbourne and 94% at Monza. Not a forecast.

### `apex strategy`: tyre model, plans, windows

![strategy](docs/figures/strategy.png)

Austin: best one-stop plans stop on laps 26 to 30, window laps 23 to 33. Real first stops had a median of lap 21.5 and
10 of 22 drivers made two stops, so the model's one-stop window sits later than what teams did. At Monza the median
first stop was lap 3 (probably an early safety car or incident, not investigated), far outside the model's window of laps 19 to 34. At Melbourne the MEDIUM compound fits
negative wear, which is physically impossible, so Apex now excludes it from plans and says so.

## Run it

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/ultramagnus23/Apex_F1.git && cd Apex_F1
uv sync --locked
uv run pytest -m "not network"                 # 121 tests, offline
uv run apex strategy --demo                    # synthetic race, no network

uv run apex car 2026 Austin R                  # downloads from OpenF1 on first use, then cached
uv run apex car 2026 Austin R --power-model constant   # or taper, to test the speed-dependent power model
uv run apex field 2026 Austin R
uv run apex pace 2026 Austin R
uv run apex strategy 2026 Austin R
uv run python scripts/make_readme_figures.py   # rebuild the figures above
```

No API key is needed for OpenF1. A full race with telemetry is about 100 to 150 MB and takes several minutes the
first time.

## How it works

1. Ingest OpenF1 laps, car data and position, cached byte for byte.
2. Validate laps against official times, align them by distance, anchor to official sector times.
3. Fit power, drag (full-throttle and coast-down) and grip with bootstrap intervals that resample whole laps.
4. Simulate a lap (corner limit, forward pass, braking pass) and compare it with the real lap.
5. Fit tyre wear by compound with a stint bootstrap, then rank pit plans and value a safety car.

Full detail: [Methodology](docs/METHODOLOGY.md), [Car model](docs/CAR_MODEL.md), [Race strategy](docs/RACE_STRATEGY.md),
[Validation](docs/VALIDATION.md).

## Limits

- Car parameters are per unit mass. Mass, air density and rolling resistance are assumptions.
- Public data has no tyre temperature, fuel load, ERS state or setup. Apex names these UNKNOWN.
- The lap simulator has no friction circle, slipstream, wind or gradient.
- Pit loss, out-lap penalty and safety-car chance in `apex strategy` are assumptions unless you measure them.
- Only 2025 and 2026 are covered.

## Repository map

| Path | What it holds |
|---|---|
| `apex/core/` | Data sources, sessions, lap validity, alignment, deltas, uncertainty, claims |
| `apex/analysis/` | Car model, field model, pace, strategy, ERS, comparison pipeline |
| `apex/sim/` | Car parameters and lap simulator |
| `scripts/` | Season fetch, studies, dashboard builder, README figures |
| `tests/` | Unit, property-based and golden regression tests |
| `docs/` | Methodology, validation, status, roadmap, decision records |

More: [Getting started](docs/GETTING_STARTED.md), [FAQ](docs/FAQ.md), [Status](docs/STATUS.md),
[Roadmap](docs/ROADMAP.md), [Changelog](CHANGELOG.md), [Dashboard](docs/dashboard/index.html),
[Engineering track](docs/ENGINEERING_TRACK.md), [Contributing](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
