"""Build the README figures (one per command) from the JSON/CSV that the commands write.

Usage: uv run python scripts/make_readme_figures.py [--src out/rework] [--dst docs/figures]
Inputs are written by ``apex car|field|pace|strategy 2026 <event> R|Q --out out/rework``,
plus docs/season_2026/car_model.csv from ``scripts/season_car_study.py``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

EVENTS = ("Melbourne", "Austin", "Monza")
SEASON = Path("docs/season_2026/car_model.csv")
INK, ACCENT, GREY = "#1b1b1f", "#d6361e", "#8a8f98"


def _style(ax: plt.Axes) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="x", color="#e6e6ea", lw=0.6)
    ax.set_axisbelow(True)


def car_figure(src: Path, dst: Path) -> None:
    """Simulated minus real lap time across the 2026 season, and coast-down drag area."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(10, 6.2), gridspec_kw={"width_ratios": [1.3, 1]})
    season = pd.read_csv(SEASON)
    season = season[season["ok"]]
    order = season.groupby("event", sort=False)["date"].min().sort_values().index[::-1]
    y = {ev: i for i, ev in enumerate(order)}
    for sess, marker in (("Qualifying", "o"), ("Race", "s")):
        t = season[season["session"] == sess]
        a.scatter(
            t["err_s"],
            t["event"].map(y),
            marker=marker,
            s=22,
            c=[ACCENT if abs(e) > 1.0 else INK for e in t["err_s"]],
            label=sess.lower(),
        )
    a.set_yticks(range(len(order)), order, fontsize=8)
    a.axvline(0, color=GREY, lw=0.8)
    a.set_xlabel("simulated minus real lap time (s); red: off by more than 1 s")
    a.set_title(
        f"Lap simulator vs real lap, 2026 ({len(season)} sessions)", loc="left", fontsize=10
    )
    a.legend(frameon=False, fontsize=8, loc="lower left")
    _style(a)
    ys, lo, hi, mid = [], [], [], []
    for i, ev in enumerate(EVENTS):
        d = json.loads((src / f"2026_{ev}_R_field_car.json").read_text(encoding="utf-8"))
        c = d.get("coast_drag")
        if not c:
            continue
        ci = c["cda_free_ci_m2"]
        ys.append(i)
        mid.append(c["cda_free_m2"])
        lo.append(c["cda_free_m2"] - ci[0])
        hi.append(ci[1] - c["cda_free_m2"])
    b.errorbar(mid, ys, xerr=[lo, hi], fmt="o", color=INK, capsize=3)
    b.set_yticks(range(len(EVENTS)), EVENTS)
    b.set_xlabel("race coast-down CdA (m², 800 kg, 95% CI)")
    b.set_title("Drag area from coast-down", loc="left", fontsize=10)
    _style(b)
    fig.tight_layout()
    fig.savefig(dst / "car.png", dpi=160)
    plt.close(fig)


def field_figure(src: Path, dst: Path) -> None:
    t = pd.read_csv(src / "2026_Austin_R_field_teams.csv").sort_values("power_wkg")
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.errorbar(
        t["power_wkg"],
        t["team"],
        xerr=[t["power_wkg"] - t["power_lo"], t["power_hi"] - t["power_wkg"]],
        fmt="o",
        color=INK,
        capsize=3,
    )
    ax.set_xlabel("effective power / mass (W/kg), 95% interval")
    ax.set_title(
        "2026 Austin race: every team's intervals overlap, so no team ranks",
        loc="left",
        fontsize=10,
    )
    _style(ax)
    fig.tight_layout()
    fig.savefig(dst / "field.png", dpi=160)
    plt.close(fig)


def pace_figure(src: Path, dst: Path) -> None:
    d = json.loads((src / "2026_Austin_R_pace.json").read_text(encoding="utf-8"))
    t = pd.DataFrame(d["drivers"]).sort_values("mean_s", ascending=False)
    fig, ax = plt.subplots(figsize=(7, 5.4))
    ax.errorbar(
        t["mean_s"],
        t["code"],
        xerr=[t["mean_s"] - t["lo_s"], t["hi_s"] - t["mean_s"]],
        fmt="o",
        color=INK,
        capsize=2,
    )
    ax.set_xlabel("clean-air race pace on a fresh HARD tyre (s), 90% interval")
    ax.set_title("2026 Austin race pace", loc="left", fontsize=10)
    _style(ax)
    fig.tight_layout()
    fig.savefig(dst / "pace.png", dpi=160)
    plt.close(fig)


def strategy_figure(src: Path, dst: Path) -> None:
    fig, axs = plt.subplots(1, 3, figsize=(10, 3.4), sharey=True)
    for ax, ev in zip(axs, EVENTS, strict=True):
        d = json.loads((src / f"2026_{ev}_R_strategy.json").read_text(encoding="utf-8"))
        m = d["tyre_model"]
        cs = list(m["deg"])
        v = [m["deg"][c] for c in cs]
        lo = [m["deg"][c] - m["deg_ci"][c][0] for c in cs]
        hi = [m["deg_ci"][c][1] - m["deg"][c] for c in cs]
        ax.errorbar(cs, v, yerr=[lo, hi], fmt="o", color=INK, capsize=3)
        ax.axhline(0, color=ACCENT, lw=0.8)
        ax.set_title(
            f"{ev}: window laps {d['one_stop_window'][0]} to {d['one_stop_window'][1]}",
            fontsize=9,
            loc="left",
        )
        ax.spines[["top", "right"]].set_visible(False)
    axs[0].set_ylabel("tyre wear (s per lap), 95% interval")
    fig.tight_layout()
    fig.savefig(dst / "strategy.png", dpi=160)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=Path("out/rework"))
    ap.add_argument("--dst", type=Path, default=Path("docs/figures"))
    a = ap.parse_args()
    a.dst.mkdir(parents=True, exist_ok=True)
    for fn in (car_figure, field_figure, pace_figure, strategy_figure):
        fn(a.src, a.dst)
        print("wrote", fn.__name__)


if __name__ == "__main__":
    main()
