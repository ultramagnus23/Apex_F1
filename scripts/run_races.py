"""Run the strategy command and the field drag fit on every race of a season.

    uv run python scripts/run_races.py 2026
    uv run python scripts/run_races.py 2026 --events Austin Monza --sprints

Writes out/races_<year>/report.md (tyre wear per compound, best plans, team drag, and
every race that failed with the last lines of its error). Needs api.openf1.org on first
run; later runs reuse cache/openf1.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

from apex.core.sources.openf1 import OpenF1Client

NO_MODEL = 2  # exit code of `apex strategy` when a race has too few clean dry laps


def run_apex(args: list[str]) -> tuple[int, str]:
    r = subprocess.run(
        [sys.executable, "-c", "from apex.cli import app; app()", *args],
        capture_output=True,
        text=True,
        errors="replace",
    )
    return r.returncode, (r.stdout + r.stderr).strip()


def strategy_lines(path: Path) -> list[str]:
    d = json.loads(path.read_text(encoding="utf-8"))
    m = d["tyre_model"]
    out = ["| Compound | Wear (s/lap) | 95% interval |", "|---|---|---|"]
    for c, deg in m["deg"].items():
        lo, hi = m["deg_ci"][c]
        out.append(f"| {c} | {deg:.3f} | {lo:.3f} to {hi:.3f} |")
    plans = "; ".join(f"{p['plan']} (+{p['gap_s']:.1f} s)" for p in d["plans"][:3])
    return [*out, "", f"Best plans (model output, assumed pit loss): {plans}", ""]


def drag_lines(path: Path) -> list[str]:
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = ["| Team | Drag k (lower is slipperier) | Interval |", "|---|---|---|"]
    for r in sorted(rows, key=lambda r: float(r["drag_k"])):
        out.append(
            f"| {r['team']} | {float(r['drag_k']):.6f} "
            f"| {float(r['drag_lo']):.6f} to {float(r['drag_hi']):.6f} |"
        )
    return [*out, ""]


def run_race(year: int, event: str, session: str, out: Path, cache: Path) -> tuple[list[str], bool]:
    """Report lines for one race and whether anything broke."""
    lines = [f"## {event} ({'sprint' if session == 'S' else 'race'})", ""]
    broke = False
    stem = f"{year}_{event}_{session}".replace(" ", "_")
    common = [str(year), event, session, "--out", str(out), "--cache", str(cache)]
    for name, cmd, result, render in (
        ("strategy", "strategy", out / f"{stem}_strategy.json", strategy_lines),
        ("drag", "field", out / f"{stem}_field_teams.csv", drag_lines),
    ):
        result.unlink(missing_ok=True)
        code, log = run_apex([cmd, *common])
        if code == 0 and result.exists():
            lines += render(result)
        elif code == NO_MODEL and name == "strategy":
            lines += ["No tyre model: too few clean dry laps.", ""]
        elif code == 0:
            lines += [f"{name}: no output written.", "", "```", *log.splitlines()[-5:], "```", ""]
        else:
            broke = True
            lines += [f"**{name} FAILED**", "", "```", *log.splitlines()[-12:], "```", ""]
    return lines, broke


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("year", type=int)
    ap.add_argument("--events", nargs="*", help="circuit short names; default: every race")
    ap.add_argument("--sprints", action="store_true", help="include sprint races")
    ap.add_argument("--cache", type=Path, default=Path("cache/openf1"))
    a = ap.parse_args()
    client = OpenF1Client(a.cache)
    races: list[tuple[str, str]] = []
    for session, name in [("R", "Race"), *([("S", "Sprint")] if a.sprints else [])]:
        frame = client.frame("sessions", {"year": a.year, "session_name": name})
        for event in [] if frame.empty else frame["circuit_short_name"]:
            if not a.events or event in a.events:
                races.append((str(event), session))
    if not races:
        print("no matching races", file=sys.stderr)
        return 1
    out = Path("out") / f"races_{a.year}"
    out.mkdir(parents=True, exist_ok=True)
    report, broken = [f"# {a.year} races: strategy and drag (MODEL OUTPUT)", ""], []
    for event, session in races:
        print(f"{event} {session} ...", flush=True)
        lines, broke = run_race(a.year, event, session, out, a.cache)
        report += lines
        if broke:
            broken.append(f"{event} {session}")
        (out / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(
        f"{len(races) - len(broken)}/{len(races)} races ran; broke: {', '.join(broken) or 'none'}"
    )
    print(f"report: {out / 'report.md'}")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
