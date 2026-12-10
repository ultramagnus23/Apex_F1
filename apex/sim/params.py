"""Car parameters recovered from public telemetry (reverse-engineered, not team data).

Every value is a *per-unit-mass* quantity, because public data has no car mass. Mass only
enters where a caller supplies it as an assumption (for example to print kilowatts).

Longitudinal model on a straight, full throttle, brake off::

    dv/dt = P(v) / v - k_drag * v**2 - c_roll

``P(v)`` is ``p_eff`` up to ``v_taper`` and falls by ``taper_slope`` W/kg for every m/s above
it (never below zero). With the defaults (``v_taper`` infinite) power is constant with speed.
In 2026 cars the electric share of power tapers at high speed, which is what the taper
captures; the fitted taper is MODEL OUTPUT, not the regulation's numbers.

Lateral and braking grip, with aero load growing with speed::

    a_grip(v) = mu_g + mu_k * v**2

``mu_g`` is mechanical grip (m/s^2) and ``mu_k`` the aero share (1/m).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np


@dataclass(frozen=True)
class CarParams:
    p_eff: float  # effective tractive power / mass, W/kg
    k_drag: float  # 0.5 * rho * CdA / mass, 1/m
    c_roll: float  # rolling + grade, m/s^2 (assumed, not fitted)
    mu_g: float  # mechanical grip, m/s^2
    mu_k: float  # aero grip growth, 1/m
    p_eff_ci: tuple[float, float] = (float("nan"), float("nan"))
    k_drag_ci: tuple[float, float] = (float("nan"), float("nan"))
    mu_g_ci: tuple[float, float] = (float("nan"), float("nan"))
    mu_k_ci: tuple[float, float] = (float("nan"), float("nan"))
    provenance: dict[str, Any] = field(default_factory=dict)
    v_taper: float = float("inf")  # m/s where power starts to fall (inf: constant power)
    taper_slope: float = 0.0  # W/kg lost per m/s above v_taper
    v_taper_ci: tuple[float, float] = (float("nan"), float("nan"))
    taper_slope_ci: tuple[float, float] = (float("nan"), float("nan"))

    def power(self, v: float) -> float:
        """Power per unit mass [W/kg] at speed ``v`` [m/s]."""
        if v <= self.v_taper:
            return self.p_eff
        return max(self.p_eff - self.taper_slope * (v - self.v_taper), 0.0)

    def accel(self, v: float) -> float:
        """Full-throttle acceleration [m/s^2] at speed ``v`` [m/s]."""
        return self.power(v) / v - self.k_drag * v * v - self.c_roll

    @property
    def v_max(self) -> float:
        """Top speed [m/s] where power balances drag and rolling loss.

        Bisection, because the taper makes the power curve piecewise. Acceleration falls with
        speed throughout, so the root is unique.
        """
        lo, hi = 1.0, 200.0
        if self.accel(hi) > 0:
            return hi
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if self.accel(mid) > 0:
                lo = mid
            else:
                hi = mid
        return float(0.5 * (lo + hi))

    def grip(self, v: float) -> float:
        return self.mu_g + self.mu_k * v * v

    def cda_m2(self, mass_kg: float, rho: float = 1.2) -> float:
        """Drag area for an *assumed* mass and air density."""
        return 2.0 * self.k_drag * mass_kg / rho

    def power_kw(self, mass_kg: float) -> float:
        """Effective power for an *assumed* mass."""
        return self.p_eff * mass_kg / 1000.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["v_max_kmh"] = self.v_max * 3.6
        d["v_taper_kmh"] = self.v_taper * 3.6 if np.isfinite(self.v_taper) else None
        if not np.isfinite(self.v_taper):
            d["v_taper"] = None
        return d
