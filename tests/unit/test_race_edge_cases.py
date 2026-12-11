"""Race inputs that qualifying never produces."""

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from typer.testing import CliRunner

from apex.analysis import pace
from apex.analysis.stint import TyreModel, synthetic_race
from apex.cli import app
from apex.core import session as session_mod

TRUTH = TyreModel(95.0, {"SOFT": 0.0, "MEDIUM": 0.5}, {"SOFT": 0.1, "MEDIUM": 0.05})


def test_wet_race_reports_no_tyre_model_instead_of_crashing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    wet: pd.DataFrame = synthetic_race(TRUTH).assign(compound="INTERMEDIATE")

    data = SimpleNamespace(meta={"location": "Wet GP", "session_name": "Race"})

    monkeypatch.setattr(session_mod, "find_session_key", lambda *a, **k: 1)
    monkeypatch.setattr(session_mod, "load_openf1_laps_only", lambda *a, **k: data)
    monkeypatch.setattr(pace, "race_lap_table", lambda data: wet)

    result = CliRunner().invoke(app, ["strategy", "2026", "Wet", "--out", str(tmp_path)])

    assert result.exit_code == 2, result.output
    assert "no tyre model" in result.output
    assert not list(tmp_path.glob("*.json"))
