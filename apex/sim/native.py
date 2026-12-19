"""Python face of the C++ core (``cpp/``), built by ``scripts/build_native.py``.

The C++ code mirrors the Python reference (:mod:`apex.sim.lapsim`, :mod:`apex.analysis.stint`)
operation for operation and is compiled without fused multiply-add, so its results match the
Python ones to the last bit on the same inputs; ``tests/unit/test_native.py`` holds it to that.
The Python code stays the reference and the default. Choose the C++ path with
``backend="native"`` (fails if the module is not built) or ``backend="auto"`` (falls back).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

import numpy as np

if TYPE_CHECKING:
    from apex.analysis.stint import Strategy, TyreModel
    from apex.sim.lapsim import SimResult
    from apex.sim.params import CarParams

Backend = Literal["python", "native", "auto"]
LIMITS = np.array(["corner", "power", "traction", "brake"])

try:
    from apex.sim import _apex_native as _ext  # type: ignore[attr-defined]
except ImportError:  # not built
    _ext = None


def available() -> bool:
    return _ext is not None


def use_native(backend: Backend) -> bool:
    if backend == "python":
        return False
    if backend == "native" and _ext is None:
        raise RuntimeError(
            "the C++ core is not built; run `uv sync --group native` and "
            "`uv run python scripts/build_native.py`"
        )
    if backend not in ("python", "native", "auto"):
        raise ValueError(f"unknown backend {backend!r}")
    return _ext is not None


def _car(p: CarParams) -> Any:
    assert _ext is not None
    return _ext.CarParams(p.p_eff, p.k_drag, p.c_roll, p.mu_g, p.mu_k, p.v_taper, p.taper_slope)


def simulate(p: CarParams, s: Any, kappa: Any) -> SimResult:
    from apex.sim.lapsim import SimResult

    assert _ext is not None
    s = np.ascontiguousarray(s, dtype=np.float64)
    v, lap_time, v_c, why = _ext.simulate(_car(p), s, np.ascontiguousarray(kappa, dtype=np.float64))
    return SimResult(s, v, float(lap_time), v_c, LIMITS[why])


def _tyres(m: TyreModel) -> tuple[Any, tuple[str, ...]]:
    assert _ext is not None
    comps = m.compounds
    return (
        _ext.TyreModel(
            m.base,
            [m.offset[c] for c in comps],
            [m.deg[c] for c in comps],
            [m.cliff.get(c, 0.0) for c in comps],
            m.fuel,
            m.out_lap_penalty,
        ),
        comps,
    )


def _slow_array(n_laps: int, slow_laps: dict[int, float] | None) -> np.ndarray:
    arr = np.full(n_laps + 1, np.nan)
    for lap, t in (slow_laps or {}).items():
        if 0 <= lap <= n_laps:
            arr[lap] = t
    return arr


def race_time(
    m: TyreModel,
    s: Strategy,
    pit_loss: float,
    start_age: float = 0.0,
    slow_laps: dict[int, float] | None = None,
) -> float:
    assert _ext is not None
    tm, comps = _tyres(m)
    idx = {c: i for i, c in enumerate(comps)}
    plan = [(idx[c.upper()], int(n)) for c, n in s.stints]
    return float(_ext.race_time(tm, plan, pit_loss, start_age, _slow_array(s.n_laps, slow_laps)))


def all_race_times(
    m: TyreModel, n_laps: int, pit_loss: float, max_stops: int, min_stint: int, step: int
) -> tuple[list[Strategy], np.ndarray]:
    """Every legal plan, in the same order as :func:`apex.analysis.stint.enumerate_strategies`."""
    from apex.analysis.stint import Strategy

    assert _ext is not None
    tm, comps = _tyres(m)
    plans, times = _ext.race_times_all(
        tm, n_laps, len(comps), pit_loss, max_stops, min_stint, step, True
    )
    strategies = [Strategy(tuple((comps[c], int(n)) for c, n in p)) for p in plans]
    return strategies, np.asarray(times)


def safety_car_runs(
    m: TyreModel,
    plan: Strategy,
    pit_loss: float,
    hazard: float,
    sc_length: int,
    factor: float,
    lo: int,
    hi: int,
    n_sims: int,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Same draws, same order as the Python loop: ``rng`` ends where the Python run would."""
    assert _ext is not None
    tm, comps = _tyres(m)
    idx = {c: i for i, c in enumerate(comps)}
    (c1, n1), (c2, _) = plan.stints
    n = plan.n_laps
    # Draw the most the races could use, then rewind the generator to the number really used,
    # so a caller that keeps drawing sees the same stream as with the Python backend.
    state = rng.bit_generator.state
    u = rng.random(n_sims * n)
    fixed, flex, used, consumed = _ext.safety_car_runs(
        tm, idx[c1], int(n1), idx[c2], n, pit_loss, hazard, sc_length, factor, lo, hi, n_sims, u
    )
    rng.bit_generator.state = state
    rng.random(int(consumed))
    return np.asarray(fixed), np.asarray(flex), int(used)


def race_times_matrix(
    models: list[TyreModel], n_laps: int, pit_loss: float, max_stops: int, min_stint: int, step: int
) -> tuple[list[Strategy], np.ndarray]:
    """Race time of every legal plan under every model: shape (models, plans)."""
    from apex.analysis.stint import Strategy

    assert _ext is not None
    comps = models[0].compounds
    if any(m.compounds != comps for m in models):
        raise ValueError("every model must cover the same compounds")
    tms = [_tyres(m)[0] for m in models]
    plans = _ext.enumerate_plans(n_laps, len(comps), max_stops, min_stint, step, True)
    times = _ext.race_times_matrix(tms, plans, pit_loss)
    strategies = [Strategy(tuple((comps[c], int(n)) for c, n in p)) for p in plans]
    return strategies, np.asarray(times)
