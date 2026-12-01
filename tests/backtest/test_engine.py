"""Contrato del motor: publicación, calendario local y validación estricta."""

from datetime import timedelta

import pandas as pd
import pytest

from pulso.backtest import run_backtest

TZ = "Europe/Madrid"


def bundle(start="2024-01-01", end="2025-01-10"):
    hours = pd.date_range(start, end, freq="h", tz=TZ, inclusive="left")
    return {"spot_hourly": pd.DataFrame({
        "start_utc": hours.tz_convert("UTC"), "start_local": hours,
        "published_utc": hours.tz_convert("UTC") - pd.Timedelta(days=1),
        "price_es": 42.0,
    })}


class Spy:
    name = "spy"

    def __init__(self, defect=None):
        self.fits = []
        self.calls = []
        self.defect = defect

    def fit(self, data, cutoff_utc):
        self.fits.append(cutoff_utc)
        self.check(data, cutoff_utc)
        # Mutar la vista de entrenamiento no debe contaminar predict ni otros modelos.
        data["spot_hourly"].loc[:, "price_es"] = -999

    def check(self, data, cutoff):
        for frame in data.values():
            assert "y" not in frame
            if not frame.empty:
                assert frame["published_utc"].le(cutoff).all()
        assert data["spot_hourly"]["price_es"].eq(42).all()

    def predict(self, data, run_date, cutoff_utc, horizons):
        self.check(data, cutoff_utc)
        self.calls.append((cutoff_utc, data))
        rows = []
        for horizon in horizons:
            target = run_date + timedelta(days=horizon)
            hours = pd.date_range(
                pd.Timestamp(target, tz=TZ),
                pd.Timestamp(target + timedelta(days=1), tz=TZ),
                freq="h", inclusive="left",
            )
            rows.append(pd.DataFrame({
                "start_utc": hours.tz_convert("UTC"), "start_local": hours,
                "target_date": target, "horizon": horizon, "yhat": 40.0,
            }))
        result = pd.concat(rows, ignore_index=True)
        if self.defect == "missing":
            return result.iloc[1:]
        if self.defect == "duplicate":
            return pd.concat([result, result.iloc[:1]])
        if self.defect == "column":
            return result.drop(columns="horizon")
        if self.defect == "nan":
            result.loc[0, "yhat"] = float("nan")
        if self.defect == "inf":
            result.loc[0, "yhat"] = float("inf")
        if self.defect == "date":
            result.loc[0, "target_date"] = run_date
        if self.defect == "local":
            result.loc[0, "start_local"] += pd.Timedelta(hours=1)
        return result


@pytest.mark.parametrize(("run", "count"), [("2024-03-29", 23), ("2024-10-25", 25)])
def test_dst(run, count):
    result = run_backtest([Spy()], bundle(), run, run, horizons=[2])
    assert len(result) == count
    assert result["start_utc"].is_unique
    assert result["y"].eq(42).all()
    assert result["yhat"].eq(40).all()


def test_publication_boundary_each_dataset_and_refit():
    data = bundle()
    cutoff = pd.Timestamp("2024-03-30 14:00", tz=TZ).tz_convert("UTC")
    for name in ("redata_demand", "redata_pvpc"):
        data[name] = pd.DataFrame({
            "published_utc": [cutoff, cutoff + pd.Timedelta(nanoseconds=1)],
            "start_utc": [cutoff, cutoff],
            "value": [1, 999],
        })
    data["spot_hourly"]["y"] = 999
    model = Spy()
    run_backtest([model], data, "2024-03-30", "2024-04-02", horizons=[2], refit_every_days=2)
    assert len(model.fits) == 2
    assert [cut.hour for cut, _ in model.calls] == [13, 12, 12, 12]
    for name in ("redata_demand", "redata_pvpc"):
        assert model.calls[0][1][name]["value"].tolist() == [1]
        assert model.calls[1][1][name]["value"].tolist() == [1, 999]
    assert data["spot_hourly"]["price_es"].eq(42).all()


@pytest.mark.parametrize(
    "defect", ["missing", "duplicate", "column", "nan", "inf", "date", "local"],
)
def test_rejects_bad_prediction(defect):
    with pytest.raises(ValueError, match="spy, ejecución"):
        run_backtest([Spy(defect)], bundle(), "2024-03-29", "2024-03-29")


def test_missing_actual_is_error():
    data = bundle(end="2024-03-31")
    with pytest.raises(ValueError, match="Reales ausentes"):
        run_backtest([Spy()], data, "2024-03-29", "2024-03-29")


def test_unknown_publication_is_error():
    data = bundle()
    data["spot_hourly"].loc[0, "published_utc"] = pd.NaT
    with pytest.raises(ValueError, match="timestamps nulos"):
        run_backtest([Spy()], data, "2024-03-29", "2024-03-29")


def test_independent_models_and_all_default_horizons():
    first, second = Spy(), Spy()
    second.name = "second"
    result = run_backtest([first, second], bundle(), "2024-03-29", "2024-03-29")
    assert len(result) == 2 * (23 + 5 * 24)
    assert set(result["horizon"]) == set(range(2, 8))


@pytest.mark.parametrize("kwargs", [{"horizons": []}, {"horizons": [2, 2]},
                                      {"horizons": [1]}, {"refit_every_days": 0}])
def test_invalid_arguments(kwargs):
    with pytest.raises(ValueError):
        run_backtest([Spy()], bundle(), "2024-03-29", "2024-03-29", **kwargs)


def test_missing_actual_fails_before_any_model_call():
    data = bundle()
    frame = data["spot_hourly"]
    missing = pd.Timestamp("2024-04-04 12:00", tz=TZ).tz_convert("UTC")
    data["spot_hourly"] = frame.loc[frame["start_utc"].ne(missing)]
    model = Spy()
    with pytest.raises(ValueError, match="Reales ausentes: 1 horas"):
        run_backtest([model], data, "2024-03-29", "2024-04-02", horizons=[2])
    assert model.fits == []
    assert model.calls == []


@pytest.mark.parametrize("method", ["fit", "predict"])
def test_model_errors_include_context(method):
    model = Spy()
    original = LookupError("broken")

    def fail(*args):
        raise original

    setattr(model, method, fail)
    with pytest.raises(RuntimeError, match="spy, ejecución 2024-03-29: broken") as caught:
        run_backtest([model], bundle(), "2024-03-29", "2024-03-29", horizons=[2])
    assert caught.value.__cause__ is original


def test_extra_prediction_columns_are_ignored():
    class Extra(Spy):
        def predict(self, *args):
            return super().predict(*args).assign(y=-999, extra="ignored")

    result = run_backtest([Extra()], bundle(), "2024-03-29", "2024-03-29", horizons=[2])
    assert result["y"].eq(42).all()
    assert "extra" not in result


def test_publication_ties_ordered_by_start_stably():
    data = bundle()
    cutoff = pd.Timestamp("2024-03-29 12:00Z")
    data["other"] = pd.DataFrame({
        "published_utc": [cutoff] * 3,
        "start_utc": [cutoff + pd.Timedelta(hours=1), cutoff, cutoff],
        "value": [3, 1, 2],
    })
    model = Spy()
    run_backtest([model], data, "2024-03-29", "2024-03-29", horizons=[2])
    assert model.calls[0][1]["other"]["value"].tolist() == [1, 2, 3]
