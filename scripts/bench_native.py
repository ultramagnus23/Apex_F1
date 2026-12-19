"""Time the Python reference against the C++ core on the same inputs.

    uv run python scripts/bench_native.py

Uses the committed Austin 2026 fixture for the lap and a synthetic 57-lap race for strategy.
Prints a Markdown table; results depend on the machine.
"""

from __future__ import annotations

import platform
import time
from collections.abc import Callable
from typing import Any

from apex.analysis.stint import Strategy, TyreModel, rank_strategies, safety_car_value
from apex.analysis.strategy_risk import race_time_matrix
from apex.sim import native
from apex.sim.lapsim import sensitivities, simulate
from apex.sim.params import CarParams

CAR = CarParams(p_eff=450.0, k_drag=6.0e-4, c_roll=0.15, mu_g=14.0, mu_k=4.5e-3)
TYRES = TyreModel(
    95.0,
    {"SOFT": 0.0, "MEDIUM": 0.5, "HARD": 1.0},
    {"SOFT": 0.12, "MEDIUM": 0.06, "HARD": 0.03},
    fuel=-0.05,
    out_lap_penalty=1.5,
)


def best_of(fn: Callable[[], Any], repeats: int = 3) -> float:
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


def main() -> None:
    if not native.available():
        raise SystemExit("build the C++ core first: uv run python scripts/build_native.py")
    from pathlib import Path

    from apex.analysis.compare import build_track_model
    from apex.core.laps import classify_laps
    from apex.core.session import load_parquet

    fx = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "openf1_11392"
    data = load_parquet(fx)
    track, _ = build_track_model(data, classify_laps(data))
    s, k = track.grid, track.kappa
    plan = Strategy((("MEDIUM", 27), ("HARD", 30)))
    cases = [
        (f"One lap, Austin ({len(s):,} points)", lambda b: simulate(CAR, s, k, backend=b)),
        ("Trade-off table (5 laps)", lambda b: sensitivities(CAR, s, k, backend=b)),
        (
            "All 1- and 2-stop plans, 57 laps",
            lambda b: rank_strategies(TYRES, 57, 22.0, top=0, backend=b),
        ),
        (
            "Every plan under 10 tyre-model draws, 57 laps",
            lambda b: race_time_matrix([TYRES] * 10, 57, 22.0, backend=b),
        ),
        (
            "Safety-car Monte Carlo, 5,000 races",
            lambda b: safety_car_value(TYRES, plan, 22.0, n_sims=5000, backend=b),
        ),
    ]
    print(
        f"Machine: {platform.processor() or platform.machine()}, Python {platform.python_version()}"
    )
    print("| Job | Python | C++ | Speed-up |\n|---|---|---|---|")
    for name, fn in cases:
        tp = best_of(lambda fn=fn: fn("python"))
        tc = best_of(lambda fn=fn: fn("native"))
        print(f"| {name} | {tp * 1e3:,.1f} ms | {tc * 1e3:,.2f} ms | {tp / tc:,.0f}x |")


if __name__ == "__main__":
    main()
