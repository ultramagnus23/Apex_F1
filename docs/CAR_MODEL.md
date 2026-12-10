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
