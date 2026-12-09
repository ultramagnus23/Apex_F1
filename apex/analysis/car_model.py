"""Reverse-engineer a car's performance envelope from public telemetry.

Teams know their car's power, drag and grip. The public sees only speed, throttle, brake,
gear and position at about 4 Hz. This module recovers the parts of the envelope that those
channels can identify, per unit mass, with bootstrap intervals:

* **Power and drag** from full-throttle straights. On a straight with the throttle fully
  open and the brake off, ``dv/dt = p_eff / v - k_drag v^2 - c_roll``. ``c_roll`` (rolling
  resistance and grade) is fixed as an assumption, because with it free the three terms are
  nearly collinear over the speeds a straight covers. The fit is linear in
  ``(p_eff, k_drag)``.
* **Grip** from corner apexes. At the apex of a braking corner the car is at its lateral
  limit, so ``v^2 |kappa| = mu_g + mu_k v^2``: slow corners pin mechanical grip, fast corners
  pin the aero share.

Tags. The fitted numbers are MODEL OUTPUT: they are what a two-term power model and a
two-term grip model need to reproduce the traces, not measured car properties. The
residual by speed band is OBSERVED and is the useful diagnostic: a constant-power model
that over-predicts acceleration at high speed is the same shape the ERS study
(:mod:`apex.analysis.ers`) looks for, seen from another angle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from apex.core.align import align_lap
from apex.core.telemetry import LapTelemetry
from apex.sim.params import CarParams

ASSUMPTIONS = (
    "c_roll fixed at 0.15 m/s^2 (rolling resistance on a flat road); grade is not modelled",
    "power is treated as constant with speed; in 2026 cars it is not (deployment tapers)",
    "grip is the same in every direction (no friction circle), and equal in braking and cornering",
    "apex speed of a braking corner is assumed to be at the lateral grip limit",
    "curvature comes from a smoothed reference line, so tight corners read slightly too open",
)

CONFOUNDERS = (
    "slipstream from a car ahead lowers drag on some straights",
    "wind and air density are unknown",
    "DRS or active-aero state changes drag mid-straight",
    "road gradient (uphill reads as less power)",
)


@dataclass(frozen=True)
class LongConfig:
    throttle_min: float = 99.0
    speed_min_kmh: float = 120.0
    window_s: float = 0.5
    min_samples: int = 4
    c_roll: float = 0.15


def straight_samples(tel: LapTelemetry, cfg: LongConfig | None = None) -> pd.DataFrame:
    """Local acceleration at full-throttle, brake-off samples with no gear change in window."""
    cfg = cfg or LongConfig()
    c = tel.car.sort_values("t")
    c = c[(c["t"] >= 0) & (c["t"] <= tel.lap.lap_duration)]
    t = c["t"].to_numpy(float)
    v = c["speed"].to_numpy(float) / 3.6
    th = c["throttle"].to_numpy(float)
    br = c["brake"].to_numpy(float)
    g = c["gear"].to_numpy(float)
    ok = (th >= cfg.throttle_min) & (th < 104) & (br == 0)
    rows = []
    for i in range(len(t)):
        if not ok[i] or v[i] < cfg.speed_min_kmh / 3.6:
            continue
        m = np.abs(t - t[i]) <= cfg.window_s
        if m.sum() < cfg.min_samples or not ok[m].all() or np.ptp(g[m]) > 0:
            continue
        tt = t[m] - t[i]
        slope = float(np.polyfit(tt, v[m], 1)[0])
        rows.append((v[i], slope))
    return pd.DataFrame(rows, columns=["v", "a"])


def _ls_long(v: np.ndarray, a: np.ndarray, c_roll: float) -> tuple[float, float]:
    x = np.c_[1.0 / v, -(v**2)]
    sol = np.linalg.lstsq(x, a + c_roll, rcond=None)[0]
    return float(sol[0]), float(sol[1])


def _ls_grip(v: np.ndarray, alat: np.ndarray) -> tuple[float, float]:
    x = np.c_[np.ones_like(v), v**2]
    sol = np.linalg.lstsq(x, alat, rcond=None)[0]
    return float(sol[0]), float(sol[1])


@dataclass(frozen=True)
class LongFit:
    p_eff: float
    k_drag: float
    p_eff_ci: tuple[float, float]
    k_drag_ci: tuple[float, float]
    n_samples: int
    n_laps: int
    residual_by_band: dict[str, float] = field(default_factory=dict)


def fit_longitudinal(
    per_lap: dict[str, pd.DataFrame],
    cfg: LongConfig | None = None,
    n_boot: int = 500,
    seed: int = 0,
) -> LongFit:
    """Fit ``(p_eff, k_drag)``; bootstrap resamples whole laps (samples within a lap correlate)."""
    cfg = cfg or LongConfig()
    laps = [d for d in per_lap.values() if len(d)]
    if len(laps) < 2:
        raise ValueError("need full-throttle samples from at least 2 laps")
    allv = np.concatenate([d["v"].to_numpy() for d in laps])
    alla = np.concatenate([d["a"].to_numpy() for d in laps])
    p, k = _ls_long(allv, alla, cfg.c_roll)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(laps), len(laps))
        bv = np.concatenate([laps[i]["v"].to_numpy() for i in pick])
        ba = np.concatenate([laps[i]["a"].to_numpy() for i in pick])
        boots.append(_ls_long(bv, ba, cfg.c_roll))
    b = np.asarray(boots)
    pred = p / allv - k * allv**2 - cfg.c_roll
    resid = alla - pred
    bands = {}
    kmh = allv * 3.6
    for lo in range(120, 360, 40):
        m = (kmh >= lo) & (kmh < lo + 40)
        if m.sum() >= 10:
            bands[f"{lo}-{lo + 40}"] = float(np.mean(resid[m]))
    return LongFit(
        p,
        k,
        (float(np.percentile(b[:, 0], 2.5)), float(np.percentile(b[:, 0], 97.5))),
        (float(np.percentile(b[:, 1], 2.5)), float(np.percentile(b[:, 1], 97.5))),
        len(allv),
        len(laps),
        bands,
    )


@dataclass(frozen=True)
class GripFit:
    mu_g: float
    mu_k: float
    mu_g_ci: tuple[float, float]
    mu_k_ci: tuple[float, float]
    points: pd.DataFrame  # corner, v [m/s], a_lat [m/s^2]


def corner_points(
    s: np.ndarray,
    v_kmh: np.ndarray,
    kappa: np.ndarray,
    corners: list[Any],
) -> pd.DataFrame:
    """Apex speed and lateral acceleration at each braking corner on a distance grid."""
    rows = []
    for c in corners:
        if c.kind != "braking":
            continue
        lo, hi = c.s_start, c.s_end
        m = (s >= lo) & (s <= hi) if lo <= hi else (s >= lo) | (s <= hi)
        if not m.any():
            continue
        idx = np.flatnonzero(m)
        i = idx[int(np.argmin(v_kmh[idx]))]
        kk = float(np.max(np.abs(kappa[idx])))
        vv = float(v_kmh[i]) / 3.6
        rows.append((c.label, vv, vv * vv * kk))
    return pd.DataFrame(rows, columns=["corner", "v", "a_lat"])


def fit_grip(points: pd.DataFrame, n_boot: int = 500, seed: int = 0) -> GripFit:
    if len(points) < 3:
        raise ValueError("need at least 3 braking corners to fit grip")
    v = points["v"].to_numpy()
    a = points["a_lat"].to_numpy()
    g, k = _ls_grip(v, a)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(v), len(v))
        if np.ptp(v[pick]) < 1.0:
            continue
        boots.append(_ls_grip(v[pick], a[pick]))
    b = np.asarray(boots)
    return GripFit(
        g,
        k,
        (float(np.percentile(b[:, 0], 2.5)), float(np.percentile(b[:, 0], 97.5))),
        (float(np.percentile(b[:, 1], 2.5)), float(np.percentile(b[:, 1], 97.5))),
        points,
    )


@dataclass(frozen=True)
class CarModel:
    driver_number: int | None
    params: CarParams
    long: LongFit
    grip: GripFit
    assumptions: tuple[str, ...] = ASSUMPTIONS
    confounders: tuple[str, ...] = CONFOUNDERS


def reverse_engineer(
    track: Any,
    tels: dict[str, LapTelemetry],
    driver_number: int | None = None,
    cfg: LongConfig | None = None,
    n_boot: int = 500,
    seed: int = 0,
) -> CarModel:
    """Car parameters for one driver (their car) or the whole field (``driver_number=None``).

    ``track`` is a :class:`apex.analysis.compare.TrackModel`; ``tels`` its flying laps.
    Grip comes from the driver's fastest lap aligned to the track line, or from the field's
    median speed when no driver is given.
    """
    cfg = cfg or LongConfig()
    keys = [k for k in tels if driver_number is None or tels[k].lap.driver_number == driver_number]
    if not keys:
        raise ValueError(f"no flying laps for driver {driver_number}")
    per_lap = {k: straight_samples(tels[k], cfg) for k in keys}
    long = fit_longitudinal(per_lap, cfg, n_boot, seed)
    if driver_number is None:
        v_kmh = track.v_ref_kmh
    else:
        best = min(keys, key=lambda k: tels[k].lap.lap_duration)
        v_kmh = align_lap(tels[best], track.line).channel("speed", track.grid)
    pts = corner_points(track.grid, v_kmh, track.kappa, track.corners)
    grip = fit_grip(pts, n_boot, seed)
    params = CarParams(
        p_eff=long.p_eff,
        k_drag=long.k_drag,
        c_roll=cfg.c_roll,
        mu_g=grip.mu_g,
        mu_k=grip.mu_k,
        p_eff_ci=long.p_eff_ci,
        k_drag_ci=long.k_drag_ci,
        mu_g_ci=grip.mu_g_ci,
        mu_k_ci=grip.mu_k_ci,
        provenance={
            "driver_number": driver_number,
            "laps": keys,
            "n_straight_samples": long.n_samples,
            "n_corners": len(pts),
            "tag": "MODEL OUTPUT",
        },
    )
    return CarModel(driver_number, params, long, grip)
