"""CLI, calendario local y metadatos reproducibles."""

import json

import pandas as pd
import pytest

from pulso.backtest import cli


@pytest.mark.parametrize("day, count", [("2024-03-31", 23), ("2024-10-27", 25)])
def test_last_complete_day_skips_incomplete_tail(day, count):
    begin = pd.Timestamp(day, tz="Europe/Madrid")
    hours = pd.date_range(begin, begin + pd.DateOffset(days=2), freq="h", inclusive="left")
    spot = pd.DataFrame({"start_utc": hours[:-1].tz_convert("UTC")})
    assert len(hours[:count]) == count
    assert cli.last_complete_day(spot) == pd.Timestamp(day)
    # A missing or duplicate hour invalidates the apparent complete day too.
    with pytest.raises(ValueError, match="completo"):
        cli.last_complete_day(spot.iloc[1:])
    with pytest.raises(ValueError, match="completo"):
        cli.last_complete_day(pd.concat([spot, spot.iloc[:1]]))


def test_cli_arguments_and_metadata(monkeypatch, tmp_path):
    captured = {}
    result = pd.DataFrame({"cutoff_utc": pd.to_datetime(["2024-03-29 08:30Z"])})

    def run(models, data, start, end, **kwargs):
        captured.update(kwargs, start=start, end=end)
        return result

    monkeypatch.setattr(cli, "read_dataset", lambda path: pd.DataFrame())
    monkeypatch.setattr(cli, "run_backtest", run)
    monkeypatch.setattr(cli, "summary_table", lambda *args: pd.DataFrame({"n": [23]}))
    monkeypatch.setattr(cli, "metric_table", lambda *args: pd.DataFrame())
    monkeypatch.setattr(cli, "OUTPUTS_DIR", tmp_path)
    monkeypatch.setattr(cli, "_git_version", lambda: "abc123")
    cli.main(
        [
            "--start-date",
            "2024-03-29",
            "--end-date",
            "2024-03-29",
            "--horizons",
            "2",
            "4",
            "--refit-every-days",
            "7",
            "--run-time-local",
            "09:30",
        ]
    )
    assert captured == {
        "start": pd.Timestamp("2024-03-29"),
        "end": pd.Timestamp("2024-03-29"),
        "horizons": [2, 4],
        "refit_every_days": 7,
        "run_time_local": "09:30",
    }
    metadata = json.loads((tmp_path / "backtest_metadata.json").read_text(encoding="utf-8"))
    assert len(metadata["models"]) == 2
    assert metadata["interval"] == {"start_date": "2024-03-29", "end_date": "2024-03-29"}
    assert metadata["cutoff"]["run_time_local"] == "09:30"
    assert metadata["git_version"] == "abc123"
    assert pd.Timestamp(metadata["run_date_utc"]).tzinfo is not None
    assert (tmp_path / "backtest_predictions.parquet").exists()
    assert (tmp_path / "backtest_summary.csv").exists()


def test_lazy_model_loading(monkeypatch):
    from types import SimpleNamespace

    calls = []

    def load(module):
        calls.append(module)
        return SimpleNamespace(LightGBMDirect=lambda: "lgbm", LassoAR=lambda: "lasso")

    monkeypatch.setattr(cli, "import_module", load)
    assert len(cli._load_models(["lag7", "persistence"])) == 2
    assert not calls
    assert cli._load_models(["lgbm", "lasso_ar"]) == ["lgbm", "lasso"]
    assert calls == ["pulso.models.lgbm", "pulso.models.lasso_ar"]


def test_missing_model_has_clear_error(monkeypatch):
    def missing(module):
        raise ModuleNotFoundError(module)

    monkeypatch.setattr(cli, "import_module", missing)
    with pytest.raises(ValueError, match="Modelo lgbm no disponible"):
        cli._load_models(["lgbm"])
