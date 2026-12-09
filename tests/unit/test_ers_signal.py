from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from apex.analysis.ers import ClipConfig, lap_clipping
from apex.analysis.ers_signal import (
    SIGNAL_CONFOUNDERS,
    all_signals,
    join_speeds,
    within_driver_association,
)
from apex.core.laps import classify_laps
from apex.core.session import SessionData


def synthetic(
    rng: np.random.Generator,
    *,
    effect_kmh_per_s: float,
    n_sessions: int = 12,
    n_drivers: int = 18,
    laps: int = 3,
    car_confound: float = 0.0,
) -> pd.DataFrame:
    """Lap table with a planted within-driver effect and optional between-car confound.

    ``car_confound`` gives cars that clip more a lower baseline trap speed, which a
    naive across-driver comparison would read as an effect.
    """
    rows = []
    for s in range(n_sessions):
        for d in range(n_drivers):
            car_clip = rng.uniform(0.0, 4.0)
            base = 320.0 - car_confound * car_clip + rng.normal(0, 4)
            for lap in range(laps):
                clip = max(0.0, car_clip + rng.normal(0, 1.0))
                st = base + effect_kmh_per_s * clip + rng.normal(0, 1.5)
                rows.append(
                    {
                        "session_key": s,
                        "driver_number": d,
                        "lap_number": lap + 1,
                        "clip_s": clip,
                        "events": round(clip / 1.2),
                        "st_speed": round(st),
                        "i1_speed": round(base - 40 + rng.normal(0, 2)),
                    }
                )
    return pd.DataFrame(rows)


def test_planted_negative_effect_is_found() -> None:
    df = synthetic(np.random.default_rng(1), effect_kmh_per_s=-2.0)
    r = within_driver_association(df, "st_speed", n_perm=999, n_boot=300)
    assert r.verdict == "SUPPORTS"
    assert r.p_value < 0.01
    assert r.slope_ci[0] < -2.0 < r.slope_ci[1]
    assert r.slope_kmh_per_s == pytest.approx(-2.0, abs=0.4)


def test_null_is_not_called_significant() -> None:
    hits = 0
    for seed in range(20):
        df = synthetic(np.random.default_rng(100 + seed), effect_kmh_per_s=0.0)
        r = within_driver_association(df, "st_speed", n_perm=199, n_boot=50, seed=seed)
        hits += r.verdict != "INCONCLUSIVE"
    assert hits <= 3  # two one-sided 5% tests: about 10% expected, allow slack


def test_between_car_confound_does_not_leak_in() -> None:
    # Cars that clip more are slower on the straight, but within a driver clipping
    # does nothing. An across-driver comparison would be fooled; this must not be.
    df = synthetic(np.random.default_rng(7), effect_kmh_per_s=0.0, car_confound=6.0)
    naive = np.corrcoef(df["clip_s"], df["st_speed"])[0, 1]
    assert naive < -0.5
    r = within_driver_association(df, "st_speed", n_perm=999, n_boot=200)
    assert r.verdict == "INCONCLUSIVE"
    assert abs(r.slope_kmh_per_s) < 0.5


def test_positive_effect_contradicts() -> None:
    df = synthetic(np.random.default_rng(3), effect_kmh_per_s=2.0)
    r = within_driver_association(df, "st_speed", n_perm=999, n_boot=200)
    assert r.verdict == "CONTRADICTS"


def test_failed_trap_readings_and_single_lap_drivers_are_dropped() -> None:
    df = synthetic(np.random.default_rng(4), effect_kmh_per_s=-2.0, n_sessions=2)
    df.loc[df.index[:5], "st_speed"] = 0
    df.loc[df.index[5:8], "st_speed"] = np.nan
    lonely = df.iloc[[0]].assign(driver_number=99, st_speed=300)
    r = within_driver_association(pd.concat([df, lonely]), "st_speed", n_perm=99, n_boot=20)
    # Rows 0-7 lose their speed: drivers 0 and 1 lose every lap, driver 2 keeps one lap
    # (too few to compare), and the single-lap driver 99 never qualifies.
    assert r.n_laps == len(df) - 9
    assert r.n_groups == 2 * 18 - 3


def test_too_little_data_is_inconclusive_not_an_error() -> None:
    df = synthetic(np.random.default_rng(5), effect_kmh_per_s=-2.0, n_sessions=1, n_drivers=1)
    r = within_driver_association(df, "st_speed", n_perm=9, n_boot=9)
    assert r.verdict == "INCONCLUSIVE"
    assert np.isnan(r.slope_kmh_per_s)


def test_all_signals_and_serialisation() -> None:
    df = synthetic(np.random.default_rng(6), effect_kmh_per_s=-2.0, n_sessions=3)
    out = all_signals(df, "clip_s", n_perm=99, n_boot=20)
    assert [r.signal for r in out] == ["st_speed", "i1_speed"]
    d = out[0].to_dict()
    assert d["tag"].startswith("OBSERVED")
    assert isinstance(d["slope_ci"], list)
    assert any("slipstream" in c for c in SIGNAL_CONFOUNDERS)


def test_join_on_real_fixture_laps(austin: SessionData) -> None:
    classified = classify_laps(austin)
    valid = classified[classified["valid"]].sort_values("lap_duration")
    best = valid.groupby("driver_number", sort=False).head(3)
    rows = []
    for r in best.itertuples():
        lc = lap_clipping(austin, int(r.driver_number), int(r.lap_number), ClipConfig())
        rows.append(
            {"driver_number": lc.driver_number, "lap_number": lc.lap_number, "clip_s": lc.clip_s}
        )
    table = join_speeds(pd.DataFrame(rows), austin.laps)
    assert len(table) == len(rows)
    assert table["st_speed"].notna().mean() > 0.9
    r = within_driver_association(table, "st_speed", n_perm=199, n_boot=50)
    assert r.verdict in {"SUPPORTS", "CONTRADICTS", "INCONCLUSIVE"}
    assert r.n_laps <= len(table)
