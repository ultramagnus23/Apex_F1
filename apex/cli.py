"""Apex command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, cast

import typer
from rich.console import Console
from rich.table import Table

from apex import __version__

if TYPE_CHECKING:
    from apex.sim.native import Backend

app = typer.Typer(help="Apex: motorsport performance intelligence.", no_args_is_help=True)
console = Console()


@app.command()
def version() -> None:
    """Print the Apex version."""
    console.print(f"apex {__version__}")


@app.command()
def sources() -> None:
    """Report which data sources are usable in this environment."""
    from apex.core.sources.fastf1_source import has_credentials

    console.print("OpenF1    : available (no auth required for historical data)")
    state = (
        "credentials set"
        if has_credentials()
        else "no F1 account credentials (F1_USERNAME/F1_PASSWORD)"
    )
    console.print(f"FastF1    : {state}")


@app.command()
def compare(
    year: int,
    event: Annotated[str, typer.Argument(help="Circuit/location/country, e.g. Austin")],
    session: Annotated[str, typer.Argument(help="Q, R, SQ, S or full session name")],
    driver_a: str,
    driver_b: str,
    lap_a: Annotated[
        int | None, typer.Option(help="Lap number for A (default: fastest valid)")
    ] = None,
    lap_b: Annotated[
        int | None, typer.Option(help="Lap number for B (default: fastest valid)")
    ] = None,
    phase: Annotated[
        int | None, typer.Option(help="Qualifying phase for default laps (1-3)")
    ] = None,
    method: Annotated[str, typer.Option(help="hybrid | speed | xy")] = "hybrid",
    out: Annotated[Path, typer.Option(help="Output directory")] = Path("out"),
    cache: Annotated[Path, typer.Option(help="OpenF1 cache directory")] = Path("cache/openf1"),
    offline: bool = False,
) -> None:
    """Compare two drivers' laps on distance: deltas, sectors, corners, validation gate."""
    from apex.analysis.compare import compare as run_compare
    from apex.core.laps import classify_laps, fastest_valid
    from apex.core.session import find_session_key, load_openf1
    from apex.report.export import write_comparison

    key = find_session_key(year, event, session, cache, offline=offline)
    with console.status(f"Loading session {key}…"):
        data = load_openf1(key, cache, offline=offline)
    classified = classify_laps(data)
    na, nb = data.driver_number(driver_a), data.driver_number(driver_b)
    la = lap_a or int(fastest_valid(classified, na, phase)["lap_number"])
    lb = lap_b or int(fastest_valid(classified, nb, phase)["lap_number"])
    with console.status("Aligning laps…"):
        cmp = run_compare(
            data,
            (na, la),
            (nb, lb),
            method=method,  # type: ignore[arg-type]
            classified=classified,
        )
    name = f"{year}_{event}_{session}_{driver_a}{la}_vs_{driver_b}{lb}".replace(" ", "_")
    title = (
        f"{year} {data.meta.get('location', event)} {data.meta.get('session_name', session)}: "
        f"{driver_a.upper()} lap {la} vs {driver_b.upper()} lap {lb}"
    )
    path = write_comparison(cmp, data.drivers, out / name, title)

    t = Table(title=title)
    for col in ("Sector", "Official Δ (s)", "Telemetry-only Δ (s)"):
        t.add_column(col, justify="right")
    for r in cmp.sectors.itertuples():
        t.add_row(r.sector, f"{r.official_delta:+.3f}", f"{r.unanchored_delta:+.3f}")
    t.add_row("Lap", f"{cmp.a.tel.lap.lap_duration - cmp.b.tel.lap.lap_duration:+.3f}", "")
    console.print(t)
    for g in cmp.gate:
        console.print(
            f"gate {g.lap_key}: lap z={g.lap_time_z:+.2f}  "
            f"{'[green]PASS' if g.passed else '[red]FAIL'}"
        )
    console.print(f"Wrote {path}")


@app.command()
def pace(
    year: int,
    event: Annotated[str, typer.Argument(help="Circuit/location/country, e.g. Monza")],
    session: Annotated[str, typer.Argument(help="Race or sprint: R or S")] = "R",
    out: Annotated[Path, typer.Option(help="Output directory")] = Path("out"),
    cache: Annotated[Path, typer.Option(help="OpenF1 cache directory")] = Path("cache/openf1"),
    offline: bool = False,
) -> None:
    """Race pace per driver (fuel-, tyre- and stint-adjusted) with credible intervals."""
    import json

    from apex.analysis.pace import codes_for, cross_validate, fit_pace, race_lap_table
    from apex.core.session import find_session_key, load_openf1_laps_only

    key = find_session_key(year, event, session, cache, offline=offline)
    with console.status(f"Loading session {key}…"):
        data = load_openf1_laps_only(key, cache, offline=offline)
    table = race_lap_table(data)
    res = fit_pace(table, codes_for(data), session_key=key)
    check = cross_validate(table, scheme="stint")
    title = f"{year} {data.meta.get('location', event)} {data.meta.get('session_name', session)}"
    t = Table(title=f"{title}: pace on {res.ref_compound}, fresh tyre, lap {res.ref_lap}")
    for col in ("Driver", "Pace (s)", f"{res.ci:.0%} interval (s)", "Clean laps", "Mean rank"):
        t.add_column(col, justify="right")
    for r in res.drivers.itertuples():
        t.add_row(
            r.code,
            f"{r.mean_s:.3f}",
            f"{r.lo_s:.2f} to {r.hi_s:.2f}",
            str(r.n_laps),
            f"{r.rank_mean:.1f}",
        )
    console.print(t)
    for r in res.params.itertuples():
        console.print(
            f"{r.name}: {r.mean:+.3f} {r.unit} ({r.lo:+.3f} to {r.hi:+.3f})  [dim]{r.note}[/dim]"
        )
    if res.status != "OK":
        console.print(f"[red]{res.status}[/red]: " + "; ".join(res.status_reasons))
    console.print(
        f"Check: whole-stint holdout covers {check.coverage:.0%} of laps "
        f"(target {check.nominal:.0%}). Not a forecast: forward prediction is less reliable."
    )
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{year}_{event}_{session}_pace.json".replace(" ", "_")
    path.write_text(json.dumps(res.to_dict(), indent=1, default=float) + "\n", encoding="utf-8")
    console.print(f"Wrote {path}")


@app.command()
def ers(
    year: int,
    event: Annotated[str, typer.Argument(help="Circuit/location/country, e.g. Austin")],
    session: Annotated[str, typer.Argument(help="Q, R, SQ, S or full session name")] = "Q",
    driver: Annotated[str | None, typer.Option(help="Driver code (default: all)")] = None,
    laps_per_driver: Annotated[int, typer.Option(help="Best valid laps per driver")] = 3,
    out: Annotated[Path, typer.Option(help="Output directory")] = Path("out"),
    cache: Annotated[Path, typer.Option(help="OpenF1 cache directory")] = Path("cache/openf1"),
    offline: bool = False,
) -> None:
    """Full-throttle deceleration events (possible ERS clipping) on a driver's best laps."""
    import json

    import pandas as pd

    from apex.analysis.ers import CONFOUNDERS, lap_clipping, repeatability_lift
    from apex.core.laps import classify_laps
    from apex.core.session import find_session_key, load_openf1

    key = find_session_key(year, event, session, cache, offline=offline)
    with console.status(f"Loading session {key}…"):
        data = load_openf1(key, cache, offline=offline)
    classified = classify_laps(data)
    valid = classified[classified["valid"]].sort_values("lap_duration")
    if driver:
        valid = valid[valid["driver_number"] == data.driver_number(driver)]
    best = valid.groupby("driver_number", sort=False).head(laps_per_driver)
    laps, rows = [], []
    for r in best.itertuples():
        try:
            lc = lap_clipping(data, int(r.driver_number), int(r.lap_number))
        except (ValueError, LookupError):
            continue
        laps.append(lc)
        for e in lc.events:
            rows.append(
                {
                    "driver": data.driver_code(lc.driver_number),
                    "lap": lc.lap_number,
                    "lap_position": round(e.frac_start, 3),
                    "onset_kmh": e.v_start_kmh,
                    "lost_kmh": e.speed_lost_kmh,
                    "duration_s": round(e.duration_s, 2),
                    "decel_ms2": round(e.decel_ms2, 2),
                    "decel_se": round(e.decel_se_ms2, 2),
                }
            )
    title = f"{year} {data.meta.get('location', event)} {data.meta.get('session_name', session)}"
    t = Table(title=f"{title}: full-throttle deceleration events")
    for col in ("Driver", "Laps", "Laps with event", "Events/lap", "Clip share"):
        t.add_column(col, justify="right")
    by_driver: dict[int, list] = {}
    for lc in laps:
        by_driver.setdefault(lc.driver_number, []).append(lc)
    for drv, group in by_driver.items():
        share = pd.Series([lc.clip_share for lc in group]).mean()
        t.add_row(
            data.driver_code(drv),
            str(len(group)),
            str(sum(1 for lc in group if lc.events)),
            f"{sum(len(lc.events) for lc in group) / len(group):.2f}",
            f"{share:.1%}",
        )
    console.print(t)
    lift = repeatability_lift(laps)
    console.print(
        f"Repeatability: events repeat at the same place {lift['observed_repeat_rate']:.0%} of the "
        f"time against {lift['chance_repeat_rate']:.0%} by chance (lift {lift['lift']:.1f}x)."
    )
    console.print(
        "[dim]OBSERVED: the speed-trace feature. HYPOTHESIS: that it is electrical deployment "
        "ending. Confounders: " + "; ".join(CONFOUNDERS) + "[/dim]"
    )
    from apex.analysis.ers_signal import all_signals, join_speeds

    per_lap = pd.DataFrame(
        [
            {"driver_number": lc.driver_number, "lap_number": lc.lap_number, "clip_s": lc.clip_s}
            for lc in laps
        ]
    )
    signal = [r.to_dict() for r in all_signals(join_speeds(per_lap, data.laps))] if laps else []
    for r in signal:
        console.print(
            f"Second signal, {r['signal']}: {r['slope_kmh_per_s']:+.2f} km/h per second of "
            f"clipping within driver (p = {r['p_value']:.3f}, {r['n_laps']} laps): {r['verdict']}."
        )
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{year}_{event}_{session}_ers.json".replace(" ", "_")
    path.write_text(
        json.dumps(
            {"events": rows, "repeatability": lift, "second_signal": signal},
            indent=1,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    console.print(f"Wrote {path}")


@app.command()
def car(
    year: int,
    event: Annotated[str, typer.Argument(help="Circuit/location/country, e.g. Austin")],
    session: Annotated[str, typer.Argument(help="Q, R, SQ, S or full session name")] = "Q",
    driver: Annotated[str | None, typer.Option(help="Driver code (default: whole field)")] = None,
    mass: Annotated[
        float, typer.Option(help="Assumed car mass in kg, for kW and CdA only")
    ] = 800.0,
    out: Annotated[Path, typer.Option(help="Output directory")] = Path("out"),
    cache: Annotated[Path, typer.Option(help="OpenF1 cache directory")] = Path("cache/openf1"),
    offline: bool = False,
    power_model: Annotated[
        str,
        typer.Option(
            help="auto (taper only if it predicts held-out laps better), constant or taper"
        ),
    ] = "auto",
) -> None:
    """Reverse-engineer power, drag and grip from telemetry, then check them in a lap simulator."""
    import json

    from apex.analysis.car_model import ASSUMPTIONS, grip_warning, reverse_engineer
    from apex.analysis.compare import build_track_model
    from apex.core.align import align_lap
    from apex.core.laps import classify_laps
    from apex.core.session import find_session_key, load_openf1
    from apex.sim.lapsim import sensitivities, validate

    key = find_session_key(year, event, session, cache, offline=offline)
    with console.status(f"Loading session {key}…"):
        data = load_openf1(key, cache, offline=offline)
    track, tels = build_track_model(data, classify_laps(data))
    drv = data.driver_number(driver) if driver else None
    model = reverse_engineer(track, tels, drv, power_model=power_model)
    p = model.params
    keys = [k for k in tels if drv is None or tels[k].lap.driver_number == drv]
    best = min(keys, key=lambda k: tels[k].lap.lap_duration)
    v_actual = align_lap(tels[best], track.line).channel("speed", track.grid)
    check = validate(p, track, v_actual, tels[best].lap.lap_duration)
    sens = sensitivities(p, track.grid, track.kappa)
    who = driver or "field"
    t = Table(title=f"{year} {data.meta.get('location', event)}: reverse-engineered car ({who})")
    for col in ("Quantity", "Value", "95% interval"):
        t.add_column(col, justify="right")
    t.add_row(
        "Power / mass (W/kg)", f"{p.p_eff:.0f}", f"{p.p_eff_ci[0]:.0f} to {p.p_eff_ci[1]:.0f}"
    )
    t.add_row(
        f"Power at {mass:.0f} kg (kW)",
        f"{p.power_kw(mass):.0f}",
        f"{p.p_eff_ci[0] * mass / 1000:.0f} to {p.p_eff_ci[1] * mass / 1000:.0f}",
    )
    t.add_row(
        f"Drag area at {mass:.0f} kg (m²)",
        f"{p.cda_m2(mass):.2f}",
        f"{2 * p.k_drag_ci[0] * mass / 1.2:.2f} to {2 * p.k_drag_ci[1] * mass / 1.2:.2f}",
    )
    if model.coast is not None:
        cf = model.coast
        t.add_row(
            f"Drag area from coasting at {mass:.0f} kg (m², upper bound)",
            f"{cf.cda_m2(mass):.2f}",
            f"{2 * cf.k_drag_ci[0] * mass / 1.2:.2f} to {2 * cf.k_drag_ci[1] * mass / 1.2:.2f}",
        )
        t.add_row(
            f"Drag area from coasting, free offset ({mass:.0f} kg, m²)",
            f"{cf.cda_free_m2(mass):.2f}",
            f"{2 * cf.k_drag_free_ci[0] * mass / 1.2:.2f} to "
            f"{2 * cf.k_drag_free_ci[1] * mass / 1.2:.2f}",
        )
    t.add_row(
        "Mechanical grip (g)",
        f"{p.mu_g / 9.81:.2f}",
        f"{p.mu_g_ci[0] / 9.81:.2f} to {p.mu_g_ci[1] / 9.81:.2f}",
    )
    if p.provenance.get("power_model") == "taper":
        t.add_row(
            "Power starts to fall at (km/h)",
            f"{p.v_taper * 3.6:.0f}",
            f"{p.v_taper_ci[0] * 3.6:.0f} to {p.v_taper_ci[1] * 3.6:.0f}",
        )
        t.add_row(
            "Power lost per 10 km/h above it (W/kg)",
            f"{p.taper_slope * 10 / 3.6:.0f}",
            f"{p.taper_slope_ci[0] * 10 / 3.6:.0f} to {p.taper_slope_ci[1] * 10 / 3.6:.0f}",
        )
    t.add_row("Top speed (km/h)", f"{p.v_max * 3.6:.0f}", "")
    console.print(t)
    if model.power_curve is not None:
        pc = model.power_curve
        console.print(
            f"Held-out lap error: constant power {pc.cv_rmse_constant:.3f} m/s², "
            f"taper {pc.cv_rmse_taper:.3f} m/s²; using {p.provenance.get('power_model')} power."
        )
    if model.coast is not None:
        cf = model.coast
        console.print(
            f"Coast-down drag: {cf.n_samples} samples from {cf.n_laps} laps, "
            f"{cf.speed_range_kmh[0]:.0f} to {cf.speed_range_kmh[1]:.0f} km/h."
        )
    else:
        console.print(f"[yellow]No coast-down drag: {model.coast_note}[/yellow]")
    warning = grip_warning(model.grip.points)
    if warning:
        console.print(f"[yellow]{warning}[/yellow]")
    console.print(
        f"Lap simulator check on {data.driver_code(tels[best].lap.driver_number)} lap "
        f"{tels[best].lap.lap_number}: {check.sim_lap_time:.2f} s simulated against "
        f"{check.actual_lap_time:.2f} s real ({check.error_s:+.2f} s)."
    )
    console.print("Lap time for +1%: " + ", ".join(f"{k} {v:+.3f} s" for k, v in sens.items()))
    console.print("[dim]MODEL OUTPUT. Assumptions: " + "; ".join(ASSUMPTIONS) + "[/dim]")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{year}_{event}_{session}_{who}_car.json".replace(" ", "_")
    path.write_text(
        json.dumps(
            {
                "params": p.to_dict(),
                "residual_by_speed_band": model.long.residual_by_band,
                "power_curve": None
                if model.power_curve is None
                else {
                    k: v for k, v in model.power_curve.__dict__.items() if k != "residual_by_band"
                }
                | {"residual_by_speed_band": model.power_curve.residual_by_band},
                "corners": model.grip.points.to_dict(orient="records"),
                "coast_drag": None
                if model.coast is None
                else model.coast.__dict__
                | {
                    "cda_m2": model.coast.cda_m2(mass),
                    "cda_free_m2": model.coast.cda_free_m2(mass),
                    "cda_free_ci_m2": [2 * x * mass / 1.2 for x in model.coast.k_drag_free_ci],
                    "mass_kg": mass,
                },
                "coast_note": model.coast_note,
                "grip_warning": warning,
                "lap_sim_check": check.__dict__,
                "sensitivity_s_per_pct": sens,
                "assumptions": list(ASSUMPTIONS),
                "confounders": list(model.confounders),
            },
            indent=1,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    console.print(f"Saved {path}")


@app.command()
def field(
    year: int,
    event: Annotated[str, typer.Argument(help="Circuit/location/country, e.g. Austin")],
    session: Annotated[str, typer.Argument(help="Q, R, SQ, S or full session name")] = "Q",
    out: Annotated[Path, typer.Option(help="Output directory")] = Path("out"),
    cache: Annotated[Path, typer.Option(help="OpenF1 cache directory")] = Path("cache/openf1"),
    offline: bool = False,
    power_model: Annotated[str, typer.Option(help="auto, constant or taper")] = "auto",
) -> None:
    """Reverse-engineer every car in a session and rank teams on power, drag and grip."""
    from apex.analysis.compare import build_track_model
    from apex.analysis.field import field_models, rank_with_ties
    from apex.core.laps import classify_laps
    from apex.core.session import find_session_key, load_openf1

    key = find_session_key(year, event, session, cache, offline=offline)
    with console.status(f"Loading session {key}…"):
        data = load_openf1(key, cache, offline=offline)
    track, tels = build_track_model(data, classify_laps(data))
    with console.status("Fitting every car…"):
        res = field_models(track, tels, data.drivers, power_model=power_model)
    teams = res.teams.copy()
    teams["power_rank"] = rank_with_ties(teams, "power_wkg", "power_lo", "power_hi")
    teams["drag_rank"] = rank_with_ties(teams, "drag_k", "drag_lo", "drag_hi", False)
    t = Table(title=f"{year} {data.meta.get('location', event)} {session}: teams (MODEL OUTPUT)")
    for col in ("Team", "Drivers", "W/kg", "Power rank", "Drag rank", "Grip (g)", "Top km/h"):
        t.add_column(col, justify="right")
    for r in teams.itertuples():
        t.add_row(
            str(r.team),
            str(r.drivers),
            f"{r.power_wkg:.0f} ({r.power_lo:.0f} to {r.power_hi:.0f})",
            str(r.power_rank),
            str(r.drag_rank),
            f"{r.mech_grip_g:.2f}",
            f"{r.top_speed_kmh:.0f}",
        )
    console.print(t)
    console.print(
        "[dim]Equal ranks mean the intervals overlap, so the data does not order them.[/dim]"
    )
    for code, why in res.failed.items():
        console.print(f"[yellow]No model for {code}: {why}[/yellow]")
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"{year}_{event}_{session}_field".replace(" ", "_")
    res.cars.to_csv(f"{base}_cars.csv", index=False)
    teams.to_csv(f"{base}_teams.csv", index=False)
    console.print(f"Saved {base}_cars.csv and {base}_teams.csv")


@app.command()
def strategy(
    year: Annotated[int, typer.Argument(help="Season (ignored with --demo)")] = 0,
    event: Annotated[str, typer.Argument(help="Circuit/location/country, e.g. Monza")] = "",
    session: Annotated[str, typer.Argument(help="Race or sprint: R or S")] = "R",
    pit_loss: Annotated[
        float, typer.Option(help="Pit lane time loss [s] (ASSUMED unless measured)")
    ] = 22.0,
    out_lap: Annotated[float, typer.Option(help="Out-lap warm-up penalty [s] (ASSUMED)")] = 1.5,
    sc_hazard: Annotated[float, typer.Option(help="Safety-car chance per lap (ASSUMED)")] = 0.02,
    laps: Annotated[int, typer.Option(help="Race distance; default: from the data")] = 0,
    out: Annotated[Path, typer.Option(help="Output directory")] = Path("out"),
    cache: Annotated[Path, typer.Option(help="OpenF1 cache directory")] = Path("cache/openf1"),
    offline: bool = False,
    demo: Annotated[bool, typer.Option(help="Run on a synthetic race, no network")] = False,
    backend: Annotated[
        str, typer.Option(help="python (reference), native (C++ core) or auto")
    ] = "python",
    draws: Annotated[
        int,
        typer.Option(
            help="Bootstrap tyre models for the decision under uncertainty (0: off; "
            "C++ core recommended above a few dozen)"
        ),
    ] = 0,
    pit_loss_sd: Annotated[
        float, typer.Option(help="Spread of the pit loss per stop [s] (ASSUMED)")
    ] = 0.0,
) -> None:
    """Tyre degradation, best one- and two-stop plans, pit window and safety-car value."""
    import json

    from apex.analysis.stint import (
        TyreModel,
        drop_unphysical,
        fit_tyre_model,
        pit_window,
        rank_strategies,
        safety_car_value,
        synthetic_race,
    )

    if demo:
        truth = TyreModel(
            95.0,
            {"SOFT": 0.0, "MEDIUM": 0.5, "HARD": 1.0},
            {"SOFT": 0.12, "MEDIUM": 0.06, "HARD": 0.03},
            fuel=-0.05,
        )
        table = synthetic_race(truth, drivers=20, n_laps=55, seed=3)
        title, stem = "SYNTHETIC demo race", "demo"
    else:
        from apex.analysis.pace import race_lap_table
        from apex.core.session import find_session_key, load_openf1_laps_only

        if not year or not event:
            raise typer.BadParameter("give YEAR and EVENT, or use --demo")
        key = find_session_key(year, event, session, cache, offline=offline)
        with console.status(f"Loading session {key}…"):
            data = load_openf1_laps_only(key, cache, offline=offline)
        table = race_lap_table(data)
        title = (
            f"{year} {data.meta.get('location', event)} {data.meta.get('session_name', session)}"
        )
        stem = f"{year}_{event}_{session}".replace(" ", "_")
    n = laps or int(table["lap_number"].max())
    m = fit_tyre_model(table, out_lap_penalty=out_lap)
    t = Table(title=f"{title}: tyre model from {m.n_laps} clean laps, {m.n_stints} stints")
    for col in ("Compound", "Offset (s)", "Degradation (s/lap)", "95% interval"):
        t.add_column(col, justify="right")
    for c in m.compounds:
        lo, hi = m.deg_ci[c]
        t.add_row(c, f"{m.offset[c]:+.2f}", f"{m.deg[c]:.3f}", f"{lo:.3f} to {hi:.3f}")
    console.print(t)
    console.print(f"Fuel and track evolution: {m.fuel:+.3f} s/lap")
    m, dropped = drop_unphysical(m)
    for c, d in dropped.items():
        console.print(
            f"[yellow]{c} excluded from plans: fitted degradation {d:+.3f} s/lap is negative, "
            "so its laps are confounded (track evolution, restarts or too few stints).[/yellow]"
        )
    if len(m.compounds) < 2:
        console.print("[yellow]Only one dry compound has enough laps, so no legal plan.[/yellow]")
        return
    bk = cast("Backend", backend)
    plans = rank_strategies(m, n, pit_loss, step=1, top=8, backend=bk)
    p = Table(title=f"Best plans over {n} laps (pit loss {pit_loss:.1f} s ASSUMED, MODEL OUTPUT)")
    for col in ("Plan", "Stops on lap", "Gap (s)"):
        p.add_column(col, justify="right")
    for r in plans.itertuples():
        p.add_row(r.plan, ", ".join(map(str, r.pit_laps)), f"{r.gap_s:+.1f}")
    console.print(p)
    win = pit_window(m, n, pit_loss, tolerance_s=1.0, backend=bk)
    console.print(
        f"One-stop window within 1 s of best: laps {win['window'][0]} to {win['window'][1]}"
    )
    best1 = plans[plans["stops"] == 1]
    sc = None
    if not best1.empty:
        sc = safety_car_value(
            m, best1.iloc[0]["strategy"], pit_loss, hazard_per_lap=sc_hazard, backend=bk
        )
        console.print(
            f"Safety car: {sc.p_any_safety_car:.0%} chance of at least one; reacting to it saves "
            f"{sc.value_s:.1f} s on average (used in {sc.p_used:.0%} of races)"
        )
    risk = None
    if draws > 0:
        risk = _strategy_risk(
            table, m, n, pit_loss, pit_loss_sd, out_lap, draws, bk, backtest=not demo
        )
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{stem}_strategy.json"
    payload = {
        "title": title,
        "label": "MODEL OUTPUT",
        "assumed": {"pit_loss_s": pit_loss, "out_lap_s": out_lap, "sc_hazard_per_lap": sc_hazard},
        "laps": n,
        "tyre_model": m.to_dict(),
        "plans": plans.drop(columns=["strategy"]).to_dict(orient="records"),
        "one_stop_window": list(win["window"]),
        "safety_car_value_s": sc.value_s if sc else None,
        "uncertainty": risk,
    }
    path.write_text(json.dumps(payload, indent=1, default=float) + "\n", encoding="utf-8")
    console.print(f"Wrote {path}")


def _strategy_risk(
    table: Any,
    m: Any,
    n: int,
    pit_loss: float,
    pit_loss_sd: float,
    out_lap: float,
    n_draws: int,
    bk: Backend,
    backtest: bool,
) -> dict[str, Any]:
    from apex.analysis import strategy_risk as sr
    from apex.analysis.stint import bootstrap_tyre_models

    raw = bootstrap_tyre_models(table, n_boot=n_draws, seed=1, out_lap_penalty=out_lap)
    kept, bad = sr.restrict_draws(raw, m.compounds)
    plans, times = sr.race_time_matrix(kept, n, pit_loss, backend=bk)
    times = sr.add_pit_loss_noise(plans, times, pit_loss_sd)
    dec = sr.decide(plans, times, top=8)
    t = Table(
        title=f"Plans under tyre-model uncertainty ({dec.n_draws} draws, MODEL OUTPUT)",
        caption="Loss: time behind the best plan of each draw.",
    )
    for col in ("Plan", "Stops on lap", "P(best)", "Expected loss (s)", "Bad day, 90% (s)"):
        t.add_column(col, justify="right")
    for r in dec.table.itertuples():
        t.add_row(
            r.plan,
            ", ".join(map(str, r.pit_laps)),
            f"{r.p_best:.0%}",
            f"{r.expected_regret_s:.2f}",
            f"{r.regret_p90_s:.2f}",
        )
    console.print(t)
    if bad:
        console.print(f"[dim]{bad} of {len(raw)} draws dropped for negative wear.[/dim]")
    win = sr.first_stop_window(plans, times)
    stops = ", ".join(f"{k} stop(s) {v:.0%}" for k, v in win["p_stops"].items())
    console.print(
        f"Best first stop: lap {win['median']:.0f}, 80% of draws in laps "
        f"{win['window'][0]} to {win['window'][1]} ({stops})"
    )
    out: dict[str, Any] = {
        "draws": dec.n_draws,
        "draws_dropped": bad,
        "pit_loss_sd_s": pit_loss_sd,
        "pick": dec.pick,
        "plans": dec.table.to_dict(orient="records"),
        "first_stop": win,
    }
    if backtest:
        try:
            bt = sr.backtest_stops(table, win)
        except ValueError as e:
            console.print(f"[yellow]No backtest: {e}[/yellow]")
        else:
            console.print(
                f"Backtest (in-sample: the model is fitted on this race): {bt.coverage:.0%} of "
                f"finishers made their first stop inside the window; their median first stop was "
                f"{bt.median_offset_laps:+.0f} laps from the model's; "
                f"{bt.stop_count_match:.0%} made the model's most likely number of stops."
            )
            out["backtest"] = {
                "coverage": bt.coverage,
                "median_offset_laps": bt.median_offset_laps,
                "stop_count_match": bt.stop_count_match,
                "drivers": bt.drivers.drop(columns=["in_laps"]).to_dict(orient="records"),
            }
    return out
