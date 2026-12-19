"""Strategy under uncertainty: which plan to run when the tyre model itself is uncertain.

:func:`apex.analysis.stint.rank_strategies` ranks plans for one fitted tyre model. But the
fit is uncertain (a compound seen on a handful of stints has a wide interval), and so is the
pit loss. This module treats the plan choice as a decision under uncertainty:

1. :func:`apex.analysis.stint.bootstrap_tyre_models` refits the tyre model on resampled
   whole stints, giving a set of plausible models (draws).
2. :func:`race_time_matrix` computes the race time of every legal plan under every draw (in
   C++ when built: tens of thousands of plans times hundreds of draws).
3. :func:`decide` scores each plan by its **regret** in each draw: how much slower it is than
   the best plan for that draw. It reports the probability each plan is the best one, the
   expected regret, and the 90th percentile of regret (how bad a bad day is). The pick is the
   plan with the lowest expected regret; a plan that is often best but sometimes far off is
   flagged by its tail.
4. :func:`first_stop_window` gives the distribution of the best first-stop lap across draws.
5. :func:`backtest_stops` compares that window with the stops drivers really made.

Everything here is MODEL OUTPUT, and pit loss is ASSUMED unless supplied.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from apex.analysis.stint import (
    Strategy,
    TyreModel,
    enumerate_strategies,
    race_time,
)
from apex.sim import native
from apex.sim.native import Backend, use_native

TIE_S = 1e-9  # race times this close are the same plan outcome


def race_time_matrix(
    draws: list[TyreModel],
    n_laps: int,
    pit_loss: float,
    max_stops: int = 2,
    min_stint: int = 5,
    step: int = 1,
    backend: Backend = "auto",
) -> tuple[list[Strategy], np.ndarray]:
    """Plans and their race times under each draw, shape (draws, plans)."""
    if not draws:
        raise ValueError("no model draws (the bootstrap kept none; too few stints?)")
    comps = draws[0].compounds
    if len(comps) < 2:
        raise ValueError("need two dry compounds in the model for a legal plan")
    if use_native(backend):
        return native.race_times_matrix(draws, n_laps, pit_loss, max_stops, min_stint, step)
    plans = enumerate_strategies(n_laps, comps, max_stops, min_stint, step)
    mat = np.array([[race_time(m, s, pit_loss) for s in plans] for m in draws])
    return plans, mat


def add_pit_loss_noise(
    plans: list[Strategy], times: np.ndarray, sd: float, seed: int = 0
) -> np.ndarray:
    """Pit loss varies (pit-lane traffic, a slow stop). Add one draw of it per row, per stop."""
    if sd <= 0:
        return times
    rng = np.random.default_rng(seed)
    stops = np.array([p.stops for p in plans], dtype=float)
    out: np.ndarray = times + rng.normal(0.0, sd, size=(times.shape[0], 1)) * stops[None, :]
    return out


@dataclass(frozen=True)
class Decision:
    table: pd.DataFrame  # one row per plan, best (lowest expected regret) first
    n_draws: int

    @property
    def pick(self) -> str:
        return str(self.table["plan"].iloc[0])


def decide(plans: list[Strategy], times: np.ndarray, top: int = 10) -> Decision:
    """Score plans by regret against the best plan of each draw."""
    best = times.min(axis=1, keepdims=True)
    regret = times - best
    # Plans with identical times (with linear wear, running the same stints in the other order
    # gives the same total) share a draw's win equally.
    tied = regret <= TIE_S
    p_best = (tied / tied.sum(axis=1, keepdims=True)).mean(axis=0)
    df = pd.DataFrame(
        {
            "plan": [p.label() for p in plans],
            "stops": [p.stops for p in plans],
            "pit_laps": [p.pit_laps for p in plans],
            "p_best": p_best,
            "expected_regret_s": regret.mean(axis=0),
            "regret_p90_s": np.percentile(regret, 90, axis=0),
            "time_mean_s": times.mean(axis=0),
            "time_lo_s": np.percentile(times, 5, axis=0),
            "time_hi_s": np.percentile(times, 95, axis=0),
        }
    )
    df = df.sort_values(["expected_regret_s", "regret_p90_s"], kind="stable").reset_index(drop=True)
    return Decision(df.head(top) if top else df, times.shape[0])


def first_stop_window(
    plans: list[Strategy], times: np.ndarray, stops: int | None = None, level: float = 0.8
) -> dict[str, Any]:
    """Distribution of the best plan's first stop across draws (optionally for a stop count)."""
    idx = np.arange(len(plans))
    if stops is not None:
        idx = np.array([i for i, p in enumerate(plans) if p.stops == stops])
        if idx.size == 0:
            raise ValueError(f"no {stops}-stop plan")
    sub = times[:, idx]
    first = np.array([plans[i].pit_laps[0] for i in idx], dtype=float)
    # Among plans tied for best in a draw, take the earliest first stop, so mirrored plans
    # (same stints, other order) do not split the window.
    tied = sub - sub.min(axis=1, keepdims=True) <= TIE_S
    laps = np.where(tied, first[None, :], np.inf).min(axis=1)
    best = idx[np.argmax(tied & (first[None, :] == laps[:, None]), axis=1)]
    a = (1 - level) / 2
    lo, hi = np.percentile(laps, [100 * a, 100 * (1 - a)])
    counts = pd.Series([plans[i].stops for i in best]).value_counts(normalize=True)
    return {
        "median": float(np.median(laps)),
        "window": (int(np.floor(lo)), int(np.ceil(hi))),
        "level": level,
        "p_stops": {int(str(k)): float(v) for k, v in counts.sort_index().items()},
    }


def actual_stops(table: pd.DataFrame) -> pd.DataFrame:
    """Each driver's real stops from a race lap table: in-laps and the number of stops.

    The in-lap of stint ``k`` is its last lap, for every stint but the driver's last.
    """
    rows = []
    for d, g in table.groupby("driver_number"):
        last_lap = g.groupby("stint_number")["lap_number"].max().sort_index()
        in_laps = [int(x) for x in last_lap.iloc[:-1]]
        rows.append(
            {
                "driver_number": int(str(d)),
                "stops": len(in_laps),
                "first_stop": in_laps[0] if in_laps else None,
                "in_laps": tuple(in_laps),
                "laps": int(g["lap_number"].max()),
            }
        )
    return pd.DataFrame(rows)


@dataclass(frozen=True)
class Backtest:
    drivers: pd.DataFrame  # one row per driver with an in-window flag
    coverage: float  # share of drivers whose first stop fell inside the window
    median_offset_laps: float  # real first stop minus the model's median first stop
    stop_count_match: float  # share whose number of stops equals the model's most likely count


def backtest_stops(
    table: pd.DataFrame, window: dict[str, Any], full_distance: bool = True
) -> Backtest:
    """Compare the model's first-stop window with what drivers did.

    With ``full_distance`` only drivers who completed the race distance count, since a
    retirement says nothing about the plan.
    """
    st = actual_stops(table)
    if full_distance:
        st = st[st["laps"] == st["laps"].max()]
    st = st[st["first_stop"].notna()].copy()
    if st.empty:
        raise ValueError("no driver with a pit stop to compare")
    lo, hi = window["window"]
    st["in_window"] = st["first_stop"].between(lo, hi)
    likely = max(window["p_stops"], key=window["p_stops"].get)
    return Backtest(
        st.reset_index(drop=True),
        float(st["in_window"].mean()),
        float(st["first_stop"].median() - window["median"]),
        float((st["stops"] == likely).mean()),
    )


def restrict_draws(
    draws: list[TyreModel], compounds: tuple[str, ...]
) -> tuple[list[TyreModel], int]:
    """Keep only ``compounds`` in each draw and drop draws with negative wear on any of them.

    Tyres do not get faster with age; a draw that says so is a confounded refit, not a
    plausible car. Returns the kept draws and how many were dropped.
    """
    from dataclasses import replace

    kept = []
    for m in draws:
        if any(m.deg[c] < 0 for c in compounds):
            continue
        kept.append(
            replace(
                m,
                offset={c: m.offset[c] for c in compounds},
                deg={c: m.deg[c] for c in compounds},
                cliff={c: v for c, v in m.cliff.items() if c in compounds},
            )
        )
    return kept, len(draws) - len(kept)
