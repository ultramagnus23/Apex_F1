"""The C++ core matches the Python reference exactly. Skipped when the module is not built
(build it with `uv sync --group native` and `uv run python scripts/build_native.py`)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from apex.analysis.stint import (
    Strategy,
    TyreModel,
    fit_tyre_model,
    pit_window,
    race_time,
    rank_strategies,
    safety_car_value,
    synthetic_race,
)
from apex.sim import native
from apex.sim.lapsim import sensitivities, simulate
from apex.sim.params import CarParams

pytestmark = pytest.mark.skipif(not native.available(), reason="C++ core not built")

CAR = CarParams(p_eff=450.0, k_drag=6.0e-4, c_roll=0.15, mu_g=14.0, mu_k=4.5e-3)
TRUTH = TyreModel(
    base=95.0,
    offset={"SOFT": 0.0, "MEDIUM": 0.5, "HARD": 1.0},
    deg={"SOFT": 0.12, "MEDIUM": 0.06, "HARD": 0.03},
    cliff={"SOFT": 0.002, "MEDIUM": 0.0005, "HARD": 0.0},
    fuel=-0.05,
    out_lap_penalty=1.5,
)


def _track(seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    s = np.arange(0.0, 5000.0, 2.0)
    kappa = np.zeros_like(s)
    for c in rng.uniform(200, 4800, 9):
        r = rng.uniform(30, 400)
        kappa[(s > c) & (s < c + rng.uniform(40, 200))] = rng.choice([-1, 1]) / r
    return s, kappa


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("taper", [False, True])
def test_lap_simulation_matches_python_bit_for_bit(seed: int, taper: bool) -> None:
    p = replace(CAR, v_taper=75.0, taper_slope=6.0) if taper else CAR
    s, kappa = _track(seed)
    py = simulate(p, s, kappa)
    cc = simulate(p, s, kappa, backend="native")
    np.testing.assert_array_equal(cc.v, py.v)
    np.testing.assert_array_equal(cc.v_corner, py.v_corner)
    np.testing.assert_array_equal(cc.limited_by, py.limited_by)
    assert cc.lap_time == pytest.approx(py.lap_time, rel=1e-13)  # only summation order differs


def test_real_track_and_sensitivities_match(austin) -> None:  # type: ignore[no-untyped-def]
    from apex.analysis.compare import build_track_model
    from apex.core.laps import classify_laps

    track, _ = build_track_model(austin, classify_laps(austin))
    py = simulate(CAR, track.grid, track.kappa)
    cc = simulate(CAR, track.grid, track.kappa, backend="native")
    np.testing.assert_array_equal(cc.v, py.v)
    a = sensitivities(CAR, track.grid, track.kappa)
    b = sensitivities(CAR, track.grid, track.kappa, backend="native")
    for k in a:
        assert b[k] == pytest.approx(a[k], rel=1e-9, abs=1e-12)


def test_race_time_matches_with_and_without_safety_car() -> None:
    plan = Strategy((("SOFT", 12), ("MEDIUM", 20), ("HARD", 18)))
    for slow in (None, {12: 130.0, 13: 130.0}, {30: 128.0}):
        assert native.race_time(TRUTH, plan, 22.0, 2.0, slow) == race_time(
            TRUTH, plan, 22.0, 2.0, slow
        )


def test_strategy_ranking_is_identical() -> None:
    for stops in (1, 2):
        py = rank_strategies(TRUTH, 50, 22.0, max_stops=stops, top=0)
        cc = rank_strategies(TRUTH, 50, 22.0, max_stops=stops, top=0, backend="native")
        assert list(cc["plan"]) == list(py["plan"])
        np.testing.assert_array_equal(cc["time_s"].to_numpy(), py["time_s"].to_numpy())
    assert pit_window(TRUTH, 50, 22.0, backend="native") == pit_window(TRUTH, 50, 22.0)


def test_ranking_on_a_fitted_model_is_identical() -> None:
    m = fit_tyre_model(synthetic_race(TRUTH, drivers=16, n_laps=50, seed=4), n_boot=0)
    py = rank_strategies(m, 50, 21.0, top=25)
    cc = rank_strategies(m, 50, 21.0, top=25, backend="native")
    assert list(cc["plan"]) == list(py["plan"])


@pytest.mark.parametrize("hazard", [0.0, 0.02, 0.06])
def test_safety_car_monte_carlo_is_identical(hazard: float) -> None:
    plan = Strategy((("MEDIUM", 24), ("HARD", 26)))
    py = safety_car_value(TRUTH, plan, 22.0, hazard_per_lap=hazard, n_sims=500, seed=7)
    cc = safety_car_value(
        TRUTH, plan, 22.0, hazard_per_lap=hazard, n_sims=500, seed=7, backend="native"
    )
    assert cc == py


def test_rng_ends_where_python_would() -> None:
    plan = Strategy((("MEDIUM", 24), ("HARD", 26)))
    r1, r2 = np.random.default_rng(3), np.random.default_rng(3)
    native.safety_car_runs(TRUTH, plan, 22.0, 0.05, 4, 1.35, 16, 32, 50, r1)
    consumed = 0
    for _ in range(50):  # the Python loop's draws
        lap = 1
        while lap <= 50:
            consumed += 1
            lap += 4 if r2.random() < 0.05 else 1
    assert r1.random() == r2.random()
    assert consumed > 0


def test_backend_choice() -> None:
    assert native.use_native("python") is False
    assert native.use_native("auto") is True
    with pytest.raises(ValueError, match="unknown backend"):
        native.use_native("gpu")  # type: ignore[arg-type]
