"""Reverse-engineered car models for every driver in a session, ranked with intervals.

One car model per driver (:func:`apex.analysis.car_model.reverse_engineer`), then a team
view: the two cars of a team share a design, so the team row is the mean of its drivers and
its interval spans both drivers' intervals. A ranking only claims an order where intervals
do not overlap; otherwise the rows are marked as level.

Everything here is MODEL OUTPUT built on the assumptions listed in
:mod:`apex.analysis.car_model`. Drivers whose fit fails (too few clean laps, for example
after a crash in Q1) are listed with the reason instead of being dropped silently.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from apex.analysis.car_model import CarModel, reverse_engineer

COLUMNS = (
    "driver_number",
    "driver",
    "team",
    "power_wkg",
    "power_lo",
    "power_hi",
    "drag_k",
    "drag_lo",
    "drag_hi",
    "mech_grip_g",
    "grip_lo_g",
    "grip_hi_g",
    "top_speed_kmh",
    "power_model",
    "n_laps",
)


@dataclass(frozen=True)
class FieldResult:
    cars: pd.DataFrame  # one row per driver with a model
    teams: pd.DataFrame  # one row per team
    failed: dict[str, str]  # driver code -> reason


def _row(m: CarModel, code: str, team: str) -> dict[str, Any]:
    p = m.params
    return {
        "driver_number": m.driver_number,
        "driver": code,
        "team": team,
        "power_wkg": p.p_eff,
        "power_lo": p.p_eff_ci[0],
        "power_hi": p.p_eff_ci[1],
        "drag_k": p.k_drag,
        "drag_lo": p.k_drag_ci[0],
        "drag_hi": p.k_drag_ci[1],
        "mech_grip_g": p.mu_g / 9.81,
        "grip_lo_g": p.mu_g_ci[0] / 9.81,
        "grip_hi_g": p.mu_g_ci[1] / 9.81,
        "top_speed_kmh": p.v_max * 3.6,
        "power_model": p.provenance.get("power_model", "constant"),
        "n_laps": m.long.n_laps,
    }


def field_models(
    track: Any,
    tels: dict[str, Any],
    drivers: pd.DataFrame,
    fit: Callable[..., CarModel] = reverse_engineer,
    **fit_kwargs: Any,
) -> FieldResult:
    """Fit every driver who has flying laps in ``tels``.

    ``drivers`` is the session's driver table (OpenF1 columns ``driver_number``,
    ``name_acronym`` and ``team_name``).
    """
    nums = sorted({int(t.lap.driver_number) for t in tels.values()})
    info = drivers.set_index("driver_number") if len(drivers) else pd.DataFrame()
    rows: list[dict[str, Any]] = []
    failed: dict[str, str] = {}
    for n in nums:
        code = str(info.loc[n, "name_acronym"]) if n in info.index else str(n)
        team = str(info.loc[n, "team_name"]) if n in info.index else "unknown"
        try:
            m = fit(track, tels, n, **fit_kwargs)
        except ValueError as e:
            failed[code] = str(e)
            continue
        rows.append(_row(m, code, team))
    cars = pd.DataFrame(rows, columns=list(COLUMNS))
    return FieldResult(cars, team_table(cars), failed)


def team_table(cars: pd.DataFrame) -> pd.DataFrame:
    """Team means, with the interval from the lowest to the highest driver bound."""
    if cars.empty:
        return pd.DataFrame(
            columns=[
                "team",
                "drivers",
                "power_wkg",
                "power_lo",
                "power_hi",
                "drag_k",
                "drag_lo",
                "drag_hi",
                "mech_grip_g",
                "top_speed_kmh",
            ]
        )
    g = cars.groupby("team")
    out = pd.DataFrame(
        {
            "drivers": g["driver"].apply(lambda s: "/".join(sorted(s))),
            "power_wkg": g["power_wkg"].mean(),
            "power_lo": g["power_lo"].min(),
            "power_hi": g["power_hi"].max(),
            "drag_k": g["drag_k"].mean(),
            "drag_lo": g["drag_lo"].min(),
            "drag_hi": g["drag_hi"].max(),
            "mech_grip_g": g["mech_grip_g"].mean(),
            "top_speed_kmh": g["top_speed_kmh"].mean(),
        }
    ).reset_index()
    return out.sort_values("power_wkg", ascending=False).reset_index(drop=True)


def rank_with_ties(
    df: pd.DataFrame, value: str, lo: str, hi: str, higher_is_better: bool = True
) -> pd.Series:
    """Rank rows by ``value``; a row shares the rank above it when their intervals overlap.

    This is deliberately conservative: an order is only claimed where the data supports it.
    """
    order = df[value].sort_values(ascending=not higher_is_better).index
    ranks = pd.Series(index=df.index, dtype=float)
    rank = 0
    prev = None
    for pos, i in enumerate(order, start=1):
        if prev is None:
            rank = 1
        else:
            a_lo, a_hi = df.loc[prev, lo], df.loc[prev, hi]
            b_lo, b_hi = df.loc[i, lo], df.loc[i, hi]
            overlap = not (b_hi < a_lo or b_lo > a_hi)
            if not overlap or not np.all(np.isfinite([a_lo, a_hi, b_lo, b_hi])):
                rank = pos
        ranks[i] = rank
        prev = i
    return ranks.astype(int)
