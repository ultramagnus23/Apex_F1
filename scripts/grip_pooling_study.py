"""Does pooling more laps, or changing the curvature window, make corner grip physical?

For each 2026 session (Melbourne, Austin, Monza; race and qualifying, from the local
OpenF1 cache) this refits grip only, holding power and drag at the default fit, and
prints corner count, peak corner load, fitted grip, the median offset between the
curvature peak and the speed minimum, and the simulated minus real lap time.

    uv run python scripts/grip_pooling_study.py
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np

from apex.analysis.car_model import corner_points, fit_grip, reverse_engineer
from apex.analysis.compare import build_track_model
from apex.core.laps import classify_laps
from apex.core.session import find_session_key, load_openf1
from apex.core.track import CornerConfig
from apex.sim.lapsim import simulate

CACHE = Path("cache/openf1")
VARIANTS = [(10, 60.0), (40, 60.0), (10_000, 60.0), (10_000, 30.0), (10_000, 90.0)]


def main() -> None:
    for session in "RQ":
        for event in ("Melbourne", "Austin", "Monza"):
            key = find_session_key(2026, event, session, CACHE, offline=True)
            data = load_openf1(key, CACHE, offline=True)
            classified = classify_laps(data)
            base = None
            for n_laps, window in VARIANTS:
                track, tels = build_track_model(
                    data,
                    classified,
                    n_ref_laps=n_laps,
                    corner_cfg=CornerConfig(curvature_window_m=window),
                )
                if base is None:
                    base = reverse_engineer(track, tels, n_boot=50).params
                pts = corner_points(track.grid, track.v_ref_kmh, track.kappa, track.corners)
                fit = fit_grip(pts, 20)
                sim = simulate(replace(base, mu_g=fit.mu_g, mu_k=fit.mu_k), track.grid, track.kappa)
                offsets = []
                for c in track.corners:
                    if c.kind != "braking":
                        continue
                    idx = np.flatnonzero((track.grid >= c.s_start) & (track.grid <= c.s_end))
                    s = track.grid[idx]
                    k_peak = s[np.argmax(np.abs(track.kappa[idx]))]
                    v_min = s[np.argmin(track.v_ref_kmh[idx])]
                    offsets.append(k_peak - v_min)
                real = min(t.lap.lap_duration for t in tels.values())
                print(
                    f"{event} {session} laps={min(n_laps, len(tels))} window={window:.0f}: "
                    f"corners {len(pts)} max {pts.a_lat.max() / 9.81:.1f} g "
                    f"mu_g {fit.mu_g / 9.81:.2f} mu_k {fit.mu_k:.4f} "
                    f"offset {np.median(offsets):+.0f} m error {sim.lap_time - real:+.2f} s",
                    flush=True,
                )


if __name__ == "__main__":
    main()
