"""Car parameters recovered from public telemetry (reverse-engineered, not team data).

Every value is a *per-unit-mass* quantity, because public data has no car mass. Mass only
enters where a caller supplies it as an assumption (for example to print kilowatts).

Longitudinal model on a straight, full throttle, brake off::

    dv/dt = p_eff / v - k_drag * v**2 - c_roll

Lateral and braking grip, with aero load growing with speed::

    a_grip(v) = mu_g + mu_k * v**2

``mu_g`` is mechanical grip (m/s^2) and ``mu_k`` the aero share (1/m).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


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

    @property
    def v_max(self) -> float:
        """Top speed [m/s] where power balances drag and rolling loss (Newton solve)."""
        v = (self.p_eff / max(self.k_drag, 1e-9)) ** (1 / 3)
        for _ in range(30):
            f = self.p_eff / v - self.k_drag * v * v - self.c_roll
            df = -self.p_eff / (v * v) - 2 * self.k_drag * v
            v -= f / df
        return float(v)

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
        return d
