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

## Decisions under uncertainty

One fitted tyre model gives one ranking, but the fit is uncertain, and so is the pit loss. `apex/analysis/strategy_risk.py`
treats the plan choice as a decision under uncertainty:

1. `bootstrap_tyre_models` refits the whole tyre model on resampled stints (the same draws that give the fit's intervals).
2. `race_time_matrix` computes every legal plan under every draw: about 23,000 plans for a 57-lap race, times 300 draws,
   in about 3 s with the C++ core ([NATIVE_CORE.md](NATIVE_CORE.md)). `add_pit_loss_noise` adds a pit-loss draw per stop.
3. `decide` scores each plan by its **loss** in each draw: how far behind that draw's best plan it finishes. It reports
   the probability the plan is the best one, the expected loss and the 90th percentile of loss (a bad day). The pick is
   the lowest expected loss, not the highest chance of winning: a plan that wins 60% of the time by 1 s but loses 20 s
   otherwise is worse than one that is never more than 1 s off, and a unit test holds the code to that.
4. `first_stop_window` gives the spread of the best first stop across draws, and the chance of one stop against two.
5. `backtest_stops` compares that window with the stops finishers really made: the share inside the window, the median
   offset in laps and the share that made the model's most likely number of stops.

With linear wear, running the same stints in the other order gives the same total, so such mirrored plans tie exactly.
They share a draw's win equally, and the first-stop window takes the earlier stop of a tie, so a tie does not stretch it.

```
apex strategy 2026 Austin R --draws 300 --pit-loss-sd 1.5 --backend auto
uv run python scripts/strategy_backtest.py --year 2026                 # every 2026 race, in-sample
uv run python scripts/strategy_backtest.py --year 2026 --fit-year 2025 # fitted a year earlier: out of sample
```

The season backtest needs OpenF1, which the cloud build machine cannot reach, so it has not been run yet. The in-sample
run checks the decision layer, not forecasting; the `--fit-year` run is the honest forecast test.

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
- The pit loss differs by circuit; the default 22 s is a placeholder, and the backtest uses it everywhere.
- The bootstrap covers tyre-model uncertainty only. Safety cars, traffic and rivals' choices are not in the decision yet.
- Drag from lift-and-coast samples could not be pinned on qualifying data: the Austin 2026 qualifying fixture has
  only 7 coasting samples above 100 km/h. Race sessions coast far more, so that step waits for race telemetry
  fetched on a laptop.
