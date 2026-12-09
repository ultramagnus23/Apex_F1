"""Reverse-engineered car model and lap simulator."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from apex.analysis.car_model import fit_grip, fit_longitudinal
from apex.sim.lapsim import simulate
from apex.sim.params import CarParams

TRUE = CarParams(p_eff=600.0, k_drag=7e-4, c_roll=0.15, mu_g=14.0, mu_k=9e-3)


def _synthetic_laps(p: CarParams, n_laps: int = 8, noise: float = 0.3, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    laps = {}
    for i in range(n_laps):
        v = rng.uniform(40, 90, 300)
        a = p.p_eff / v - p.k_drag * v**2 - p.c_roll + rng.normal(0, noise, len(v))
        laps[str(i)] = pd.DataFrame({"v": v, "a": a})
    return laps


def test_longitudinal_fit_recovers_power_and_drag() -> None:
    fit = fit_longitudinal(_synthetic_laps(TRUE), n_boot=200)
    assert fit.p_eff == pytest.approx(TRUE.p_eff, rel=0.03)
    assert fit.k_drag == pytest.approx(TRUE.k_drag, rel=0.05)
    assert fit.p_eff_ci[0] <= TRUE.p_eff <= fit.p_eff_ci[1]
    assert fit.k_drag_ci[0] <= TRUE.k_drag <= fit.k_drag_ci[1]
    assert all(abs(r) < 0.2 for r in fit.residual_by_band.values())


def test_longitudinal_fit_needs_two_laps() -> None:
    laps = _synthetic_laps(TRUE, n_laps=1)
    with pytest.raises(ValueError, match="at least 2 laps"):
        fit_longitudinal(laps)


def test_grip_fit_recovers_mechanical_and_aero() -> None:
    v = np.array([20.0, 25.0, 30.0, 40.0, 50.0, 60.0])
    a = TRUE.mu_g + TRUE.mu_k * v**2
    g = fit_grip(pd.DataFrame({"corner": list("ABCDEF"), "v": v, "a_lat": a}), n_boot=100)
    assert g.mu_g == pytest.approx(TRUE.mu_g, rel=1e-6)
    assert g.mu_k == pytest.approx(TRUE.mu_k, rel=1e-6)


def test_top_speed_balances_power_and_drag() -> None:
    v = TRUE.v_max
    assert TRUE.p_eff / v - TRUE.k_drag * v * v - TRUE.c_roll == pytest.approx(0.0, abs=1e-9)


def _oval(length: float = 4000.0, radius: float = 80.0) -> tuple[np.ndarray, np.ndarray]:
    s = np.arange(0.0, length, 1.0)
    k = np.zeros_like(s)
    arc = np.pi * radius
    straight = (length - 2 * arc) / 2
    k[(s >= straight) & (s < straight + arc)] = 1 / radius
    k[s >= 2 * straight + arc] = 1 / radius
    return s, k


def test_lapsim_respects_corner_limit_and_is_closed() -> None:
    s, k = _oval()
    res = simulate(TRUE, s, k)
    v_c = np.sqrt(TRUE.mu_g / (1 / 80.0 - TRUE.mu_k))
    assert np.all(res.v[k > 0] <= v_c + 1e-6)
    assert abs(res.v[0] - res.v[-1]) < 1.0  # closed lap: start and end speeds meet
    assert res.v.max() <= TRUE.v_max + 1e-6
    assert set(np.unique(res.limited_by)) <= {"corner", "power", "traction", "brake"}


def test_lapsim_trade_offs_have_the_right_sign() -> None:
    s, k = _oval()
    base = simulate(TRUE, s, k).lap_time
    assert simulate(replace(TRUE, p_eff=TRUE.p_eff * 1.1), s, k).lap_time < base
    assert simulate(replace(TRUE, k_drag=TRUE.k_drag * 1.1), s, k).lap_time > base
    assert simulate(replace(TRUE, mu_g=TRUE.mu_g * 1.1), s, k).lap_time < base


def test_field_model_on_real_session(austin) -> None:  # type: ignore[no-untyped-def]
    from apex.analysis.car_model import reverse_engineer
    from apex.analysis.compare import build_track_model
    from apex.core.align import align_lap
    from apex.core.laps import classify_laps
    from apex.sim.lapsim import validate

    track, tels = build_track_model(austin, classify_laps(austin))
    model = reverse_engineer(track, tels, n_boot=50)
    p = model.params
    assert 250 < p.p_eff < 1200  # W/kg: plausible for a 2026 car at its effective level
    assert 250 / 3.6 < p.v_max < 380 / 3.6
    assert 1.0 < p.mu_g / 9.81 < 2.5
    best = min(tels, key=lambda k: tels[k].lap.lap_duration)
    v_actual = align_lap(tels[best], track.line).channel("speed", track.grid)
    check = validate(p, track, v_actual, tels[best].lap.lap_duration)
    assert abs(check.error_s) < 3.0  # within 3 s of the real lap; 2026 Austin gives about -0.5 s
