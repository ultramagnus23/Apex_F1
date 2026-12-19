"""Backtest the strategy decision on every finished race of a season, from OpenF1.

For each race: fit the tyre model on that race's clean laps, draw 300 bootstrap models,
choose the plan with the lowest expected loss, and compare the model's first-stop window with
the stops the finishers really made. Writes one row per race to
docs/season_<year>/strategy_backtest.csv. Races without two usable dry compounds are kept as
failed rows.

The default is IN-SAMPLE (fitted on the race it judges), so it tests whether the decision
layer turns a fitted model into windows that match real behaviour, not whether it forecasts.
``--fit-year 2025`` fits on the same circuit's race a year earlier instead, which is a real
out-of-sample test (tyre allocations and rules change between seasons, so expect it to be worse).

    uv run python scripts/build_native.py           # strongly recommended (C++ core)
    uv run python scripts/strategy_backtest.py --year 2026
    uv run python scripts/strategy_backtest.py --year 2026 --fit-year 2025
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import pandas as pd

from apex.analysis import strategy_risk as sr
from apex.analysis.pace import race_lap_table
from apex.analysis.stint import bootstrap_tyre_models, drop_unphysical, fit_tyre_model
from apex.core.session import load_openf1_laps_only
from apex.core.sources.openf1 import OpenF1Client

CACHE = Path("cache/openf1")
PIT_LOSS_S = 22.0  # ASSUMED, same for every circuit; a per-circuit table is a known gap
PIT_LOSS_SD_S = 1.5  # ASSUMED
DRAWS = 300


def races(client: OpenF1Client, year: int) -> list[dict[str, Any]]:
    now = time.strftime("%Y-%m-%dT%H:%M", time.gmtime())
    rows = client.frame("sessions", {"year": year, "session_name": "Race"}).to_dict("records")
    return sorted(
        (s for s in rows if str(s.get("date_end", "")) < now), key=lambda s: str(s["date_start"])
    )


def judge(fit_table: pd.DataFrame, test_table: pd.DataFrame) -> dict[str, Any]:
    n = int(test_table["lap_number"].max())
    m, dropped = drop_unphysical(fit_tyre_model(fit_table, out_lap_penalty=1.5, n_boot=0))
    if len(m.compounds) < 2:
        raise ValueError(f"fewer than two usable dry compounds (dropped {sorted(dropped)})")
    draws, bad = sr.restrict_draws(
        bootstrap_tyre_models(fit_table, n_boot=DRAWS, seed=1, out_lap_penalty=1.5), m.compounds
    )
    plans, times = sr.race_time_matrix(draws, n, PIT_LOSS_S, backend="auto")
    times = sr.add_pit_loss_noise(plans, times, PIT_LOSS_SD_S)
    dec = sr.decide(plans, times, top=1)
    win = sr.first_stop_window(plans, times)
    bt = sr.backtest_stops(test_table, win)
    return {
        "ok": True,
        "laps": n,
        "compounds": "/".join(m.compounds),
        "dropped_compounds": "/".join(sorted(dropped)),
        "draws": len(draws),
        "draws_dropped": bad,
        "pick": dec.pick,
        "pick_p_best": float(dec.table["p_best"].iloc[0]),
        "model_first_stop": win["median"],
        "window_lo": win["window"][0],
        "window_hi": win["window"][1],
        "p_one_stop": win["p_stops"].get(1, 0.0),
        "finishers_with_stop": len(bt.drivers),
        "coverage": bt.coverage,
        "median_offset_laps": bt.median_offset_laps,
        "stop_count_match": bt.stop_count_match,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--fit-year", type=int, default=None, help="fit on this season's race")
    a = ap.parse_args()
    client = OpenF1Client(CACHE)
    fit_by_circuit = (
        {s.get("circuit_short_name"): s for s in races(client, a.fit_year)} if a.fit_year else {}
    )
    rows = []
    for s in races(client, a.year):
        row: dict[str, Any] = {
            "date": str(s["date_start"])[:10],
            "event": s.get("location"),
            "circuit": s.get("circuit_short_name"),
            "session_key": int(s["session_key"]),
            "fit_on": a.fit_year or a.year,
        }
        try:
            test = race_lap_table(load_openf1_laps_only(int(s["session_key"]), CACHE))
            if a.fit_year:
                f = fit_by_circuit.get(s.get("circuit_short_name"))
                if f is None:
                    raise ValueError(f"no {a.fit_year} race at this circuit")
                fit = race_lap_table(load_openf1_laps_only(int(f["session_key"]), CACHE))
            else:
                fit = test
            row |= judge(fit, test)
        except Exception as e:  # one bad race must not stop the season
            row |= {"ok": False, "error": f"{type(e).__name__}: {e}"}
        rows.append(row)
        print(row["date"], row["event"], row.get("coverage", row.get("error")))
    suffix = f"_fit{a.fit_year}" if a.fit_year else ""
    out = Path(f"docs/season_{a.year}/strategy_backtest{suffix}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df.round(4).to_csv(out, index=False, encoding="utf-8")
    ok = df[df["ok"]]
    if not ok.empty:
        print(
            f"{len(ok)} of {len(df)} races: median coverage {ok['coverage'].median():.0%}, "
            f"median first-stop offset {ok['median_offset_laps'].median():+.1f} laps, "
            f"stop count right for {ok['stop_count_match'].median():.0%} of finishers"
        )
    print("wrote", out)


if __name__ == "__main__":
    main()
