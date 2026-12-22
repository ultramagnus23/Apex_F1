"""Reverse-engineer a car's performance envelope from public telemetry.

Teams know their car's power, drag and grip. The public sees only speed, throttle, brake,
gear and position at about 4 Hz. This module recovers the parts of the envelope that those
channels can identify, per unit mass, with bootstrap intervals:

* **Power and drag** from full-throttle straights. On a straight with the throttle fully
  open and the brake off, ``dv/dt = p_eff / v - k_drag v^2 - c_roll``. ``c_roll`` (rolling
  resistance and grade) is fixed as an assumption, because with it free the three terms are
  nearly collinear over the speeds a straight covers. The fit is linear in
  ``(p_eff, k_drag)``.
* **Power taper** (optional). 2026 cars lose electric power at high speed, so a constant
  power leaves a banded residual. :func:`fit_power_curve` adds a taper above a fitted speed
  and keeps it only if it predicts held-out laps better than constant power does
  (leave-one-lap-out cross-validation), so the extra two parameters have to earn their place.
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
    "power is constant with speed, or (with the taper model) constant then falling linearly",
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
class PowerCurveFit:
    """Power that is flat up to ``v_taper`` and falls linearly above it.

    ``cv_rmse_constant`` and ``cv_rmse_taper`` are leave-one-lap-out prediction errors
    [m/s^2]; ``prefer_taper`` is true when the taper predicts held-out laps better by at
    least ``CV_MARGIN`` and there are at least ``MIN_LAPS_AUTO_TAPER`` laps.
    """

    p0: float
    taper_slope: float
    k_drag: float
    v_taper: float
    p0_ci: tuple[float, float]
    taper_slope_ci: tuple[float, float]
    k_drag_ci: tuple[float, float]
    v_taper_ci: tuple[float, float]
    cv_rmse_constant: float
    cv_rmse_taper: float
    prefer_taper: bool
    n_samples: int
    n_laps: int
    residual_by_band: dict[str, float] = field(default_factory=dict)

    def power(self, v: np.ndarray) -> np.ndarray:
        out: np.ndarray = np.maximum(
            self.p0 - self.taper_slope * np.maximum(v - self.v_taper, 0.0), 0.0
        )
        return out


CV_MARGIN = 0.01  # m/s^2: a taper must cut held-out error by at least this much
MIN_LAPS_AUTO_TAPER = 5  # with fewer laps, leave-one-lap-out is too noisy to trust
TAPER_GRID_KMH = tuple(range(200, 341, 10))


def _ls_taper(
    v: np.ndarray, a: np.ndarray, c_roll: float, v_t: float
) -> tuple[float, float, float, float]:
    """Least squares for ``(p0, slope, k)`` at a fixed taper speed; returns SSE too.

    A solution that is not physical (power rising with speed, negative drag or negative
    power) falls back to constant power at that taper speed. On a real straight the three
    terms are close to collinear, so without these limits the fit trades drag against
    taper freely and can land on negative drag.
    """
    y = a + c_roll
    x = np.c_[1.0 / v, -np.maximum(v - v_t, 0.0) / v, -(v**2)]
    if np.any(v > v_t):
        sol = np.linalg.lstsq(x, y, rcond=None)[0]
        if sol[0] > 0 and sol[1] >= 0 and sol[2] > 0:
            r = y - x @ sol
            return float(sol[0]), float(sol[1]), float(sol[2]), float(r @ r)
    p, k = _ls_long(v, a, c_roll)
    r = y - (p / v - k * v**2)
    return p, 0.0, k, float(r @ r)


def _best_taper(
    v: np.ndarray, a: np.ndarray, c_roll: float, grid_ms: np.ndarray
) -> tuple[float, float, float, float]:
    best = None
    for vt in grid_ms:
        p, sl, k, sse = _ls_taper(v, a, c_roll, float(vt))
        if best is None or sse < best[4]:
            best = (p, sl, k, float(vt), sse)
    assert best is not None
    return best[0], best[1], best[2], best[3]


def _cv_rmse(laps: list[pd.DataFrame], c_roll: float, grid_ms: np.ndarray | None) -> float:
    """Leave-one-lap-out RMSE of predicted acceleration."""
    err = []
    for i in range(len(laps)):
        tr = [d for j, d in enumerate(laps) if j != i]
        v = np.concatenate([d["v"].to_numpy() for d in tr])
        a = np.concatenate([d["a"].to_numpy() for d in tr])
        tv, ta = laps[i]["v"].to_numpy(), laps[i]["a"].to_numpy()
        if grid_ms is None:
            p, k = _ls_long(v, a, c_roll)
            pred = p / tv - k * tv**2 - c_roll
        else:
            p, sl, k, vt = _best_taper(v, a, c_roll, grid_ms)
            pw = np.maximum(p - sl * np.maximum(tv - vt, 0.0), 0.0)
            pred = pw / tv - k * tv**2 - c_roll
        err.append(ta - pred)
    e = np.concatenate(err)
    return float(np.sqrt(np.mean(e**2)))


def fit_power_curve(
    per_lap: dict[str, pd.DataFrame],
    cfg: LongConfig | None = None,
    taper_grid_kmh: tuple[int, ...] = TAPER_GRID_KMH,
    n_boot: int = 300,
    seed: int = 0,
) -> PowerCurveFit:
    """Fit a flat-then-falling power curve and say whether it beats constant power.

    The taper speed is chosen on a grid by least squares; the bootstrap repeats that choice
    on each resample of whole laps, so the interval on ``v_taper`` includes the choice.
    """
    cfg = cfg or LongConfig()
    laps = [d for d in per_lap.values() if len(d)]
    if len(laps) < 3:
        raise ValueError("need full-throttle samples from at least 3 laps for a power curve")
    grid = np.asarray(taper_grid_kmh, dtype=float) / 3.6
    allv = np.concatenate([d["v"].to_numpy() for d in laps])
    alla = np.concatenate([d["a"].to_numpy() for d in laps])
    p, sl, k, vt = _best_taper(allv, alla, cfg.c_roll, grid)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(laps), len(laps))
        bv = np.concatenate([laps[i]["v"].to_numpy() for i in pick])
        ba = np.concatenate([laps[i]["a"].to_numpy() for i in pick])
        boots.append(_best_taper(bv, ba, cfg.c_roll, grid))
    b = np.asarray(boots)

    def ci(col: int) -> tuple[float, float]:
        return (float(np.percentile(b[:, col], 2.5)), float(np.percentile(b[:, col], 97.5)))

    cv_c = _cv_rmse(laps, cfg.c_roll, None)
    cv_t = _cv_rmse(laps, cfg.c_roll, grid)
    pw = np.maximum(p - sl * np.maximum(allv - vt, 0.0), 0.0)
    resid = alla - (pw / allv - k * allv**2 - cfg.c_roll)
    bands = {}
    kmh = allv * 3.6
    for lo in range(120, 360, 40):
        m = (kmh >= lo) & (kmh < lo + 40)
        if m.sum() >= 10:
            bands[f"{lo}-{lo + 40}"] = float(np.mean(resid[m]))
    return PowerCurveFit(
        p,
        sl,
        k,
        vt,
        ci(0),
        ci(1),
        ci(2),
        ci(3),
        cv_c,
        cv_t,
        bool(sl > 0 and cv_c - cv_t >= CV_MARGIN and len(laps) >= MIN_LAPS_AUTO_TAPER),
        len(allv),
        len(laps),
        bands,
    )


@dataclass(frozen=True)
class CoastConfig:
    """Lift-off samples: throttle closed, brake off, same gear, fast enough that drag dominates."""

    throttle_max: float = 2.0
    speed_min_kmh: float = 140.0
    window_s: float = 0.5
    min_samples: int = 4
    c_roll: float = 0.15
    min_total_samples: int = 40
    min_laps: int = 5


def coast_samples(tel: LapTelemetry, cfg: CoastConfig | None = None) -> pd.DataFrame:
    """Local deceleration while coasting: throttle closed, brake off, no gear change in window.

    ``dv/dt = -k_drag v^2 - c_roll - d`` where ``d`` is engine braking plus energy harvest,
    which public data cannot separate from drag. Drag read from these samples is therefore an
    upper bound on the true drag.
    """
    cfg = cfg or CoastConfig()
    c = tel.car.sort_values("t")
    c = c[(c["t"] >= 0) & (c["t"] <= tel.lap.lap_duration)]
    t = c["t"].to_numpy(float)
    v = c["speed"].to_numpy(float) / 3.6
    th = c["throttle"].to_numpy(float)
    br = c["brake"].to_numpy(float)
    g = c["gear"].to_numpy(float)
    ok = (th <= cfg.throttle_max) & (br == 0)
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


def _ls_coast(v: np.ndarray, a: np.ndarray, c_roll: float) -> float:
    x = v**2
    return float(-(x @ (a + c_roll)) / (x @ x))


def _ls_coast_offset(v: np.ndarray, a: np.ndarray) -> tuple[float, float]:
    """Fit ``a = -(k v^2 + d)`` with a free constant ``d`` (engine braking, harvest, rolling)."""
    x = np.c_[v**2, np.ones_like(v)]
    sol = np.linalg.lstsq(x, -a, rcond=None)[0]
    return float(sol[0]), float(sol[1])


@dataclass(frozen=True)
class CoastFit:
    """Drag per unit mass from coasting. ``k_drag`` is an upper bound (see coast_samples)."""

    k_drag: float
    k_drag_ci: tuple[float, float]
    n_samples: int
    n_laps: int
    mean_speed_kmh: float
    speed_range_kmh: tuple[float, float]
    residual_by_band: dict[str, float] = field(default_factory=dict)
    k_drag_free: float = float("nan")  # drag when a constant decel offset is also fitted
    k_drag_free_ci: tuple[float, float] = (float("nan"), float("nan"))
    decel_offset: float = float("nan")  # fitted constant deceleration d [m/s^2]

    def cda_m2(self, mass_kg: float, rho: float = 1.2) -> float:
        return 2.0 * self.k_drag * mass_kg / rho

    def cda_free_m2(self, mass_kg: float, rho: float = 1.2) -> float:
        return 2.0 * self.k_drag_free * mass_kg / rho


def fit_coast_drag(
    per_lap: dict[str, pd.DataFrame],
    cfg: CoastConfig | None = None,
    n_boot: int = 500,
    seed: int = 0,
) -> CoastFit:
    """Fit ``k_drag`` from coasting samples; the bootstrap resamples whole laps.

    Raises ``ValueError`` when there are too few samples or laps for an interval to mean
    anything (see ``CoastConfig.min_total_samples`` and ``min_laps``).
    """
    cfg = cfg or CoastConfig()
    laps = [d for d in per_lap.values() if len(d)]
    n = sum(len(d) for d in laps)
    if len(laps) < cfg.min_laps or n < cfg.min_total_samples:
        raise ValueError(
            f"need at least {cfg.min_total_samples} coasting samples from {cfg.min_laps} laps, "
            f"have {n} from {len(laps)}"
        )
    allv = np.concatenate([d["v"].to_numpy() for d in laps])
    alla = np.concatenate([d["a"].to_numpy() for d in laps])
    k = _ls_coast(allv, alla, cfg.c_roll)
    rng = np.random.default_rng(seed)
    kf, d = _ls_coast_offset(allv, alla)
    boots = []
    boots_free = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(laps), len(laps))
        bv = np.concatenate([laps[i]["v"].to_numpy() for i in pick])
        ba = np.concatenate([laps[i]["a"].to_numpy() for i in pick])
        boots.append(_ls_coast(bv, ba, cfg.c_roll))
        boots_free.append(_ls_coast_offset(bv, ba)[0])
    lo, hi = np.percentile(boots, [2.5, 97.5])
    flo, fhi = np.percentile(boots_free, [2.5, 97.5])
    resid = alla - (-k * allv**2 - cfg.c_roll)
    kmh = allv * 3.6
    bands = {}
    for b0 in range(140, 360, 40):
        m = (kmh >= b0) & (kmh < b0 + 40)
        if m.sum() >= 10:
            bands[f"{b0}-{b0 + 40}"] = float(np.mean(resid[m]))
    return CoastFit(
        k_drag=k,
        k_drag_ci=(float(lo), float(hi)),
        n_samples=n,
        n_laps=len(laps),
        mean_speed_kmh=float(np.mean(kmh)),
        speed_range_kmh=(float(kmh.min()), float(kmh.max())),
        residual_by_band=bands,
        k_drag_free=kf,
        k_drag_free_ci=(float(flo), float(fhi)),
        decel_offset=d,
    )


MAX_PLAUSIBLE_LATERAL_G = 5.5  # ASSUMED ceiling for an F1 car; above it, suspect the data


def grip_warning(points: pd.DataFrame, limit_g: float = MAX_PLAUSIBLE_LATERAL_G) -> str:
    """Message naming corners whose implied lateral g is not believable, or ``""``."""
    g = points["a_lat"] / 9.81
    bad = points[g > limit_g]
    if bad.empty:
        return ""
    names = ", ".join(
        f"{c} {a / 9.81:.1f} g" for c, a in zip(bad["corner"], bad["a_lat"], strict=True)
    )
    return (
        f"Grip fit is not trustworthy: {names} exceeds {limit_g} g. The aero grip term, braking "
        "and the simulated lap time are all affected."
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
    apex_window_m: float | None = None,
) -> pd.DataFrame:
    """Apex speed and lateral acceleration at each braking corner on a distance grid.

    By default the corner's minimum speed is paired with the largest curvature anywhere in
    its segment, which can be tens of metres away and overstates lateral g.
    ``apex_window_m`` restricts the curvature search to that distance either side of the
    speed minimum. It exists for sensitivity runs: the lap-time error moves by seconds with
    it, so no value is established (see ``docs/CAR_MODEL.md``).
    """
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
        near = idx if apex_window_m is None else idx[np.abs(s[idx] - s[i]) <= apex_window_m]
        kk = float(np.max(np.abs(kappa[near])))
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
    power_curve: PowerCurveFit | None = None
    coast: CoastFit | None = None
    coast_note: str = ""
    assumptions: tuple[str, ...] = ASSUMPTIONS
    confounders: tuple[str, ...] = CONFOUNDERS


def reverse_engineer(
    track: Any,
    tels: dict[str, LapTelemetry],
    driver_number: int | None = None,
    cfg: LongConfig | None = None,
    n_boot: int = 500,
    seed: int = 0,
    power_model: str = "auto",
) -> CarModel:
    """Car parameters for one driver (their car) or the whole field (``driver_number=None``).

    ``track`` is a :class:`apex.analysis.compare.TrackModel`; ``tels`` its flying laps.
    Grip comes from the driver's fastest lap aligned to the track line, or from the field's
    median speed when no driver is given.

    ``power_model``: ``"constant"`` keeps power flat; ``"taper"`` always uses the fitted
    taper; ``"auto"`` uses it only when it predicts held-out laps better (see
    :func:`fit_power_curve`).
    """
    if power_model not in ("auto", "constant", "taper"):
        raise ValueError(f"power_model must be auto, constant or taper, not {power_model!r}")
    cfg = cfg or LongConfig()
    keys = [k for k in tels if driver_number is None or tels[k].lap.driver_number == driver_number]
    if not keys:
        raise ValueError(f"no flying laps for driver {driver_number}")
    per_lap = {k: straight_samples(tels[k], cfg) for k in keys}
    long = fit_longitudinal(per_lap, cfg, n_boot, seed)
    curve = None
    if power_model != "constant" and sum(1 for d in per_lap.values() if len(d)) >= 3:
        curve = fit_power_curve(per_lap, cfg, n_boot=min(n_boot, 300), seed=seed)
    use_taper = curve is not None and (
        power_model == "taper" or (power_model == "auto" and curve.prefer_taper)
    )
    if driver_number is None:
        v_kmh = track.v_ref_kmh
    else:
        best = min(keys, key=lambda k: tels[k].lap.lap_duration)
        v_kmh = align_lap(tels[best], track.line).channel("speed", track.grid)
    pts = corner_points(track.grid, v_kmh, track.kappa, track.corners)
    grip = fit_grip(pts, n_boot, seed)
    prov = {
        "driver_number": driver_number,
        "laps": keys,
        "n_straight_samples": long.n_samples,
        "n_corners": len(pts),
        "power_model": "taper" if use_taper else "constant",
        "tag": "MODEL OUTPUT",
    }
    if use_taper:
        assert curve is not None
        params = CarParams(
            p_eff=curve.p0,
            k_drag=curve.k_drag,
            c_roll=cfg.c_roll,
            mu_g=grip.mu_g,
            mu_k=grip.mu_k,
            p_eff_ci=curve.p0_ci,
            k_drag_ci=curve.k_drag_ci,
            mu_g_ci=grip.mu_g_ci,
            mu_k_ci=grip.mu_k_ci,
            provenance=prov,
            v_taper=curve.v_taper,
            taper_slope=curve.taper_slope,
            v_taper_ci=curve.v_taper_ci,
            taper_slope_ci=curve.taper_slope_ci,
        )
    else:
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
            provenance=prov,
        )
    coast: CoastFit | None = None
    coast_note = ""
    try:
        per_coast = {k: coast_samples(tels[k]) for k in keys}
        coast = fit_coast_drag(per_coast, n_boot=n_boot, seed=seed)
    except ValueError as exc:
        coast_note = str(exc)
    return CarModel(driver_number, params, long, grip, curve, coast, coast_note)
