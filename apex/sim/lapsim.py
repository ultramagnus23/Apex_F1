"""Quasi-steady-state lap simulator driven by reverse-engineered car parameters.

The method engineers use for first-pass lap time sensitivity: the car runs at the
cornering limit through each point of the lap, accelerates out of corners on the power
model and brakes into them on the grip model. Three passes on a distance grid:

1. corner limit ``v_c(s) = sqrt(mu_g / (|kappa| - mu_k))`` (unbounded where aero grip
   alone holds the curve);
2. forward pass: ``a = min(P(v)/v - k v^2 - c, grip(v))`` (power or traction limited);
3. backward pass: ``decel = grip(v) + k v^2 + c`` (braking on tyre grip plus drag).

The lap is closed, so the passes run over two laps and the second is kept.

Everything this module outputs is MODEL OUTPUT. Its value is in *differences*: how much a
change in drag, power or grip is worth in lap time, on this track, for this car. Absolute
lap time is a check on the model (see :func:`validate`), not a prediction.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import numpy.typing as npt

from apex.sim import native
from apex.sim.native import Backend, use_native
from apex.sim.params import CarParams

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class SimResult:
    s: FloatArray
    v: FloatArray  # m/s
    lap_time: float
    v_corner: FloatArray
    limited_by: npt.NDArray[np.str_]  # "corner" | "power" | "traction" | "brake"

    @property
    def v_kmh(self) -> FloatArray:
        out: FloatArray = self.v * 3.6
        return out


def simulate(
    p: CarParams, s: FloatArray, kappa: FloatArray, backend: Backend = "python"
) -> SimResult:
    """Simulate one closed lap. ``backend="native"`` or ``"auto"`` runs the C++ core instead."""
    if use_native(backend):
        return native.simulate(p, s, kappa)
    s = np.asarray(s, dtype=np.float64)
    k = np.abs(np.asarray(kappa, dtype=np.float64))
    n = len(s)
    ds = float(np.median(np.diff(s)))
    v_top = p.v_max
    denom = k - p.mu_k
    v_c = np.where(denom > 0, np.sqrt(p.mu_g / np.maximum(denom, 1e-12)), v_top)
    v_c = np.minimum(v_c, v_top)
    vc2 = np.r_[v_c, v_c]
    m = len(vc2)
    fwd = np.empty(m)
    why_f = np.empty(m, dtype="<U8")
    fwd[0] = vc2[0]
    why_f[0] = "corner"
    for i in range(1, m):
        v = max(fwd[i - 1], 1.0)
        a_pow = p.accel(v)
        a_tr = p.grip(v)
        a = min(a_pow, a_tr)
        nxt = np.sqrt(max(v * v + 2 * a * ds, 1.0))
        if nxt >= vc2[i]:
            fwd[i], why_f[i] = vc2[i], "corner"
        else:
            fwd[i], why_f[i] = nxt, ("power" if a_pow <= a_tr else "traction")
    bwd = np.empty(m)
    bwd[-1] = fwd[-1]
    for i in range(m - 2, -1, -1):
        v = bwd[i + 1]
        dec = p.grip(v) + p.k_drag * v * v + p.c_roll
        bwd[i] = min(fwd[i], np.sqrt(v * v + 2 * dec * ds))
    v_out = bwd[n:]
    why = np.where(bwd[n:] < fwd[n:] - 1e-9, "brake", why_f[n:])
    dt = ds / np.maximum(0.5 * (v_out + np.roll(v_out, -1)), 1e-6)
    return SimResult(s, v_out, float(dt.sum()), v_c, why)


@dataclass(frozen=True)
class Validation:
    sim_lap_time: float
    actual_lap_time: float
    error_s: float
    speed_rmse_kmh: float
    speed_bias_kmh: float


def validate(
    p: CarParams, track: Any, v_actual_kmh: FloatArray, actual_lap_time: float
) -> Validation:
    """Compare a simulated lap with a real one on the same distance grid."""
    res = simulate(p, track.grid, track.kappa)
    diff = res.v_kmh - np.asarray(v_actual_kmh, dtype=np.float64)
    ok = np.isfinite(diff)
    return Validation(
        res.lap_time,
        actual_lap_time,
        res.lap_time - actual_lap_time,
        float(np.sqrt(np.mean(diff[ok] ** 2))),
        float(np.mean(diff[ok])),
    )


def sensitivities(
    p: CarParams, s: FloatArray, kappa: FloatArray, step: float = 0.01, backend: Backend = "python"
) -> dict[str, float]:
    """Lap-time change [s] for a +1% change in each parameter (the engineer's trade-off table)."""
    base = simulate(p, s, kappa, backend).lap_time
    out = {}
    for name in ("p_eff", "k_drag", "mu_g", "mu_k"):
        q = replace(p, **{name: getattr(p, name) * (1 + step)})
        out[name] = simulate(q, s, kappa, backend).lap_time - base
    return out
