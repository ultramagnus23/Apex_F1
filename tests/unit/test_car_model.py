"""Reverse-engineered car model and lap simulator."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from apex.analysis.car_model import (
    corner_points,
    fit_coast_drag,
    fit_grip,
    fit_longitudinal,
    grip_warning,
)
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


TAPER = replace(TRUE, p_eff=560.0, k_drag=6e-4, v_taper=80.0, taper_slope=12.0)


def _curve_laps(p: CarParams, n_laps: int = 10, noise: float = 0.3, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    laps = {}
    for i in range(n_laps):
        v = rng.uniform(35, 92, 250)
        a = np.array([p.accel(x) for x in v]) + rng.normal(0, noise, len(v))
        laps[str(i)] = pd.DataFrame({"v": v, "a": a})
    return laps


def test_power_curve_recovers_taper_and_beats_constant_power() -> None:
    from apex.analysis.car_model import fit_power_curve

    fit = fit_power_curve(_curve_laps(TAPER), n_boot=100)
    assert fit.p0 == pytest.approx(560.0, rel=0.02)
    assert fit.k_drag == pytest.approx(6e-4, rel=0.05)
    assert fit.taper_slope == pytest.approx(12.0, rel=0.15)
    assert abs(fit.v_taper * 3.6 - 288.0) <= 10.0  # grid step is 10 km/h
    assert fit.prefer_taper
    assert fit.cv_rmse_taper < fit.cv_rmse_constant
    assert all(abs(r) < 0.2 for r in fit.residual_by_band.values())


def test_power_curve_keeps_constant_power_when_there_is_no_taper() -> None:
    from apex.analysis.car_model import fit_power_curve

    fit = fit_power_curve(_curve_laps(replace(TAPER, v_taper=float("inf"))), n_boot=50)
    assert not fit.prefer_taper
    assert fit.p0 == pytest.approx(560.0, rel=0.03)


def test_power_curve_needs_three_laps() -> None:
    from apex.analysis.car_model import fit_power_curve

    with pytest.raises(ValueError, match="at least 3 laps"):
        fit_power_curve(_curve_laps(TAPER, n_laps=2))


def test_taper_lowers_top_speed_and_lapsim_uses_it() -> None:
    flat = replace(TAPER, v_taper=float("inf"), taper_slope=0.0)
    assert TAPER.v_max < flat.v_max
    assert TAPER.accel(TAPER.v_max) == pytest.approx(0.0, abs=1e-6)
    s, k = _oval(length=6000.0)
    res = simulate(TAPER, s, k)
    assert res.v.max() <= TAPER.v_max + 1e-6
    assert res.lap_time > simulate(flat, s, k).lap_time
    assert TAPER.to_dict()["v_taper_kmh"] == pytest.approx(288.0)
    assert flat.to_dict()["v_taper_kmh"] is None


def test_austin_2026_field_keeps_constant_power(austin) -> None:  # type: ignore[no-untyped-def]
    """Regression on the committed fixture: the taper does not earn its place at Austin.

    With physical limits on the fit, the best taper leaves held-out error almost unchanged
    and pushes drag towards zero, so ``auto`` keeps constant power.
    """
    from apex.analysis.car_model import reverse_engineer
    from apex.analysis.compare import build_track_model
    from apex.core.laps import classify_laps

    track, tels = build_track_model(austin, classify_laps(austin))
    m = reverse_engineer(track, tels, None, n_boot=100)
    assert m.params.provenance["power_model"] == "constant"
    assert m.power_curve is not None
    assert not m.power_curve.prefer_taper
    assert m.power_curve.cv_rmse_constant - m.power_curve.cv_rmse_taper < 0.01
    assert m.params.p_eff == pytest.approx(444, abs=5)


def _coast_laps(k: float, n_laps: int = 8, noise: float = 0.25, seed: int = 1) -> dict:
    rng = np.random.default_rng(seed)
    laps = {}
    for i in range(n_laps):
        v = rng.uniform(40, 90, 20)
        a = -k * v**2 - 0.15 + rng.normal(0, noise, len(v))
        laps[str(i)] = pd.DataFrame({"v": v, "a": a})
    return laps


def test_coast_fit_recovers_drag_with_interval() -> None:
    fit = fit_coast_drag(_coast_laps(TRUE.k_drag), n_boot=200)
    assert fit.k_drag == pytest.approx(TRUE.k_drag, rel=0.05)
    lo, hi = fit.k_drag_ci
    assert lo < fit.k_drag < hi
    assert (hi - lo) / fit.k_drag < 0.05  # tight, not guaranteed to cover the truth on one seed
    assert fit.cda_m2(800.0) == pytest.approx(TRUE.cda_m2(800.0), rel=0.05)


def test_coast_fit_refuses_too_few_samples() -> None:
    with pytest.raises(ValueError, match="coasting samples"):
        fit_coast_drag(_coast_laps(TRUE.k_drag, n_laps=3))


def test_apex_window_ignores_curvature_far_from_the_speed_minimum() -> None:
    s = np.arange(0.0, 200.0, 1.0)
    v = 100.0 + np.abs(s - 100.0)  # minimum at 100 m
    kappa = np.full_like(s, 0.005)
    kappa[20] = 0.05  # spike 80 m before the apex
    corner = SimpleNamespace(kind="braking", s_start=0.0, s_end=199.0, label="C1")
    whole = corner_points(s, v, kappa, [corner])
    near = corner_points(s, v, kappa, [corner], apex_window_m=30.0)
    assert whole["a_lat"].iloc[0] == pytest.approx(10 * near["a_lat"].iloc[0])


def test_grip_warning_names_impossible_corners() -> None:
    pts = pd.DataFrame({"corner": ["C1", "C6"], "v": [30.0, 60.0], "a_lat": [30.0, 68.0]})
    assert "C6 6.9 g" in grip_warning(pts)
    assert "C1" not in grip_warning(pts)
    assert grip_warning(pts.iloc[:1]) == ""
