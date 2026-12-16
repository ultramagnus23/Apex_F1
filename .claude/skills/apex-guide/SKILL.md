---
name: apex-guide
description: Set up, run and test Apex_F1 (F1 performance analysis from public timing and telemetry). Use before changing code, docs or figures in this repo, or when asked to get it working.
---

# Apex_F1: working guide

## What it is

Reproducible Formula 1 performance analysis from public data (OpenF1 and FastF1). Products: race pace with calibrated intervals, ERS clipping detection, and a reverse-engineered car model and lap simulator (`apex car`, `apex field`). Every statement the code outputs is tagged OBSERVED, HYPOTHESIS, INCONCLUSIVE or UNKNOWN. Unofficial, not associated with Formula 1 companies.

## State

Phase 4 of 5 done; Phase 5 (car model, race strategy) in progress. Check open PRs before starting: PR 5 (race strategy model) and PR 6 (coast-down drag, strategy guard, README figures) were open on 16 Dec 2026. `apex/sim/` and `apex/app/` are still stubs.

## Setup

Python 3.12 exactly (`>=3.12,<3.13`) and uv.

```bash
uv sync --locked
```

## Run

```bash
uv run python examples/case_study_01.py      # offline, uses the committed fixture
uv run apex compare 2026 Austin Q ANT VER --phase 3
uv run apex pace 2025 Monza R
uv run apex ers 2026 Austin Q
```

The first non-example command downloads from OpenF1 and caches it.

## Checks CI runs (run all before pushing)

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy apex/core
uv run pytest -m "not network" --cov=apex --cov-report=term-missing
uv run python scripts/check_case_study.py
uv run python scripts/check_docs.py
uv run python scripts/build_dashboard.py --check
```

## Rules for this repo

- Never upgrade a claim's tag by hand. A claim is OBSERVED only if the stability test says so; otherwise it is INCONCLUSIVE.
- Name missing inputs (tyre temperature, fuel, ERS state, setup) as UNKNOWN rather than guessing.
- Dependencies are pinned in `pyproject.toml` and `uv.lock`; change them only with a reason in the PR.
- If a figure or number in the docs changes, regenerate it with the script that makes it; `check_docs.py` and `build_dashboard.py --check` catch drift.

## Where to look

`docs/STATUS.md`, `docs/ROADMAP.md`, `docs/METHODOLOGY.md`, `docs/VALIDATION.md`, `docs/DATA_CONTRACT.md`, `docs/ENGINEERING_TRACK.md` (the plan for F1 engineering roles), `docs/decisions/`.

## Related repos

The index of all of Chaitanya's repos, with what each does and how they connect, is at https://github.com/ultramagnus23/ultramagnus23/blob/main/.claude/skills/ultramagnus23-repos/SKILL.md.

Last checked: 16 Dec 2026. If a command here fails, trust the README and CI over this file, then fix this file in the same PR.
