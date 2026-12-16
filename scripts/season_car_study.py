"""Run the `apex car` field model on every finished 2026 qualifying and race on OpenF1.

Writes one row per session to docs/season_2026/car_model.csv: lap simulator error,
speed error, fitted power, drag and grip, peak corner load and the coast-down drag.
Sessions OpenF1 has no laps for are kept as failed rows. Downloads go to the cache,
so a rerun is fast. Takes about an hour from an empty cache.

    uv run python scripts/season_car_study.py
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from apex.analysis.car_model import MAX_PLAUSIBLE_LATERAL_G, reverse_engineer
from apex.analysis.compare import build_track_model
from apex.core.align import align_lap
from apex.core.laps import classify_laps
from apex.core.session import load_openf1
from apex.core.sources.openf1 import OpenF1Client
from apex.sim.lapsim import validate

CACHE = Path("cache/openf1")
OUT = Path("docs/season_2026/car_model.csv")
MASS_KG = 800.0


def run_session(key: int) -> dict[str, Any]:
    data = load_openf1(key, CACHE)
    track, tels = build_track_model(data, classify_laps(data))
    model = reverse_engineer(track, tels, None, power_model="auto")
    p = model.params
    best = min(tels, key=lambda k: tels[k].lap.lap_duration)
    v = align_lap(tels[best], track.line).channel("speed", track.grid)
    chk = validate(p, track, v, tels[best].lap.lap_duration)
    a = np.asarray(model.grip.points.a_lat) / 9.81
    return {
        "ok": True,
        "n_laps": len(tels),
        "lap_real": chk.actual_lap_time,
        "lap_sim": chk.sim_lap_time,
        "err_s": chk.error_s,
        "speed_rmse": chk.speed_rmse_kmh,
        "speed_bias": chk.speed_bias_kmh,
        "p_eff": p.p_eff,
        "cda": p.cda_m2(MASS_KG),
        "mu_g": p.mu_g / 9.81,
        "mu_k": p.mu_k,
        "power_model": p.provenance.get("power_model"),
        "n_corners": int(a.size),
        "max_corner_g": float(a.max()) if a.size else None,
        "n_corners_over": int((a > MAX_PLAUSIBLE_LATERAL_G).sum()),
        "coast_cda": model.coast.cda_m2(MASS_KG) if model.coast else None,
        "coast_n": model.coast.n_samples if model.coast else 0,
    }


def main() -> None:
    client = OpenF1Client(CACHE)
    now = time.strftime("%Y-%m-%dT%H:%M", time.gmtime())
    sessions = []
    for name in ("Qualifying", "Race"):
        sessions += client.frame("sessions", {"year": 2026, "session_name": name}).to_dict(
            "records"
        )
    sessions = sorted(
        (s for s in sessions if str(s.get("date_end", "")) < now),
        key=lambda s: str(s["date_start"]),
    )
    rows = []
    for s in sessions:
        key = int(s["session_key"])
        row: dict[str, Any] = {
            "date": str(s["date_start"])[:10],
            "event": s.get("location"),
            "circuit": s.get("circuit_short_name"),
            "session": s["session_name"],
            "session_key": key,
        }
        try:
            row |= run_session(key)
        except Exception as e:  # keep going: one bad session must not stop the season
            row |= {"ok": False, "error": f"{type(e).__name__}: {e}"}
        rows.append(row)
        print(row["date"], row["event"], row["session"], row.get("err_s", row.get("error")))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).round(4).to_csv(OUT, index=False, encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
