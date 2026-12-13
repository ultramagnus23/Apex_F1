# Reverse-engineered car model and lap simulator

Teams know their own car's power, drag and grip. For rivals they mostly see what the public feed shows. Apex now
recovers the part of a car's performance envelope that public telemetry can identify, and feeds it into a lap
simulator, which is the same first-pass toolchain a performance engineer uses for setup and upgrade trade-offs.

Code: [`apex/analysis/car_model.py`](../apex/analysis/car_model.py), [`apex/sim/lapsim.py`](../apex/sim/lapsim.py),
[`apex/sim/params.py`](../apex/sim/params.py). Command: `apex car 2026 Austin Q [--driver VER] [--mass 800]`.

## What is recovered

All values are per unit mass, because public data has no car mass. A mass only enters when you pass `--mass` to print
kilowatts and drag area, and it stays an assumption.

| Quantity | From | Model |
|---|---|---|
| Effective power / mass `p_eff` (W/kg) | Full-throttle, brake-off samples above 120 km/h with no gear change | `dv/dt = p_eff/v - k_drag v² - c_roll` |
| Drag / mass `k_drag` (1/m) | Same samples | same |
| Mechanical grip `mu_g` (m/s²) | Apex speed and curvature at braking corners | `v²·abs(kappa) = mu_g + mu_k v²` |
| Aero grip growth `mu_k` (1/m) | Same corners | same |

Intervals are 95% bootstrap intervals. The power and drag bootstrap resamples whole laps, because samples within one
lap are correlated. `c_roll` is fixed at 0.15 m/s²: with it free, the three terms are nearly collinear over the
speeds a straight covers and the fit returns negative drag.

## Lap simulator

Quasi-steady-state, on the same 1 m distance grid and curvature that Apex uses for lap comparison:

1. corner limit from grip and curvature;
2. forward pass, limited by power or by traction;
3. backward pass, braking on grip plus drag.

Every simulator output is MODEL OUTPUT. Its use is in differences: what +1% power, drag or grip is worth in lap time
at a given circuit.

## First result: 2026 US GP qualifying (field model)

| Quantity | Value | 95% interval |
|---|---|---|
| Effective power / mass | 444 W/kg | 423 to 464 |
| Effective power at an assumed 800 kg | 355 kW | |
| Drag area at an assumed 800 kg | 0.82 m² | 0.76 to 0.87 |
| Mechanical grip | 1.55 g | 1.41 to 1.78 |
| Top speed implied by power and drag | 320 km/h | |

Fit on 5,647 samples from 85 flying laps and 8 braking corners.

**Simulator check.** The simulated lap is 93.58 s against Antonelli's 94.04 s pole-run lap (−0.46 s). The speed trace
is further off than the lap time suggests: RMSE 28 km/h, mean −8.5 km/h. The model is too slow out of slow corners and
too fast at the end of long straights, and the two errors partly cancel over a lap.

**Trade-off table (lap time for +1% in each parameter, Austin):** power −0.20 s, drag +0.06 s, mechanical grip
−0.16 s, aero grip −0.14 s.

## What the residuals show (OBSERVED)

Mean acceleration residual of the constant-power model by speed band, in m/s²:

| 160-200 | 200-240 | 240-280 | 280-320 | 320-360 |
|---|---|---|---|---|
| +1.03 | +1.30 | −0.79 | +0.14 | +0.74 |

A constant power cannot fit a 2026 car: the car pulls harder than the model in the 160 to 240 km/h band and less in
the 240 to 280 band. This is the same deployment-tapering shape the [ERS study](ERS_CLIPPING.md) looks for, seen from
the power side. It is OBSERVED as a misfit; reading it as electrical deployment is a HYPOTHESIS with the same
confounders as the ERS claim.

## Speed-dependent power: tested, not supported at Austin (Dec 10)

`fit_power_curve` in [`car_model.py`](../apex/analysis/car_model.py) lets power stay flat up to a fitted speed and
fall linearly above it, with physical limits (positive power and drag, power not rising with speed). It keeps the
taper only if it predicts **held-out laps** better than flat power does (leave-one-lap-out, at least 5 laps, at least
0.01 m/s² better), so the two extra parameters have to earn their place. `apex car --power-model auto` (the default)
applies that rule; `constant` and `taper` force one or the other.

On synthetic laps with a known taper (flat to 288 km/h, then falling) the fit recovers power, drag, taper speed and
slope, and beats flat power on held-out laps. On synthetic laps with no taper it keeps flat power. Both are unit tests.

Result on the 2026 US GP qualifying field (85 laps), MODEL OUTPUT:

| Model | Held-out error (m/s²) | What the fit does |
|---|---|---|
| Flat power | 2.901 | 444 W/kg, drag area 0.82 m² at 800 kg |
| Flat, then falling above 230 km/h | 2.895 | Drag falls to about an eighth of the flat fit |

The taper improves held-out error by 0.006 m/s², below the 0.01 bar, and it only gets there by pushing drag to a
value no F1 car has. So `auto` keeps flat power, and this is now a regression test on the committed fixture.

What this says (HYPOTHESIS): on a straight, power, drag and a power taper are three explanations of one speed trace,
and the trace cannot tell them apart. The residual shape (car slower than the model at 240 to 280 km/h, faster above
320) fits drag that drops on the straight, as with the 2026 straight-line aero mode or a tow, at least as well as it
fits a power taper. Separating them needs a second kind of evidence, which is the next build:

1. **Lift-off and coast samples**, where power is near zero and deceleration is drag plus harvest, to pin drag on its
   own.
2. **Several sessions of the same car**, where power stays the same and the drag level changes with the circuit's
   wing level.

## Every car in a session (Dec 10)

`apex field 2026 Austin Q` fits one model per driver, then a team row (mean of both cars, interval spanning both
drivers' intervals), and ranks teams on power and drag. A rank is only claimed where intervals separate; equal ranks
mean the data does not order those teams. Code: [`apex/analysis/field.py`](../apex/analysis/field.py). Drivers whose fit
fails are listed with the reason.

At Austin every team shares rank 1 on both power and drag. Each driver has two to six flying laps, so per-car power
intervals are 60 to 220 W/kg wide, wider than the spread between teams. This is the honest answer for one session,
and it is why the timeline's next step pools every qualifying session of a season per team.

## Assumptions and limits

- Power is constant with speed unless the taper earns its place (see above). At Austin it does not.
- No friction circle: braking and cornering grip are treated separately.
- Apex speed at a braking corner is assumed to be at the grip limit.
- Curvature comes from a smoothed reference line, so tight corners read slightly too open.
- Slipstream, wind, gradient and DRS or active-aero state are not modelled; each one biases power or drag on some
  straights.
- Per-driver fits use only that driver's flying laps (often two to five), so their intervals are wide. Read the field
  model first.

## Three 2026 races and qualifying sessions (Dec 12)

`apex car` on the Melbourne, Austin and Monza races and qualifying sessions, field model, power model `auto`.
Reproduce with `uv run apex car 2026 <event> R|Q`.

| Session | Simulated minus real lap | Speed RMSE | Speed bias |
|---|---|---|---|
| Melbourne R | -5.06 s | 30 km/h | +11.0 km/h |
| Austin R | +0.74 s | 27 km/h | -8.8 km/h |
| Monza R | -0.27 s | 22 km/h | -3.1 km/h |
| Melbourne Q | -3.66 s | 30 km/h | +7.5 km/h |
| Austin Q | -0.46 s | 28 km/h | -8.5 km/h |
| Monza Q | +0.69 s | 39 km/h | -10.3 km/h |

The lap time matches to under a second at four of six sessions, but speed RMSE is 22 to 39 km/h everywhere, so a
matching lap time is partly cancelling errors. Fitted power per unit mass ranges from 287 to 506 W/kg across circuits,
so it is absorbing circuit effects. The speed-dependent power model was chosen by the held-out rule at Melbourne R,
Monza R and Monza Q, always by under 0.03 m/s², and forcing `taper` at Austin and Melbourne qualifying drove the
full-throttle drag area down to 0.10 and 0.34 m².

### Coast-down drag on race laps

`fit_coast_drag` uses samples with throttle at most 2%, brake off, no gear change, above 140 km/h. Deceleration while
coasting is drag plus engine braking plus harvest, which public data cannot separate. Two fits are reported:

- **Drag only** (`a = -k v² - c_roll`): an upper bound.
- **Free constant offset** (`a = -(k v² + d)`): `d` came out at 3.1 to 4.9 m/s².

| Race | Samples (laps) | CdA drag only | CdA free offset | Offset d |
|---|---|---|---|---|
| Melbourne | 459 (220) | 1.32 m² (1.23 to 1.41) | 0.56 m² (0.37 to 0.75) | 3.1 m/s² |
| Austin | 127 (87) | 1.83 m² (1.57 to 2.19) | 0.21 m² (-0.21 to 0.54) | 4.9 m/s² |
| Monza | 55 (32) | 1.18 m² (1.08 to 1.33) | 0.30 m² (0.13 to 0.49) | 4.1 m/s² |

800 kg and 1.2 kg/m³ assumed. The free-offset values agree with the full-throttle fit (0.42, 0.57, 0.37 m²) within
their intervals at Melbourne and Monza; at Austin the free-offset interval is wide and its upper end (0.54) sits just
below the full-throttle lower end (0.55). The drag-only bound is 2 to 8 times larger. The honest statement is
HYPOTHESIS: CdA is between about 0.2 and 0.6 m² at 800 kg if the offset is harvest and engine braking, and coasting
cannot confirm that. Qualifying has 1 to 3 laps with coast samples, so the fit refuses there.

## Why Melbourne misses by 3.7 to 5.1 s (Dec 13)

**OBSERVED.** The simulator gains most of its time in the slow sections and in the fast section around 3,000 to 3,500 m,
where it runs 290 to 310 km/h against a real 230 to 290. The grip fit there is fed impossible values: 6.9 g at one
qualifying corner and 6.1 g at one race corner. The fit pairs each corner segment's minimum speed with the largest
curvature anywhere in the segment, and in these sessions the two points are usually 12 to 48 m apart (107 m in one
case). The inflated points push the aero term `mu_k` up, which lets the simulated car brake at about 9 g from
300 km/h.

**OBSERVED.** Restricting the curvature search to a window around the speed minimum changes the answer by seconds.
Simulated minus real lap (`uv run python scripts/grip_window_study.py`):

| Session | Whole segment (default) | 50 m | 30 m | 15 m |
|---|---|---|---|---|
| Melbourne R | -5.06 | -0.42 | +1.57 | +5.40 |
| Austin R | +0.74 | +0.74 | +0.79 | +2.52 |
| Monza R | -0.27 | -0.27 | -0.27 | +1.27 |
| Melbourne Q | -3.66 | -3.66 | -1.61 | +1.57 |
| Austin Q | -0.46 | -0.46 | -0.29 | +1.14 |
| Monza Q | +0.69 | +0.69 | +1.25 | +5.06 |

**UNKNOWN.** Which pairing is right. No window improves every session, and choosing one by lap-time error would be
tuning the model to its own check, so the default is unchanged. The good lap times elsewhere are therefore weak
evidence that the grip terms are right. `apex car` now warns when a corner implies more than 5.5 g (an assumed
ceiling).

**HYPOTHESIS for a real fix.** Curvature from a smoothed position trace at about 4 Hz is too coarse, or offset in
distance from the car data, for corner-by-corner grip. Candidates: curvature from several pooled laps, or fitting
grip to the whole speed trace with a friction circle. Neither is built.

Also seen: the Monza qualifying pole lap's aligned speed trace integrates to 80.11 s against an official 81.79 s, so
its speed RMSE and bias should not be trusted.

### Pooled-lap curvature: tried, dropped (Dec 13)

**OBSERVED.** Building the reference line from every valid lap instead of 10 does not change the grip fit. With the
60 m curvature window, lap error moves by at most 0.11 s and the largest corner load by at most 0.1 g in all six
sessions (Melbourne R: 10 laps -5.06 s and 6.1 g, all 762 laps -5.00 s and 6.0 g). The track shape is already
settled by 10 laps.

**OBSERVED.** The curvature smoothing window trades one error for another. With all laps pooled:

| Session | 30 m: error, max g | 60 m (default) | 90 m |
|---|---|---|---|
| Melbourne R | -5.31 s, 6.4 g | -5.00 s, 6.0 g | -4.80 s, 5.5 g |
| Austin R | -0.17 s, 4.2 g | +0.84 s, 3.8 g | +0.85 s, 3.4 g |
| Monza R | -0.65 s, 4.5 g | -0.24 s, 4.0 g | +0.07 s, 3.7 g |
| Melbourne Q | -4.03 s, 7.5 g | -3.69 s, 6.9 g | -3.05 s, 6.3 g |
| Austin Q | -1.21 s, 4.7 g | -0.39 s, 4.2 g | -0.41 s, 3.8 g |
| Monza Q | +0.36 s, 4.7 g | +0.80 s, 4.4 g | +1.03 s, 4.3 g |

A wider window lowers corner loads everywhere but leaves Melbourne qualifying above 6 g and its lap 3 s fast, and at
Monza it drops fitted mechanical grip to about 0.6 g, which is not believable either.

**OBSERVED.** The speed minimum sits 13 to 24 m before the curvature peak (median per session) under every setting.
Pooling cannot remove that offset, so it is not the fix. Defaults are unchanged. Script:
`scripts/grip_pooling_study.py`.

## The whole 2026 season (Dec 13)

`uv run python scripts/season_car_study.py` runs the `apex car` field model on every finished 2026 qualifying and
race on OpenF1 and writes [season_2026/car_model.csv](season_2026/car_model.csv). 39 of 50 sessions ran. OpenF1 has
no laps for Sakhir, Jeddah, Las Vegas, Lusail and Yas Marina (10 sessions), and the Budapest race failed to build a
reference line ("no position samples near s=25 m").

**OBSERVED.** The simulator is too fast almost everywhere. Simulated minus real lap: median -3.8 s (-5.0%), quartiles
-7.8% and -1.5%, range -13.1% to +3.8%. 35 of 39 sessions are too fast. Only 5 are within 1 s: Austin R and Q,
Monza R and Q, Zandvoort R. The three circuits checked first (Melbourne, Austin, Monza) included the two best.

| Worst | Error | Best | Error |
|---|---|---|---|
| Shanghai R | -11.93 s | Monza R | -0.27 s |
| Shanghai Q | -10.29 s | Austin Q | -0.46 s |
| Monte Carlo R | -10.06 s | Zandvoort R | -0.56 s |
| São Paulo Q | -9.84 s | Monza Q | +0.69 s |
| Monte Carlo Q | -8.83 s | Austin R | +0.74 s |

Spa is the only circuit where the simulator is slow (+4.0 s Q, +1.2 s R).

**OBSERVED.** Impossible corner loads are not the main cause. 7 sessions have a corner above 5.5 g, and their median
absolute error (4.0 s) is about the same as the other 32 (3.8 s). The correlation between peak corner load and lap
error is 0.13. Melbourne's grip problem is real but it is one of two problems.

**OBSERVED.** Lap error tracks the fitted power: correlation -0.65 between percent lap error and fitted W/kg, and
-0.90 with mean speed bias. Fitted power ranges 287 to 685 W/kg and full-throttle CdA 0.05 to 1.12 m² across the
season, which is far wider than any real change in the car.

**HYPOTHESIS.** Power is fitted to full-throttle acceleration, where 2026 cars deploy their large electric share. Over
a whole lap that deployment is energy limited and clipped, so a constant (or speed-tapered) power applied everywhere
gives the simulated car energy the real car does not have. This predicts the biggest errors at circuits with many
short, hard accelerations (Monte Carlo, Shanghai, Marina Bay, Mexico City) and the smallest where long straights are
already energy limited in the fit (Monza, Spa). It is not tested. A test: cap simulated electric energy per lap and
see whether the season median error moves toward zero without refitting grip.

**What this means.** The lap simulator is a check, not a predictor: within 1 s at 5 of 39 sessions. The fitted
numbers are useful relative to each other within a session, not as absolute car properties across circuits.
