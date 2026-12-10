"""Contrato de publicación, histórico y frontera as-of del forecast."""

from datetime import date, datetime
from typing import ClassVar

import pandas as pd
import pytest

import pulso.forecast as forecast
from pulso.backtest.engine import _expected

EXPECTED_COLUMNS = [
    "run_date", "cutoff_utc", "model", "horizon", "target_date",
    "start_utc", "start_local", "yhat", "yhat_p10", "yhat_p90",
    "pvpc_eur_mwh", "pvpc_p10", "pvpc_p90", "tariff_period",
]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 2, 15, tzinfo=forecast.MARKET_TZ)
    monkeypatch.setattr(forecast, "datetime", Clock)


@pytest.fixture
def data():
    hours = pd.date_range("2026-09-01", "2026-12-10", freq="h", tz="Europe/Madrid")
    publications = pd.DatetimeIndex([
        (stamp.normalize() - pd.DateOffset(days=1)) + pd.Timedelta(hours=13)
        for stamp in hours
    ]).tz_convert("UTC").as_unit("ns")
    spot = pd.DataFrame({
        "start_utc": hours.tz_convert("UTC"), "start_local": hours,
        "published_utc": publications, "price_es": 42.0, "y": -999.0,
    })
    meteo = spot[["start_utc", "published_utc"]].assign(wind_speed_100m=5.0)
    return {"spot_hourly": spot, "redata_demand": spot.copy(), "meteo": meteo,
            "redata_pvpc": spot.rename(columns={"price_es": "pvpc_eur_mwh"})}


@pytest.fixture
def spy(monkeypatch):
    class Model:
        name = "lgbm_meteo"
        params: ClassVar[dict] = {"n_estimators": 2}
        conformal = True
        seed = 42
        calls: ClassVar[list] = []
        kwargs: ClassVar[list] = []

        def __init__(self, **kwargs):
            self.kwargs.append(kwargs)

        def check(self, data, cutoff):
            for frame in data.values():
                assert "y" not in frame
                assert frame.published_utc.le(cutoff).all()
                if "price_es" in frame:
                    assert not frame.price_es.eq(-12345).any()
            self.calls.append(cutoff)

        def fit(self, data, cutoff):
            self.check(data, cutoff)
            data["spot_hourly"].loc[:, "price_es"] = -12345

        def predict(self, data, run_date, cutoff, horizons):
            self.check(data, cutoff)
            result = _expected(run_date, horizons)
            result["yhat"] = 42.0
            result["yhat_p10"] = 30.0
            result["yhat_p90"] = 50.0
            return result

    monkeypatch.setattr(forecast, "LightGBMDirect", Model)
    return Model


def test_exact_schema_and_published_prices(data, spy, tmp_path):
    frame, metadata = forecast.run_forecast(data, "2026-12-01")
    forecast.write_forecast(frame, metadata, tmp_path)
    for name in ["latest", "history"]:
        saved = pd.read_parquet(tmp_path / f"forecast_{name}.parquet")
        assert list(saved) == (forecast.HISTORY_COLUMNS if name == "history" else EXPECTED_COLUMNS)
        assert str(saved.start_utc.dtype) == "datetime64[ns, UTC]"
        assert str(saved.start_local.dt.tz) == "Europe/Madrid"
        assert saved.run_date.eq(date(2026, 12, 1)).all()
        assert saved.target_date.eq(saved.start_local.dt.date).all()
    assert len(frame) == 456
    assert spy.kwargs[-1] == {"use_meteo": True, "name": "lgbm_meteo"}
    assert set(frame.model) == {
        "lgbm_meteo", "persistence_last_day", "lag7_weekly", "omie_publicado",
    }
    omie = frame[frame.model.eq("omie_publicado")]
    assert omie.horizon.eq(1).all() and omie.yhat.eq(42).all()
    assert set(frame.loc[frame.model.ne("omie_publicado"), "horizon"]) == set(range(2, 8))
    assert frame.loc[frame.model.ne("lgbm_meteo"), ["yhat_p10", "yhat_p90"]].isna().all().all()
    assert metadata["omie_d1_published"] is True
    import json
    payload = json.loads((tmp_path / "forecast_latest.json").read_text(encoding="utf-8"))
    assert payload["columns"] == EXPECTED_COLUMNS
    assert len(payload["forecast"]) == len(frame)
    assert all(set(EXPECTED_COLUMNS) == set(row) for row in payload["forecast"])
    assert omie.pvpc_eur_mwh.notna().all()
    main = frame[frame.model.eq("lgbm_meteo")]
    assert main.pvpc_p10.le(main.pvpc_eur_mwh).all()
    assert main.pvpc_eur_mwh.le(main.pvpc_p90).all()


def test_boundary_no_future_publications_and_missing_omie(data, spy, caplog):
    cutoff = pd.Timestamp("2026-12-01 13:00Z")
    for frame in data.values():
        frame.loc[0, "published_utc"] = cutoff
        frame.loc[1, "published_utc"] = cutoff + pd.Timedelta(nanoseconds=1)
        frame.loc[1, "price_es"] = -12345
    # Falta una hora de D+1 al corte: no publicar un día parcial como conocido.
    tomorrow = data["spot_hourly"].start_local.dt.date.eq(date(2026, 12, 2))
    data["spot_hourly"].loc[data["spot_hourly"].index[tomorrow][0], "published_utc"] = (
        cutoff + pd.Timedelta(seconds=1)
    )
    frame, metadata = forecast.run_forecast(data, "2026-12-01")
    assert spy.calls == [cutoff, cutoff]
    assert len(frame) == 432
    assert "omie_publicado" not in set(frame.model)
    assert metadata["omie_d1_published"] is False
    assert metadata["warnings"] and "OMIE D+1" in caplog.text
    for stats in metadata["data_until"].values():
        assert pd.Timestamp(stats["published_utc"]) <= cutoff
    assert metadata["data_until"]["redata_demand"]["published_utc"] == cutoff.isoformat()


def test_history_replaces_day_and_retains_other_days(data, spy, tmp_path):
    first, meta = forecast.run_forecast(data, "2026-11-30")
    forecast.write_forecast(first, meta, tmp_path)
    old = pd.read_parquet(tmp_path / "forecast_history.parquet")
    for column in ("start_utc", "start_local", "cutoff_utc"):
        old[column] = old[column].dt.as_unit("us")
    old.to_parquet(tmp_path / "forecast_history.parquet", index=False)
    current, meta = forecast.run_forecast(data, "2026-12-01")
    forecast.write_forecast(current, meta, tmp_path)
    forecast.write_forecast(current, meta, tmp_path)
    history = pd.read_parquet(tmp_path / "forecast_history.parquet")
    assert len(history) == len(first) + len(current)
    assert not history.duplicated(["run_date", "model", "start_utc"]).any()
    # Reejecutar a otra hora elimina también las filas D+1 de la emisión anterior.
    replacement, meta = forecast.run_forecast(data, "2026-12-01", "12:00")
    replacement["yhat"] += 1
    forecast.write_forecast(replacement, meta, tmp_path)
    history = pd.read_parquet(tmp_path / "forecast_history.parquet")
    pd.testing.assert_frame_equal(history[history.run_date.eq(date(2026, 11, 30))]
                                  .reset_index(drop=True)[EXPECTED_COLUMNS], first)
    pd.testing.assert_frame_equal(history[history.run_date.eq(date(2026, 12, 1))]
                                  .reset_index(drop=True)[EXPECTED_COLUMNS], replacement)


def test_pvpc_optional_when_fit_fails(data, spy, tmp_path):
    reference, _ = forecast.run_forecast(data, "2026-12-01")
    data["redata_pvpc"] = data["redata_pvpc"].iloc[0:0]
    frame, metadata = forecast.run_forecast(data, "2026-12-01")
    forecast.write_forecast(frame, metadata, tmp_path)
    saved = pd.read_parquet(tmp_path / "forecast_latest.parquet")
    assert list(saved) == EXPECTED_COLUMNS
    assert any(w.startswith("PVPC no estimado:") for w in metadata["warnings"])
    assert frame[["pvpc_eur_mwh", "pvpc_p10", "pvpc_p90"]].isna().all().all()
    spot_cols = ["model", "horizon", "start_utc", "yhat", "yhat_p10", "yhat_p90"]
    pd.testing.assert_frame_equal(frame[spot_cols], reference[spot_cols])
    assert metadata["omie_d1_published"] is True


@pytest.mark.parametrize("day,expected", [("2026-03-27", 23), ("2026-10-23", 25)])
def test_dst_targets(data, spy, day, expected):
    # Mover el histórico conservando las horas reales del calendario local.
    hours = pd.date_range(pd.Timestamp(day) - pd.Timedelta(days=70),
                          pd.Timestamp(day), freq="h", tz="Europe/Madrid")
    spot = pd.DataFrame({"start_utc": hours.tz_convert("UTC"), "start_local": hours,
                         "published_utc": hours.tz_convert("UTC"), "price_es": 42.0})
    meteo = spot[["start_utc", "published_utc"]].assign(wind_speed_100m=5.0)
    frame, _ = forecast.run_forecast({"spot_hourly": spot, "meteo": meteo,
         "redata_pvpc": spot.rename(columns={"price_es": "pvpc_eur_mwh"})}, day)
    assert len(frame[frame.model.eq("lgbm_meteo") & frame.horizon.eq(2)]) == expected


def test_cli(data, spy, tmp_path, monkeypatch):
    from pulso.forecast import __main__ as cli
    from tests.features.test_meteo import meteo_frame

    meteo = meteo_frame("2026-11-01", "2026-12-10")
    monkeypatch.setattr(
        cli, "read_dataset",
        lambda path: (meteo if path == cli.METEO_DIR else
                      data["redata_pvpc"] if path == cli.PVPC_DIR else data["spot_hourly"]),
    )
    monkeypatch.setattr(cli, "write_forecast",
                        lambda frame, meta: forecast.write_forecast(frame, meta, tmp_path))
    cli.main(["--run-date", "2026-12-01", "--run-time-local", "12:00"])
    import json

    meta = json.loads((tmp_path / "forecast_latest.json").read_text(encoding="utf-8"))
    assert meta["run_date"] == "2026-12-01"
    assert meta["cutoff_utc"] == "2026-12-01T11:00:00+00:00"
    assert not meta["omie_d1_published"]
    assert meta["main_model"] == "lgbm_meteo" and meta["model_version"].startswith("v2-")
    assert meta["data_until"]["meteo"]["published_utc"] <= meta["cutoff_utc"]


@pytest.mark.parametrize("meteo", [None, "empty", "unpublished"])
def test_missing_meteo_fails_loudly(data, spy, meteo):
    if meteo is None:
        del data["meteo"]
    elif meteo == "empty":
        data["meteo"] = data["meteo"].iloc[:0]
    else:
        data["meteo"]["published_utc"] = pd.Timestamp("2030-01-01", tz="UTC")
    with pytest.raises(ValueError, match="lgbm_meteo"):
        forecast.run_forecast(data, "2026-12-01")
    assert not spy.calls


def test_cli_without_meteo_fails(data, spy, monkeypatch):
    from pulso.forecast import __main__ as cli

    monkeypatch.setattr(
        cli, "read_dataset",
        lambda path: pd.DataFrame() if path == cli.METEO_DIR else data["spot_hourly"],
    )
    with pytest.raises(ValueError, match="meteo"):
        cli.main(["--run-date", "2026-12-01"])


def test_future_cutoff(data, spy, tmp_path, monkeypatch):
    class BeforeCutoff(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, 13, 59, tzinfo=forecast.MARKET_TZ)
    monkeypatch.setattr(forecast, "datetime", BeforeCutoff)
    with pytest.raises(ValueError, match="--allow-future"):
        forecast.run_forecast(data, "2026-12-01")
    assert not spy.calls
    old, meta = forecast.run_forecast(data, "2026-11-30")
    forecast.write_forecast(old, meta, tmp_path)
    history = (tmp_path / "forecast_history.parquet").read_bytes()
    frame, meta = forecast.run_forecast(data, "2026-12-01", allow_future=True)
    forecast.write_forecast(frame, meta, tmp_path)
    import json
    saved = json.loads((tmp_path / "forecast_latest.json").read_text(encoding="utf-8"))
    assert saved["future_cutoff"] and saved["allow_future"]
    assert (tmp_path / "forecast_history.parquet").read_bytes() == history


def test_old_history_schema(data, spy, tmp_path, monkeypatch):
    monkeypatch.setattr(forecast, "_git_version", lambda: None)
    old, _ = forecast.run_forecast(data, "2026-11-30")
    old.drop(columns=["yhat_p10", "yhat_p90"]).to_parquet(
        tmp_path / "forecast_history.parquet", index=False)
    frame, meta = forecast.run_forecast(data, "2026-12-01")
    forecast.write_forecast(frame, meta, tmp_path)
    history = pd.read_parquet(tmp_path / "forecast_history.parquet")
    assert list(history) == forecast.HISTORY_COLUMNS
    assert history.loc[history.run_date.eq(date(2026, 11, 30)), "params_hash"].isna().all()
    assert meta["model_version"] == "v2-" + meta["params_hash"][:12]
    current = history.loc[history.run_date.eq(date(2026, 12, 1))]
    assert current.params_hash.eq(meta["params_hash"]).all()


@pytest.mark.parametrize("failure", ["json", "serialize", "stage", "replace"])
def test_failed_write_preserves_files(data, spy, tmp_path, monkeypatch, failure):
    frame, meta = forecast.run_forecast(data, "2026-12-01")
    forecast.write_forecast(frame, meta, tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    frame["yhat"] += 1
    if failure == "json":
        meta["bad"] = float("nan")
    else:
        owner, attr = {"serialize": (pd.DataFrame, "to_parquet"),
                       "stage": (forecast.os, "fsync"),
                       "replace": (forecast.os, "replace")}[failure]
        original = getattr(owner, attr)
        calls = 0
        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected failure")
            return original(*args, **kwargs)
        monkeypatch.setattr(owner, attr, fail_second)
    with pytest.raises((ValueError, OSError)):
        forecast.write_forecast(frame, meta, tmp_path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_real_lightgbm_smoke(tmp_path, monkeypatch):
    import numpy as np

    from pulso.features import meteo_publication
    from pulso.models.lgbm import LightGBMDirect
    from tests.features.test_meteo import meteo_frame
    from tests.models.synthetic import spot_frame

    params = {"n_estimators": 2, "num_leaves": 3, "min_child_samples": 5,
              "train_window_days": 10}
    monkeypatch.setattr(forecast, "LightGBMDirect",
                        lambda **kwargs: LightGBMDirect(params, n_jobs=1, **kwargs))
    spot = spot_frame(date(2025, 1, 1), date(2025, 2, 16))
    meteo = meteo_publication(meteo_frame("2024-12-25", "2025-02-25"))
    frame, meta = forecast.run_forecast({"spot_hourly": spot, "meteo": meteo,
         "redata_pvpc": spot.rename(columns={"price_es": "pvpc_eur_mwh"})}, "2025-02-15")
    forecast.write_forecast(frame, meta, tmp_path)
    assert len(frame) == 456
    assert np.isfinite(frame.yhat).all()
    pred = frame[frame.model.eq("lgbm_meteo")]
    assert pred.yhat_p10.le(pred.yhat).all()
    assert pred.yhat.le(pred.yhat_p90).all()


def test_publish_order(data, spy, tmp_path, monkeypatch):
    frame, meta = forecast.run_forecast(data, "2026-12-01")
    original = forecast.os.replace
    targets = []
    def record(source, target):
        targets.append(target.name)
        original(source, target)
    monkeypatch.setattr(forecast.os, "replace", record)
    forecast.write_forecast(frame, meta, tmp_path)
    assert targets == ["forecast_history.parquet", "forecast_latest.parquet",
                       "forecast_latest.json"]


def _pasados(inicio: str, fin: str, ruido: float, semilla: int = 1) -> pd.DataFrame:
    import numpy as np

    rng = np.random.default_rng(semilla)
    filas = []
    for run in pd.date_range(inicio, fin, freq="D"):
        for h in range(2, 8):
            t = (run + pd.Timedelta(days=h)).date()
            horas = pd.date_range(pd.Timestamp(t, tz="Europe/Madrid"), periods=24, freq="h")
            filas.append(pd.DataFrame({
                "origen": "backtest", "run_date": run.date(), "target_date": t, "horizon": h,
                "start_utc": horas.tz_convert("UTC"), "yhat": 42 + rng.normal(0, ruido, 24),
                "yhat_p10": 0.0, "yhat_p90": 100.0,
            }))  # fmt: skip
    return pd.concat(filas, ignore_index=True)


def test_banda_adaptativa_con_pronosticos_pasados(data, spy):
    frame, metadata = forecast.run_forecast(data, "2026-12-01", pasados=_pasados(
        "2026-09-01", "2026-11-29", 3.0))  # fmt: skip
    assert metadata["banda"]["metodo"] == "adaptativa"
    main = frame[frame.model.eq("lgbm_meteo")]
    ancho = main.yhat_p90 - main.yhat_p10
    assert ancho.max() < 20  # la del modelo (30..50) era 20; el error reciente es ~3
    assert main.yhat_p10.le(main.yhat).all() and main.yhat.le(main.yhat_p90).all()
    assert main.pvpc_p10.le(main.pvpc_eur_mwh).all()
    # pronósticos cuyos objetivos aún no tienen precio al corte no cambian nada
    futuros = _pasados("2026-11-30", "2026-12-08", 500.0, semilla=2)
    _, meta2 = forecast.run_forecast(data, "2026-12-01", pasados=pd.concat(
        [_pasados("2026-09-01", "2026-11-29", 3.0), futuros]))  # fmt: skip
    assert meta2["banda"] == metadata["banda"]


def test_sin_pasados_se_publica_la_franja_conformal(data, spy):
    frame, metadata = forecast.run_forecast(data, "2026-12-01")
    assert metadata["banda"] == {"metodo": "conformal"}
    main = frame[frame.model.eq("lgbm_meteo")]
    assert main.yhat_p10.eq(30).all() and main.yhat_p90.eq(50).all()
