"""Race strategy: tyre degradation from race laps, pit windows, undercut and safety cars.

The strategy engineer's core questions, answered from a fitted lap-time model:

* **How fast does each compound fall away?** :func:`fit_tyre_model` fits clean race laps::

      lap_time = driver_d + offset_c + deg_c * age + cliff_c * age^2 + fuel * lap_number

  ``driver_d`` absorbs car and driver pace. ``fuel`` absorbs fuel burn and track evolution
  together, because lap times alone cannot separate them. The bootstrap resamples whole
  stints, because laps within a stint share conditions.
* **When should a car stop?** :func:`rank_strategies` enumerates one- and two-stop plans that
  use at least two dry compounds, and :func:`pit_window` returns the laps on which the first
  stop can fall while staying within a tolerance of the best plan.
* **Does the undercut work?** :func:`undercut` compares the car that stops first (out-lap on
  new tyres) with a rival that stays out on old tyres.
* **What is a safety car worth?** :func:`safety_car_value` runs Monte Carlo races with a
  per-lap safety-car hazard and compares a fixed plan with one that stops under the safety
  car when it falls inside the window.

Everything here is MODEL OUTPUT. Pit loss, out-lap penalty and safety-car hazard are inputs
(ASSUMED unless the user supplies measured values); only the tyre model is fitted.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pandas as pd

from apex.sim import native
from apex.sim.native import Backend, use_native

DRY = ("SOFT", "MEDIUM", "HARD")
SC_PIT_FACTOR = 0.5  # a stop under a safety car costs about half, because the field is slow


@dataclass(frozen=True)
class TyreModel:
    """Lap time [s] of a typical car.

    ``base + offset[c] + deg[c]*age + cliff[c]*age^2 + fuel*lap``
    """

    base: float
    offset: dict[str, float]
    deg: dict[str, float]
    cliff: dict[str, float] = field(default_factory=dict)
    fuel: float = 0.0
    out_lap_penalty: float = 1.0
    deg_ci: dict[str, tuple[float, float]] = field(default_factory=dict)
    n_laps: int = 0
    n_stints: int = 0

    @property
    def compounds(self) -> tuple[str, ...]:
        return tuple(c for c in DRY if c in self.deg)

    def lap_time(self, compound: str, age: float, lap: int) -> float:
        c = compound.upper()
        return (
            self.base
            + self.offset[c]
            + self.deg[c] * age
            + self.cliff.get(c, 0.0) * age * age
            + self.fuel * lap
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "base": self.base,
            "offset": dict(self.offset),
            "deg": dict(self.deg),
            "cliff": dict(self.cliff),
            "fuel": self.fuel,
            "out_lap_penalty": self.out_lap_penalty,
            "deg_ci": {k: list(v) for k, v in self.deg_ci.items()},
            "n_laps": self.n_laps,
            "n_stints": self.n_stints,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> TyreModel:
        return cls(
            base=float(d["base"]),
            offset={k.upper(): float(v) for k, v in d["offset"].items()},
            deg={k.upper(): float(v) for k, v in d["deg"].items()},
            cliff={k.upper(): float(v) for k, v in d.get("cliff", {}).items()},
            fuel=float(d.get("fuel", 0.0)),
            out_lap_penalty=float(d.get("out_lap_penalty", 1.0)),
            deg_ci={k.upper(): (float(v[0]), float(v[1])) for k, v in d.get("deg_ci", {}).items()},
            n_laps=int(d.get("n_laps", 0)),
            n_stints=int(d.get("n_stints", 0)),
        )


# --------------------------------------------------------------------------- fitting


def _design(
    t: pd.DataFrame, compounds: list[str], drivers: list[int], quadratic: bool
) -> np.ndarray:
    age = t["tyre_age"].to_numpy(float)
    cols = [(t["driver_number"].to_numpy() == d).astype(float) for d in drivers]
    cols += [(t["compound"].to_numpy() == c).astype(float) for c in compounds[1:]]
    for c in compounds:
        m = (t["compound"].to_numpy() == c).astype(float)
        cols.append(m * age)
        if quadratic:
            cols.append(m * age * age)
    cols.append(t["lap_number"].to_numpy(float))
    return np.column_stack(cols)


def _solve(
    t: pd.DataFrame, compounds: list[str], drivers: list[int], quadratic: bool
) -> np.ndarray:
    x = _design(t, compounds, drivers, quadratic)
    sol: np.ndarray = np.linalg.lstsq(x, t["lap_duration"].to_numpy(float), rcond=None)[0]
    return sol


def _deg_index(n_drivers: int, n_compounds: int, i: int, quadratic: bool) -> int:
    return n_drivers + n_compounds - 1 + i * (2 if quadratic else 1)


def _prepare(table: pd.DataFrame, min_laps_per_compound: int) -> tuple[pd.DataFrame, list[str]]:
    need = {
        "driver_number",
        "lap_number",
        "stint_number",
        "compound",
        "tyre_age",
        "lap_duration",
        "clean",
    }
    missing = need - set(table.columns)
    if missing:
        raise ValueError(f"lap table is missing columns: {sorted(missing)}")
    t = table[table["clean"].astype(bool)].copy()
    t["compound"] = t["compound"].astype(str).str.upper()
    t = t[t["compound"].isin(DRY)].dropna(subset=["tyre_age", "lap_duration"])
    counts = t["compound"].value_counts()
    compounds = [c for c in DRY if counts.get(c, 0) >= min_laps_per_compound]
    if not compounds:
        raise ValueError(f"no dry compound has {min_laps_per_compound} clean laps")
    return t[t["compound"].isin(compounds)].reset_index(drop=True), compounds


def _model_from(
    sol: np.ndarray, nd: int, compounds: list[str], quadratic: bool, out_lap_penalty: float
) -> TyreModel:
    nc = len(compounds)
    base = float(np.median(sol[:nd]))
    offset = {compounds[0]: 0.0} | {c: float(sol[nd + i]) for i, c in enumerate(compounds[1:])}
    deg = {c: float(sol[_deg_index(nd, nc, i, quadratic)]) for i, c in enumerate(compounds)}
    cliff = (
        {c: float(sol[_deg_index(nd, nc, i, quadratic) + 1]) for i, c in enumerate(compounds)}
        if quadratic
        else {}
    )
    return TyreModel(base, offset, deg, cliff, float(sol[-1]), out_lap_penalty)


def _stint_bootstrap(
    t: pd.DataFrame, compounds: list[str], quadratic: bool, n_boot: int, seed: int
) -> list[tuple[np.ndarray, int]]:
    """Refits on resampled whole stints; each entry is (solution, number of drivers)."""
    stint_id = t["driver_number"].astype(str) + "-" + t["stint_number"].astype(str)
    groups = list(t.groupby(stint_id).indices.values())
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(groups), len(groups))
        bt = t.loc[np.concatenate([groups[i] for i in pick])]
        if any((bt["compound"] == c).sum() < 3 for c in compounds):
            continue
        bd = sorted(int(d) for d in bt["driver_number"].unique())
        out.append((_solve(bt, compounds, bd, quadratic), len(bd)))
    return out


def fit_tyre_model(
    table: pd.DataFrame,
    quadratic: bool = False,
    min_laps_per_compound: int = 20,
    n_boot: int = 300,
    seed: int = 0,
    out_lap_penalty: float = 1.0,
) -> TyreModel:
    """Fit from :func:`apex.analysis.pace.race_lap_table` output (clean dry laps only).

    ``base`` is the median driver effect, so the model describes a typical car.
    """
    t, compounds = _prepare(table, min_laps_per_compound)
    drivers = sorted(int(d) for d in t["driver_number"].unique())
    nd, nc = len(drivers), len(compounds)
    m = _model_from(
        _solve(t, compounds, drivers, quadratic), nd, compounds, quadratic, out_lap_penalty
    )
    boots: dict[str, list[float]] = {c: [] for c in compounds}
    for bs, bnd in _stint_bootstrap(t, compounds, quadratic, n_boot, seed):
        for i, c in enumerate(compounds):
            boots[c].append(float(bs[_deg_index(bnd, nc, i, quadratic)]))
    deg_ci = {
        c: (float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5)))
        if v
        else (float("nan"), float("nan"))
        for c, v in boots.items()
    }
    n_stints = int((t["driver_number"].astype(str) + "-" + t["stint_number"].astype(str)).nunique())
    return replace(m, deg_ci=deg_ci, n_laps=len(t), n_stints=n_stints)


def bootstrap_tyre_models(
    table: pd.DataFrame,
    n_boot: int = 300,
    seed: int = 0,
    quadratic: bool = False,
    min_laps_per_compound: int = 20,
    out_lap_penalty: float = 1.0,
) -> list[TyreModel]:
    """Whole tyre models refitted on resampled stints (same draws as ``fit_tyre_model``'s
    intervals for the same ``seed``). Feed them to :mod:`apex.analysis.strategy_risk`."""
    t, compounds = _prepare(table, min_laps_per_compound)
    return [
        _model_from(bs, bnd, compounds, quadratic, out_lap_penalty)
        for bs, bnd in _stint_bootstrap(t, compounds, quadratic, n_boot, seed)
    ]


# --------------------------------------------------------------------------- strategy


@dataclass(frozen=True)
class Strategy:
    stints: tuple[tuple[str, int], ...]  # (compound, laps)

    @property
    def stops(self) -> int:
        return len(self.stints) - 1

    @property
    def n_laps(self) -> int:
        return sum(n for _, n in self.stints)

    @property
    def pit_laps(self) -> tuple[int, ...]:
        """Laps on which the car stops (the in-lap)."""
        return tuple(int(x) for x in np.cumsum([n for _, n in self.stints])[:-1])

    def label(self) -> str:
        return " > ".join(f"{c[0]}{n}" for c, n in self.stints)


def race_time(
    m: TyreModel,
    s: Strategy,
    pit_loss: float,
    start_age: float = 0.0,
    slow_laps: dict[int, float] | None = None,
) -> float:
    """Total race time [s]. ``slow_laps`` maps lap number to a safety-car lap time."""
    slow = slow_laps or {}
    lap, total = 1, 0.0
    for i, (c, n) in enumerate(s.stints):
        age0 = start_age if i == 0 else 0.0
        for j in range(n):
            if lap in slow:
                total += slow[lap]
            else:
                total += m.lap_time(c, age0 + j, lap)
                if i > 0 and j == 0:
                    total += m.out_lap_penalty
            lap += 1
        if i < s.stops:
            total += pit_loss * (SC_PIT_FACTOR if (lap - 1) in slow else 1.0)
    return total


def enumerate_strategies(
    n_laps: int,
    compounds: tuple[str, ...],
    max_stops: int = 2,
    min_stint: int = 5,
    step: int = 1,
    require_two_compounds: bool = True,
) -> list[Strategy]:
    out = []
    for stops in range(1, max_stops + 1):
        for seq in itertools.product(compounds, repeat=stops + 1):
            if require_two_compounds and len(set(seq)) < 2:
                continue
            for cuts in itertools.combinations(
                range(min_stint, n_laps - min_stint + 1, step), stops
            ):
                lens = np.diff([0, *cuts, n_laps])
                if np.any(lens < min_stint):
                    continue
                out.append(Strategy(tuple(zip(seq, (int(x) for x in lens), strict=True))))
    return out


def rank_strategies(
    m: TyreModel,
    n_laps: int,
    pit_loss: float,
    max_stops: int = 2,
    min_stint: int = 5,
    step: int = 1,
    top: int = 10,
    backend: Backend = "python",
) -> pd.DataFrame:
    """Plans sorted fastest first, with ``gap_s`` to the best. ``top=0`` keeps all.

    ``backend="native"`` or ``"auto"`` sums the race times in the C++ core (same results).
    """
    if use_native(backend):
        plans, times = native.all_race_times(m, n_laps, pit_loss, max_stops, min_stint, step)
        pairs = zip(plans, times.tolist(), strict=True)
    else:
        plans = enumerate_strategies(n_laps, m.compounds, max_stops, min_stint, step)
        pairs = zip(plans, (race_time(m, s, pit_loss) for s in plans), strict=True)
    rows = [(s.label(), s.stops, s.pit_laps, t, s) for s, t in pairs]
    if not rows:
        raise ValueError("no legal strategy (need two dry compounds in the model)")
    df = pd.DataFrame(rows, columns=["plan", "stops", "pit_laps", "time_s", "strategy"])
    df = df.sort_values("time_s", kind="stable").reset_index(drop=True)
    df["gap_s"] = df["time_s"] - df["time_s"].iloc[0]
    return df.head(top) if top else df


def pit_window(
    m: TyreModel,
    n_laps: int,
    pit_loss: float,
    tolerance_s: float = 1.0,
    stops: int = 1,
    min_stint: int = 5,
    backend: Backend = "python",
) -> dict[str, Any]:
    """First-stop laps that keep a ``stops``-stop race within ``tolerance_s`` of its best."""
    df = rank_strategies(
        m, n_laps, pit_loss, max_stops=stops, min_stint=min_stint, top=0, backend=backend
    )
    df = df[df["stops"] == stops].reset_index(drop=True)
    best = float(df["time_s"].iloc[0])
    ok = df[df["time_s"] <= best + tolerance_s]
    first = sorted({int(p[0]) for p in ok["pit_laps"]})
    return {
        "best_plan": str(df["plan"].iloc[0]),
        "best_time_s": best,
        "first_stop_laps": first,
        "window": (first[0], first[-1]),
    }


# --------------------------------------------------------------------------- undercut


@dataclass(frozen=True)
class Undercut:
    gain_s: float  # time the car that stops first gains by the time both have stopped
    works: bool  # gain exceeds the gap to the rival ahead


def undercut(
    m: TyreModel,
    lap: int,
    rival_compound: str,
    rival_age: float,
    new_compound: str,
    gap_s: float,
    laps_until_rival_stops: int = 1,
) -> Undercut:
    """Car behind by ``gap_s`` stops on ``lap``; rival stops ``laps_until_rival_stops`` later.

    Both pay the same pit loss, so it cancels. While the rival stays out, the car that stopped
    runs new tyres (out-lap penalty on its first lap) against the rival's old tyres. Then the
    rival runs its own out-lap against the first car's next lap on new tyres.
    """
    if laps_until_rival_stops < 1:
        raise ValueError("laps_until_rival_stops must be at least 1")
    gain = 0.0
    for k in range(laps_until_rival_stops):
        mine = m.lap_time(new_compound, k, lap + 1 + k) + (m.out_lap_penalty if k == 0 else 0.0)
        theirs = m.lap_time(rival_compound, rival_age + 1 + k, lap + 1 + k)
        gain += theirs - mine
    k = laps_until_rival_stops
    rival_out = m.lap_time(new_compound, 0, lap + 1 + k) + m.out_lap_penalty
    mine_next = m.lap_time(new_compound, k, lap + 1 + k)
    gain += rival_out - mine_next
    return Undercut(gain, gain > gap_s)


# --------------------------------------------------------------------------- safety car


@dataclass(frozen=True)
class SafetyCarValue:
    fixed_mean_s: float
    flexible_mean_s: float
    value_s: float  # mean time saved by stopping under the safety car when inside the window
    p_any_safety_car: float
    p_used: float  # share of races in which the flexible plan moved its stop


def _sc_laps(
    rng: np.random.Generator, n: int, hazard: float, length: int, lap_time: float
) -> dict[int, float]:
    slow: dict[int, float] = {}
    lap = 1
    while lap <= n:
        if rng.random() < hazard:
            for x in range(lap, min(lap + length, n + 1)):
                slow[x] = lap_time
            lap += length
        else:
            lap += 1
    return slow


def safety_car_value(
    m: TyreModel,
    plan: Strategy,
    pit_loss: float,
    hazard_per_lap: float = 0.02,
    sc_length: int = 4,
    sc_lap_time_factor: float = 1.35,
    window: tuple[int, int] | None = None,
    n_sims: int = 2000,
    seed: int = 0,
    backend: Backend = "python",
) -> SafetyCarValue:
    """Monte Carlo races with random safety cars for a one-stop ``plan``.

    The flexible plan moves its stop to the first safety-car lap when that lap is inside
    ``window`` (default: eight laps either side of the planned stop).
    """
    if plan.stops != 1:
        raise ValueError("safety_car_value handles one-stop plans")
    n = plan.n_laps
    p = plan.pit_laps[0]
    lo, hi = window or (max(1, p - 8), min(n - 1, p + 8))
    (c1, _), (c2, _) = plan.stints
    sc_time = m.lap_time(c1, 0, 1) * sc_lap_time_factor
    rng = np.random.default_rng(seed)
    if use_native(backend):
        fixed, flex, used = native.safety_car_runs(
            m, plan, pit_loss, hazard_per_lap, sc_length, sc_lap_time_factor, lo, hi, n_sims, rng
        )
        f, x = float(fixed.mean()), float(flex.mean())
        return SafetyCarValue(f, x, f - x, 1 - (1 - hazard_per_lap) ** n, used / n_sims)
    fixed, flex = np.empty(n_sims), np.empty(n_sims)
    used = 0
    for i in range(n_sims):
        slow = _sc_laps(rng, n, hazard_per_lap, sc_length, sc_time)
        fixed[i] = race_time(m, plan, pit_loss, slow_laps=slow)
        first = min(slow) if slow else None
        if first is not None and lo <= first <= hi and first != p and p not in slow:
            used += 1
            moved = Strategy(((c1, first), (c2, n - first)))
            flex[i] = min(fixed[i], race_time(m, moved, pit_loss, slow_laps=slow))
        else:
            flex[i] = fixed[i]
    f, x = float(fixed.mean()), float(flex.mean())
    return SafetyCarValue(f, x, f - x, 1 - (1 - hazard_per_lap) ** n, used / n_sims)


def drop_unphysical(m: TyreModel) -> tuple[TyreModel, dict[str, float]]:
    """Remove compounds whose fitted degradation is negative (tyres do not get faster with age).

    A negative slope means the compound's laps are confounded, usually by when in the race it
    ran (track evolution, a safety-car restart) or by too few stints. Planning on it would
    recommend running that tyre for the whole race. Returns the restricted model and the
    dropped compounds with their fitted slopes.
    """
    bad = {c: d for c, d in m.deg.items() if d < 0.0}
    if not bad:
        return m, {}
    keep = {c: v for c, v in m.deg.items() if c not in bad}
    return (
        replace(
            m,
            deg=keep,
            offset={c: v for c, v in m.offset.items() if c in keep},
            cliff={c: v for c, v in m.cliff.items() if c in keep},
            deg_ci={c: v for c, v in m.deg_ci.items() if c in keep},
        ),
        bad,
    )


def with_deg(m: TyreModel, compound: str, deg: float) -> TyreModel:
    """Copy of ``m`` with one compound's degradation replaced (for sensitivity runs)."""
    return replace(m, deg=m.deg | {compound.upper(): deg})


def synthetic_race(
    truth: TyreModel,
    drivers: int = 12,
    n_laps: int = 50,
    noise_s: float = 0.25,
    seed: int = 0,
) -> pd.DataFrame:
    """Lap table in the :func:`race_lap_table` layout, generated from ``truth`` (tests, demos)."""
    rng = np.random.default_rng(seed)
    comps = truth.compounds
    rows = []
    for d in range(1, drivers + 1):
        dpace = rng.normal(0, 0.4)
        stops = int(rng.integers(1, 3))
        cuts = sorted(rng.choice(np.arange(8, n_laps - 8), stops, replace=False))
        lens = np.diff([0, *cuts, n_laps])
        seq = list(rng.choice(comps, stops + 1))
        if len(set(seq)) < 2 and len(comps) > 1:
            seq[-1] = next(c for c in comps if c != seq[0])
        lap = 1
        for s, (c, n) in enumerate(zip(seq, lens, strict=True), start=1):
            for age in range(int(n)):
                t = truth.lap_time(str(c), age, lap) + dpace + rng.normal(0, noise_s)
                clean = not (age == 0 and s > 1) and lap != 1 and age != n - 1
                rows.append((d, lap, s, str(c), age, t, clean, "" if clean else "pit/start"))
                lap += 1
    return pd.DataFrame(
        rows,
        columns=[
            "driver_number",
            "lap_number",
            "stint_number",
            "compound",
            "tyre_age",
            "lap_duration",
            "clean",
            "reason",
        ],
    )
