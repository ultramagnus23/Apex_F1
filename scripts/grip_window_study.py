"""How much does the simulated lap depend on how corner curvature is paired with apex speed?

Usage: uv run python scripts/grip_window_study.py          (needs the sessions cached)
Refits only the grip terms for several ``apex_window_m`` values and reruns the lap simulator.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from apex.analysis.car_model import corner_points, fit_grip, reverse_engineer
from apex.analysis.compare import build_track_model
from apex.core.laps import classify_laps
from apex.core.session import find_session_key, load_openf1
from apex.sim.lapsim import simulate

CACHE = Path("cache/openf1")
WINDOWS = (None, 50.0, 30.0, 15.0)


def main() -> None:
    print(
        "session      "
        + "".join(f"{('segment' if w is None else f'{w:.0f} m'):>10}" for w in WINDOWS)
    )
    for sess in ("R", "Q"):
        for ev in ("Melbourne", "Austin", "Monza"):
            data = load_openf1(find_session_key(2026, ev, sess, CACHE), CACHE)
            track, tels = build_track_model(data, classify_laps(data))
            params = reverse_engineer(track, tels, n_boot=100).params
            real = min(t.lap.lap_duration for t in tels.values())
            errors = []
            for w in WINDOWS:
                grip = fit_grip(
                    corner_points(track.grid, track.v_ref_kmh, track.kappa, track.corners, w),
                    n_boot=20,
                )
                p = replace(params, mu_g=grip.mu_g, mu_k=grip.mu_k)
                errors.append(simulate(p, track.grid, track.kappa).lap_time - real)
            print(f"{ev + ' ' + sess:<13}" + "".join(f"{e:>+10.2f}" for e in errors))


if __name__ == "__main__":
    main()
