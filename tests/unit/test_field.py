"""Every-car models and conservative ranking."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from apex.analysis.field import field_models, rank_with_ties, team_table


def _model(n: int, p: float) -> SimpleNamespace:
    params = SimpleNamespace(
        p_eff=p,
        p_eff_ci=(p - 10, p + 10),
        k_drag=6e-4,
        k_drag_ci=(5.9e-4, 6.1e-4),
        mu_g=14.0,
        mu_g_ci=(13.0, 15.0),
        v_max=90.0,
        provenance={"power_model": "constant"},
    )
    return SimpleNamespace(driver_number=n, params=params, long=SimpleNamespace(n_laps=5))


def test_field_models_fits_each_driver_and_reports_failures() -> None:
    tels = {
        f"{n}-{i}": SimpleNamespace(lap=SimpleNamespace(driver_number=n))
        for n in (1, 4, 16, 44)
        for i in range(2)
    }
    drivers = pd.DataFrame(
        {
            "driver_number": [1, 4, 16, 44],
            "name_acronym": ["VER", "NOR", "LEC", "HAM"],
            "team_name": ["Red Bull", "McLaren", "Ferrari", "Ferrari"],
        }
    )
    power = {1: 500.0, 4: 560.0, 16: 520.0}

    def fit(track: object, t: object, n: int) -> SimpleNamespace:
        if n not in power:
            raise ValueError("need full-throttle samples from at least 2 laps")
        return _model(n, power[n])

    res = field_models(None, tels, drivers, fit=fit)
    assert list(res.cars["driver"]) == ["VER", "NOR", "LEC"]
    assert res.failed == {"HAM": "need full-throttle samples from at least 2 laps"}
    assert res.teams.iloc[0]["team"] == "McLaren"  # sorted by power
    assert set(res.teams["team"]) == {"McLaren", "Ferrari", "Red Bull"}


def test_team_table_spans_both_drivers_intervals() -> None:
    cars = pd.DataFrame(
        {
            "team": ["A", "A"],
            "driver": ["X", "Y"],
            "power_wkg": [500.0, 520.0],
            "power_lo": [490.0, 505.0],
            "power_hi": [510.0, 540.0],
            "drag_k": [6e-4, 6.2e-4],
            "drag_lo": [5.9e-4, 6.0e-4],
            "drag_hi": [6.1e-4, 6.4e-4],
            "mech_grip_g": [1.4, 1.6],
            "top_speed_kmh": [320.0, 330.0],
        }
    )
    t = team_table(cars)
    assert t.loc[0, "power_wkg"] == pytest.approx(510.0)
    assert (t.loc[0, "power_lo"], t.loc[0, "power_hi"]) == (490.0, 540.0)
    assert t.loc[0, "drivers"] == "X/Y"


def test_rank_only_claims_an_order_where_intervals_separate() -> None:
    df = pd.DataFrame(
        {
            "v": [600.0, 595.0, 500.0, 400.0],
            "lo": [590.0, 585.0, 490.0, 390.0],
            "hi": [610.0, 605.0, 510.0, 410.0],
        }
    )
    assert list(rank_with_ties(df, "v", "lo", "hi")) == [1, 1, 3, 4]
    assert list(rank_with_ties(df, "v", "lo", "hi", higher_is_better=False)) == [3, 3, 2, 1]
