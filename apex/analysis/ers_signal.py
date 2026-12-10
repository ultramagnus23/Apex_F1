"""Second signal for the ERS-clipping hypothesis: do clipping laps show lower trap speeds?

The clipping detector (:mod:`apex.analysis.ers`) reports an OBSERVED feature of the speed
trace: deceleration at full throttle with the brake off. Reading it as electrical
deployment ending is a HYPOTHESIS. This module tests that hypothesis against a signal
the detector never sees: the official speed-trap and intermediate speeds that come with
every lap (``st_speed``, ``i1_speed``, ``i2_speed``).

If clipping costs top speed, then **within the same driver and session**, laps with more
clipping should carry lower trap speeds. Comparing across drivers would mix car and
engine differences into the answer, so every lap is compared with its own driver's other
laps in the same session (values are demeaned within each ``(session, driver)`` group).

Outputs, with the tag each one carries:

* ``slope_kmh_per_s`` (OBSERVED): change in trap speed per second of clipping, within
  driver, from least squares on the demeaned values.
* ``spearman_rho`` (OBSERVED): rank correlation of the demeaned values.
* ``p_value`` (OBSERVED): one-sided permutation test, clipping shuffled *within* each
  ``(session, driver)`` group, for the direction the hypothesis predicts (negative).
* ``slope_ci`` (OBSERVED): 95% bootstrap interval, resampling ``(session, driver)``
  groups.
* ``verdict``: ``SUPPORTS`` (negative and significant), ``CONTRADICTS`` (positive and
  significant the other way), ``INCONCLUSIVE`` otherwise. Even ``SUPPORTS`` leaves the
  cause a HYPOTHESIS: the confounders in :data:`SIGNAL_CONFOUNDERS` travel with it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

import numpy as np
import pandas as pd

SPEED_SIGNALS = ("st_speed", "i1_speed", "i2_speed")

SIGNAL_CONFOUNDERS = (
    "slipstream: a tow raises trap speed and can also change where the car runs out of energy",
    "track evolution between runs (grip, rubber, temperature)",
    "engine or deployment mode chosen per run (qualifying runs differ on purpose)",
    "wind changes between runs",
    "the speed-trap position is not published, so clipping after the trap cannot lower it",
)

Verdict = Literal["SUPPORTS", "CONTRADICTS", "INCONCLUSIVE"]


@dataclass(frozen=True)
class SignalResult:
    signal: str
    exposure: str
    n_laps: int
    n_groups: int
    slope_kmh_per_s: float
    slope_ci: tuple[float, float]
    spearman_rho: float
    p_value: float  # one-sided, H1: slope < 0
    p_value_positive: float  # one-sided, H1: slope > 0
    verdict: Verdict
    tag: str = (
        "OBSERVED: the association. HYPOTHESIS: that clipping is electrical deployment ending."
    )

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["slope_ci"] = list(self.slope_ci)
        return d


def join_speeds(clip_laps: pd.DataFrame, laps: pd.DataFrame) -> pd.DataFrame:
    """Attach the official lap speeds to per-lap clipping results.

    ``clip_laps`` needs ``driver_number``, ``lap_number`` and the exposure columns (for
    example ``clip_s`` and ``events``); ``laps`` is the session's lap table. A
    ``session_key`` column on both is used when present.
    """
    keys = ["driver_number", "lap_number"]
    if "session_key" in clip_laps.columns and "session_key" in laps.columns:
        keys = ["session_key", *keys]
    cols = keys + [c for c in SPEED_SIGNALS if c in laps.columns]
    speeds = laps[cols].drop_duplicates(keys)
    return clip_laps.merge(speeds, on=keys, how="left", validate="many_to_one")


def _prepare(df: pd.DataFrame, signal: str, exposure: str) -> pd.DataFrame:
    group_cols = ["driver_number"]
    if "session_key" in df.columns:
        group_cols = ["session_key", "driver_number"]
    d = df[[*group_cols, signal, exposure]].dropna().copy()
    d[signal] = d[signal].astype(float)
    d[exposure] = d[exposure].astype(float)
    # Speed traps report 0 or missing when the timing loop fails; never a real speed.
    d = d[d[signal] > 0]
    d["group"] = d[group_cols].astype(str).agg("|".join, axis=1)
    sizes = d.groupby("group")[exposure].transform("size")
    spread = d.groupby("group")[exposure].transform(lambda s: s.max() - s.min())
    d = d[(sizes >= 2) & (spread > 0)].copy()
    d["x"] = d[exposure] - d.groupby("group")[exposure].transform("mean")
    d["y"] = d[signal] - d.groupby("group")[signal].transform("mean")
    return d.reset_index(drop=True)


def _slope(x: np.ndarray, y: np.ndarray) -> float:
    sxx = float(np.dot(x, x))
    return float(np.dot(x, y) / sxx) if sxx > 0 else float("nan")


def _shuffle_within(x: np.ndarray, groups: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    out = x.copy()
    for idx in _group_index(groups):
        out[idx] = x[rng.permutation(idx)]
    return out


def _group_index(groups: np.ndarray) -> list[np.ndarray]:
    _, inv = np.unique(groups, return_inverse=True)
    return [np.flatnonzero(inv == k) for k in range(inv.max() + 1)] if len(inv) else []


def within_driver_association(
    df: pd.DataFrame,
    signal: str = "st_speed",
    exposure: str = "clip_s",
    *,
    n_perm: int = 4000,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 0,
) -> SignalResult:
    """Test whether more clipping goes with lower ``signal`` within driver and session."""
    from scipy import stats

    if signal not in df.columns:
        raise KeyError(f"{signal!r} not in the lap table")
    d = _prepare(df, signal, exposure)
    groups = d["group"].to_numpy()
    n_groups = len(np.unique(groups))
    if len(d) < 4 or n_groups < 2:
        nan = float("nan")
        return SignalResult(
            signal, exposure, len(d), n_groups, nan, (nan, nan), nan, nan, nan, "INCONCLUSIVE"
        )
    x, y = d["x"].to_numpy(), d["y"].to_numpy()
    slope = _slope(x, y)
    rho = float(stats.spearmanr(x, y).statistic)

    rng = np.random.default_rng(seed)
    perm = np.array([_slope(_shuffle_within(x, groups, rng), y) for _ in range(n_perm)])
    p_neg = float((1 + np.sum(perm <= slope)) / (n_perm + 1))
    p_pos = float((1 + np.sum(perm >= slope)) / (n_perm + 1))

    index = _group_index(groups)
    boots = []
    for _ in range(n_boot):
        pick = np.concatenate([index[k] for k in rng.integers(0, len(index), len(index))])
        boots.append(_slope(x[pick], y[pick]))
    b = np.asarray(boots)
    b = b[np.isfinite(b)]
    ci = (
        (float(np.quantile(b, 0.025)), float(np.quantile(b, 0.975)))
        if len(b)
        else (
            float("nan"),
            float("nan"),
        )
    )

    verdict: Verdict = "INCONCLUSIVE"
    if slope < 0 and p_neg < alpha:
        verdict = "SUPPORTS"
    elif slope > 0 and p_pos < alpha:
        verdict = "CONTRADICTS"
    return SignalResult(signal, exposure, len(d), n_groups, slope, ci, rho, p_neg, p_pos, verdict)


def all_signals(df: pd.DataFrame, exposure: str = "clip_s", **kwargs: object) -> list[SignalResult]:
    """Run :func:`within_driver_association` for every speed signal present."""
    return [
        within_driver_association(df, s, exposure, **kwargs)  # type: ignore[arg-type]
        for s in SPEED_SIGNALS
        if s in df.columns
    ]
