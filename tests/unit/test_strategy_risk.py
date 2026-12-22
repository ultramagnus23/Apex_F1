"""Strategy under uncertainty: bootstrap draws, regret, first-stop window and the backtest."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from apex.analysis import strategy_risk as sr
from apex.analysis.stint import (
    Strategy,
    TyreModel,
    bootstrap_tyre_models,
    fit_tyre_model,
    rank_strategies,
    synthetic_race,
    with_deg,
)
from apex.sim import native

TRUTH = TyreModel(
    base=95.0,
    offset={"SOFT": 0.0, "MEDIUM": 0.5, "HARD": 1.0},
    deg={"SOFT": 0.12, "MEDIUM": 0.06, "HARD": 0.03},
    fuel=-0.05,
    out_lap_penalty=1.5,
)


@pytest.fixture(scope="module")
def race() -> pd.DataFrame:
    return synthetic_race(TRUTH, drivers=20, n_laps=50, noise_s=0.2, seed=3)


@pytest.fixture(scope="module")
def draws(race: pd.DataFrame) -> list[TyreModel]:
    return bootstrap_tyre_models(race, n_boot=120, seed=1, out_lap_penalty=1.5)


def test_draws_are_the_intervals_of_the_fit(race: pd.DataFrame, draws: list[TyreModel]) -> None:
    fit = fit_tyre_model(race, n_boot=120, seed=1, out_lap_penalty=1.5)
    for c in fit.compounds:
        lo, hi = fit.deg_ci[c]
        d = np.array([m.deg[c] for m in draws])
        assert np.percentile(d, 2.5) == pytest.approx(lo)
        assert np.percentile(d, 97.5) == pytest.approx(hi)
        assert lo <= TRUTH.deg[c] <= hi


def test_python_and_native_matrices_agree(draws: list[TyreModel]) -> None:
    if not native.available():
        pytest.skip("C++ core not built")
    few = draws[:6]
    p1, m1 = sr.race_time_matrix(few, 30, 22.0, backend="python")
    p2, m2 = sr.race_time_matrix(few, 30, 22.0, backend="native")
    assert [p.label() for p in p1] == [p.label() for p in p2]
    np.testing.assert_array_equal(m1, m2)


def test_one_draw_reduces_to_the_ranking() -> None:
    plans, times = sr.race_time_matrix([TRUTH], 40, 22.0, backend="python")
    dec = sr.decide(plans, times, top=0)
    ranked = rank_strategies(TRUTH, 40, 22.0, top=0)
    assert dec.table["expected_regret_s"].iloc[0] == 0
    assert set(dec.table.loc[dec.table["p_best"] > 0, "plan"]) <= set(
        ranked.loc[ranked["gap_s"] <= sr.TIE_S, "plan"]
    )
    assert dec.table["p_best"].sum() == pytest.approx(1.0)


def test_regret_ranks_a_safe_plan_over_a_gamble() -> None:
    # Plan A is best in 60% of worlds by 1 s but loses 20 s in the rest; B is never far off.
    plans = [Strategy((("SOFT", 20), ("HARD", 30))), Strategy((("MEDIUM", 25), ("HARD", 25)))]
    a = np.r_[np.full(60, 100.0), np.full(40, 121.0)]
    b = np.full(100, 101.0)
    dec = sr.decide(plans, np.c_[a, b], top=0)
    gamble = dec.table.set_index("plan").loc["S20 > H30"]
    assert gamble["p_best"] == pytest.approx(0.6)
    assert dec.pick == "M25 > H25"  # higher chance of winning is not the better decision
    assert gamble["regret_p90_s"] == pytest.approx(20.0)


def test_mirrored_plans_share_wins_and_do_not_split_the_window(
    draws: list[TyreModel],
) -> None:
    plans, times = sr.race_time_matrix(draws[:20], 36, 22.0)
    dec = sr.decide(plans, times, top=0)
    t = dec.table.set_index("plan")
    top = dec.table.iloc[0]
    mirror = " > ".join(reversed(top["plan"].split(" > ")))
    assert t.loc[mirror, "p_best"] == pytest.approx(top["p_best"])
    win = sr.first_stop_window(plans, times, stops=1)
    lo, hi = win["window"]
    assert hi - lo <= 6  # not one end of each mirrored plan
    assert lo <= win["median"] <= hi


def test_uncertainty_widens_the_window(draws: list[TyreModel]) -> None:
    sure = [TRUTH] * 10
    p1, t1 = sr.race_time_matrix(sure, 36, 22.0)
    p2, t2 = sr.race_time_matrix(draws[:25], 36, 22.0)
    w1, w2 = sr.first_stop_window(p1, t1), sr.first_stop_window(p2, t2)
    assert w1["window"][0] == w1["window"][1]
    assert (w2["window"][1] - w2["window"][0]) >= (w1["window"][1] - w1["window"][0])


def test_pit_loss_noise_penalises_extra_stops_only() -> None:
    plans = [
        Strategy((("SOFT", 25), ("HARD", 25))),
        Strategy((("SOFT", 15), ("MEDIUM", 15), ("HARD", 20))),
    ]
    base = np.zeros((500, 2))
    noisy = sr.add_pit_loss_noise(plans, base, sd=2.0, seed=0)
    assert np.std(noisy[:, 1]) == pytest.approx(2 * np.std(noisy[:, 0]))
    assert sr.add_pit_loss_noise(plans, base, sd=0.0) is base


def test_restrict_draws_drops_negative_wear() -> None:
    bad = with_deg(TRUTH, "MEDIUM", -0.01)
    kept, dropped = sr.restrict_draws([TRUTH, bad, TRUTH], ("SOFT", "MEDIUM"))
    assert dropped == 1
    assert all(m.compounds == ("SOFT", "MEDIUM") for m in kept)
    kept2, dropped2 = sr.restrict_draws([bad], ("SOFT", "HARD"))
    assert dropped2 == 0  # MEDIUM is not used, so its sign does not matter
    assert kept2[0].compounds == ("SOFT", "HARD")


def test_actual_stops_reads_in_laps() -> None:
    rows = []
    for lap in range(1, 31):
        stint = 1 if lap <= 12 else (2 if lap <= 22 else 3)
        rows.append({"driver_number": 1, "lap_number": lap, "stint_number": stint})
    for lap in range(1, 20):  # retired after lap 19, one stop on lap 10
        rows.append({"driver_number": 2, "lap_number": lap, "stint_number": 1 if lap <= 10 else 2})
    st = sr.actual_stops(pd.DataFrame(rows)).set_index("driver_number")
    assert st.loc[1, "in_laps"] == (12, 22)
    assert st.loc[1, "stops"] == 2
    assert st.loc[2, "first_stop"] == 10


def test_backtest_counts_only_finishers(race: pd.DataFrame) -> None:
    win = {"median": 20.0, "window": (15, 25), "p_stops": {1: 0.7, 2: 0.3}}
    bt = sr.backtest_stops(race, win)
    st = sr.actual_stops(race)
    inside = st["first_stop"].between(15, 25).mean()
    assert bt.coverage == pytest.approx(inside)
    assert bt.stop_count_match == pytest.approx((st["stops"] == 1).mean())
    assert bt.median_offset_laps == pytest.approx(st["first_stop"].median() - 20.0)


def test_cli_demo_with_draws(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from typer.testing import CliRunner

    from apex.cli import app

    r = CliRunner().invoke(
        app, ["strategy", "--demo", "--draws", "8", "--backend", "auto", "--out", str(tmp_path)]
    )
    assert r.exit_code == 0, r.output
    data = json.loads((tmp_path / "demo_strategy.json").read_text())
    u = data["uncertainty"]
    assert u["draws"] + u["draws_dropped"] <= 8
    assert u["plans"][0]["expected_regret_s"] <= u["plans"][1]["expected_regret_s"]
    assert "backtest" not in u  # no real stops in a synthetic race
