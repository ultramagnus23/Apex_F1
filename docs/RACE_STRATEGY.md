# Race strategy

`apex/analysis/stint.py` answers the strategy engineer's questions from a fitted lap-time model. Every number it
prints is MODEL OUTPUT. Pit loss, out-lap penalty and safety-car hazard are inputs and are labelled ASSUMED unless
you supply measured values.

## Tyre model

Clean dry race laps from `race_lap_table` are fitted by least squares:

```
lap_time = driver + offset[compound] + deg[compound] * tyre_age + fuel * lap_number
```

- `driver` absorbs car and driver pace; the reported `base` is the median driver.
- `fuel` absorbs fuel burn and track evolution together, because lap times alone cannot separate them.
- `fit_tyre_model(..., quadratic=True)` adds a per-compound `cliff * age^2` term.
- Intervals come from a bootstrap that resamples whole stints, because laps in one stint share conditions.
- A compound needs 20 clean laps to enter the model; fewer and it is left out rather than guessed.

On a synthetic race with known degradation (SOFT 0.12, MEDIUM 0.06, HARD 0.03 s per lap), the fit recovers each
value within 0.015 s per lap and every 95% interval contains the true value. That is a unit test.

## Strategy questions

| Function | Question | Notes |
|---|---|---|
| `rank_strategies` | Which one- or two-stop plan is fastest? | Every plan uses at least two dry compounds; minimum stint 5 laps |
| `pit_window` | On which laps can the first stop fall and stay within 1 s of the best plan? | Window widens as tolerance grows (tested) |
| `undercut` | Does stopping first gain more than the gap to the car ahead? | Pit loss cancels; out-lap penalty and the rival's tyre age decide it |
| `safety_car_value` | What is it worth to stop under a safety car? | Monte Carlo with a per-lap hazard; a stop under the safety car costs half the pit loss |

## Command

```
apex strategy 2026 Monza R --pit-loss 21.5      # needs OpenF1 (run on your laptop)
apex strategy --demo                             # synthetic race, no network
```

It prints the tyre model with intervals, the best eight plans, the one-stop window and the safety-car value, and
writes `out/<race>_strategy.json` with the ASSUMED inputs recorded next to the results.

## Limits

- Lap-time degradation includes fuel-corrected track evolution only on average; a race with a sharp track change
  will bias `deg` for whichever compound ran in it.
- Traffic, blue flags and dirty air are not modelled, so the undercut gain is an upper bound.
- The pit loss differs by circuit; the default 22 s is a placeholder.
- Drag from lift-and-coast samples could not be pinned on qualifying data: the Austin 2026 qualifying fixture has
  only 7 coasting samples above 100 km/h. Race sessions coast far more, so that step waits for race telemetry
  fetched on a laptop.
