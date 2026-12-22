"""Race strategy model: recovers known degradation and gives sane strategy answers."""

from __future__ import annotations

import math

import pytest

from apex.analysis.stint import (
    Strategy,
    TyreModel,
    drop_unphysical,
    enumerate_strategies,
    fit_tyre_model,
    pit_window,
    race_time,
    rank_strategies,
    safety_car_value,
    synthetic_race,
    undercut,
    with_deg,
)

TRUTH = TyreModel(
    base=95.0,
    offset={"SOFT": 0.0, "MEDIUM": 0.5, "HARD": 1.0},
    deg={"SOFT": 0.12, "MEDIUM": 0.06, "HARD": 0.03},
    fuel=-0.05,
    out_lap_penalty=1.5,
)


@pytest.fixture(scope="module")
def fitted() -> TyreModel:
    t = synthetic_race(TRUTH, drivers=20, n_laps=55, noise_s=0.2, seed=3)
    return fit_tyre_model(t, n_boot=100, seed=1, out_lap_penalty=1.5)


def test_fit_recovers_degradation(fitted: TyreModel) -> None:
    for c, d in TRUTH.deg.items():
        assert fitted.deg[c] == pytest.approx(d, abs=0.015)
        lo, hi = fitted.deg_ci[c]
        assert lo <= d <= hi
    assert fitted.offset["HARD"] - fitted.offset["SOFT"] == pytest.approx(1.0, abs=0.25)
    assert fitted.fuel == pytest.approx(-0.05, abs=0.01)


def test_fit_rejects_thin_data() -> None:
    t = synthetic_race(TRUTH, drivers=1, n_laps=20, seed=0)
    with pytest.raises(ValueError, match="clean laps"):
        fit_tyre_model(t, min_laps_per_compound=100, n_boot=0)
    with pytest.raises(ValueError, match="missing columns"):
        fit_tyre_model(t.drop(columns=["tyre_age"]), n_boot=0)


def test_round_trip() -> None:
    m = TyreModel.from_dict(TRUTH.to_dict())
    assert m.lap_time("hard", 10, 20) == TRUTH.lap_time("HARD", 10, 20)


def test_strategy_bookkeeping() -> None:
    s = Strategy((("MEDIUM", 20), ("HARD", 30)))
    assert s.stops == 1
    assert s.n_laps == 50
    assert s.pit_laps == (20,)
    assert s.label() == "M20 > H30"
    plans = enumerate_strategies(20, ("SOFT", "HARD"), max_stops=1, min_stint=5)
    assert all(len({c for c, _ in p.stints}) == 2 for p in plans)
    assert all(p.n_laps == 20 and min(n for _, n in p.stints) >= 5 for p in plans)


def test_race_time_counts_pit_and_out_lap() -> None:
    flat = TyreModel(
        90.0, {"SOFT": 0.0, "HARD": 0.0}, {"SOFT": 0.0, "HARD": 0.0}, out_lap_penalty=2.0
    )
    s = Strategy((("SOFT", 10), ("HARD", 10)))
    assert race_time(flat, s, pit_loss=20.0) == pytest.approx(20 * 90 + 20 + 2)
    sc = race_time(flat, s, pit_loss=20.0, slow_laps={10: 120.0})
    assert sc == pytest.approx(19 * 90 + 120 + 10 + 2)


def test_high_degradation_prefers_more_stops() -> None:
    low = rank_strategies(TRUTH, 50, pit_loss=22.0, step=2)
    assert low.iloc[0]["stops"] == 1
    high = rank_strategies(
        with_deg(with_deg(TRUTH, "MEDIUM", 0.35), "HARD", 0.25), 50, pit_loss=22.0, step=2
    )
    assert high.iloc[0]["stops"] == 2
    assert (low["gap_s"] >= 0).all()
    assert low["gap_s"].iloc[0] == 0


def test_pit_window_contains_best_and_widens_with_tolerance() -> None:
    narrow = pit_window(TRUTH, 50, 22.0, tolerance_s=0.5)
    wide = pit_window(TRUTH, 50, 22.0, tolerance_s=5.0)
    lo, hi = narrow["window"]
    assert lo <= hi
    assert set(narrow["first_stop_laps"]) <= set(wide["first_stop_laps"])


def test_undercut_depends_on_rival_tyre_age() -> None:
    fresh = undercut(TRUTH, 20, "MEDIUM", rival_age=5, new_compound="HARD", gap_s=1.0)
    old = undercut(TRUTH, 20, "MEDIUM", rival_age=30, new_compound="HARD", gap_s=1.0)
    assert old.gain_s > fresh.gain_s
    assert old.works
    assert not fresh.works
    with pytest.raises(ValueError, match="at least 1"):
        undercut(TRUTH, 20, "MEDIUM", 10, "HARD", 1.0, laps_until_rival_stops=0)


def test_safety_car_value_is_non_negative_and_zero_without_hazard() -> None:
    plan = Strategy((("MEDIUM", 25), ("HARD", 25)))
    none = safety_car_value(TRUTH, plan, 22.0, hazard_per_lap=0.0, n_sims=50)
    assert none.value_s == 0
    assert none.p_used == 0
    some = safety_car_value(TRUTH, plan, 22.0, hazard_per_lap=0.03, n_sims=400, seed=2)
    assert some.value_s > 0
    assert 0 < some.p_used < 1
    assert math.isclose(some.p_any_safety_car, 1 - 0.97**50)
    with pytest.raises(ValueError, match="one-stop"):
        safety_car_value(TRUTH, Strategy((("SOFT", 10), ("MEDIUM", 10), ("HARD", 10))), 22.0)


def test_cli_demo(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import json

    from typer.testing import CliRunner

    from apex.cli import app

    r = CliRunner().invoke(app, ["strategy", "--demo", "--out", str(tmp_path)])
    assert r.exit_code == 0, r.output
    data = json.loads((tmp_path / "demo_strategy.json").read_text())
    assert data["label"] == "MODEL OUTPUT"
    assert data["assumed"]["pit_loss_s"] == 22.0
    assert data["plans"][0]["gap_s"] == 0


def test_drop_unphysical_removes_negative_degradation() -> None:
    m = TyreModel(
        90.0,
        {"SOFT": 0.0, "MEDIUM": 1.0, "HARD": 0.2},
        {"SOFT": 0.06, "MEDIUM": -0.03, "HARD": 0.04},
        deg_ci={"SOFT": (0.0, 0.1), "MEDIUM": (-0.07, 0.0), "HARD": (0.02, 0.06)},
    )
    kept, dropped = drop_unphysical(m)
    assert dropped == {"MEDIUM": -0.03}
    assert kept.compounds == ("SOFT", "HARD")
    assert "MEDIUM" not in kept.offset
    assert "MEDIUM" not in kept.deg_ci
    same, none = drop_unphysical(kept)
    assert same is kept
    assert none == {}
