"""Second-signal check for the ERS-clipping hypothesis over qualifying sessions.

For each dry qualifying session in a parquet cache: take each driver's best valid laps
(the same laps the clipping study uses), measure clipping per lap, attach the official
speed-trap and intermediate speeds, and test whether laps with more clipping carry lower
speeds *within the same driver and session* (``apex.analysis.ers_signal``).

Outputs under ``docs/ers_study/<year>/``: ``signal_laps.csv`` (one row per lap) and
``signal.json`` (the pooled test for each speed signal and each exposure measure).

    uv run python scripts/ers_second_signal.py --year 2026 --parquet cache/parquet_2026q
    uv run python scripts/ers_second_signal.py --year 2025 --parquet cache/parquet

Needs no new downloads: the speeds are already in the cached lap tables.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from apex.analysis.ers import ClipConfig, lap_clipping
from apex.analysis.ers_signal import SIGNAL_CONFOUNDERS, all_signals, join_speeds
from apex.core.laps import classify_laps
from apex.core.session import SessionData, load_parquet

ROOT = Path(__file__).resolve().parents[1]
LAPS_PER_DRIVER = 3
WET_SHARE = 0.2


def session_rows(session: SessionData, cfg: ClipConfig) -> pd.DataFrame:
    classified = classify_laps(session)
    valid = classified[classified["valid"]].sort_values("lap_duration")
    best = valid.groupby("driver_number", sort=False).head(LAPS_PER_DRIVER)
    rows = []
    for r in best.itertuples():
        try:
            lc = lap_clipping(session, int(r.driver_number), int(r.lap_number), cfg)
        except (ValueError, LookupError):
            continue
        rows.append(
            {
                "session_key": session.session_key,
                "location": session.meta.get("location"),
                "driver_number": lc.driver_number,
                "driver": session.driver_code(lc.driver_number),
                "lap_number": lc.lap_number,
                "events": len(lc.events),
                "clip_s": lc.clip_s,
            }
        )
    if not rows:
        return pd.DataFrame()
    laps = session.laps.assign(session_key=session.session_key)
    return join_speeds(pd.DataFrame(rows), laps)


def is_wet(session: SessionData) -> bool:
    if session.stints.empty or "compound" not in session.stints:
        return False
    share = session.stints["compound"].astype(str).str.upper().isin(["INTERMEDIATE", "WET"])
    return bool(share.mean() > WET_SHARE)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--parquet", required=True)
    ap.add_argument("--out", default=str(ROOT / "docs" / "ers_study"))
    args = ap.parse_args()
    cfg = ClipConfig()
    frames, skipped = [], []
    for d in sorted(p for p in Path(args.parquet).iterdir() if p.is_dir()):
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))["meta"]
        if meta.get("year") != args.year or meta.get("session_name") != "Qualifying":
            continue
        try:
            session = load_parquet(d)
            if is_wet(session):
                skipped.append({"location": meta.get("location"), "reason": "wet"})
                continue
            frames.append(session_rows(session, cfg))
            print(f"{meta.get('location')}: {len(frames[-1])} laps", flush=True)
        except Exception as exc:  # recorded, never hidden
            skipped.append({"location": meta.get("location"), "reason": f"{exc}"})
            print(f"FAILED {meta.get('location')}: {exc}", flush=True)
    table = pd.concat([f for f in frames if not f.empty], ignore_index=True)
    out = Path(args.out) / str(args.year)
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "signal_laps.csv", index=False, float_format="%.4f", lineterminator="\n")
    result = {
        "year": args.year,
        "sessions": int(table["session_key"].nunique()),
        "laps": len(table),
        "skipped": skipped,
        "tests": {
            exposure: [r.to_dict() for r in all_signals(table, exposure)]
            for exposure in ("clip_s", "events")
        },
        "confounders": list(SIGNAL_CONFOUNDERS),
        "reading": (
            "SUPPORTS means laps with more clipping had lower speeds within the same driver "
            "and session. It strengthens the hypothesis; it does not establish the cause."
        ),
    }
    (out / "signal.json").write_text(
        json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
    )
    for r in result["tests"]["clip_s"]:
        print(
            f"{r['signal']}: slope {r['slope_kmh_per_s']:+.2f} km/h per s of clipping, "
            f"p = {r['p_value']:.3f}, {r['verdict']}"
        )


if __name__ == "__main__":
    main()
