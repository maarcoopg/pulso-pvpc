"""LightGBMDirect: contrato, purga de etiquetas, cuantiles ordenados y aprendizaje."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from pulso.backtest.engine import run_backtest
from pulso.models.base import PREDICTION_COLUMNS, QUANTILE_COLUMNS, Forecaster
from pulso.models.lasso_ar import LassoAR
from pulso.models.lgbm import (
    CONFORMAL_DAYS,
    LightGBMDirect,
    conformal_offset,
    conformal_split,
    load_params,
    training_run_dates,
)
from tests.models import synthetic_features as sf
from tests.models.synthetic import cutoff_for, spot_frame, view

SMALL = {"n_estimators": 30, "learning_rate": 0.1, "num_leaves": 7, "min_child_samples": 5,
         "train_window_days": 120}


@pytest.fixture(scope="module")
def spot() -> pd.DataFrame:
    return spot_frame()


def _model(**kw) -> LightGBMDirect:
    return LightGBMDirect(SMALL, table_builder=sf.build_table,
                          feature_builder=sf.build_features, n_jobs=1, **kw)


def test_cumple_contrato_y_cuantiles(spot):
    run = date(2025, 6, 10)
    cutoff = cutoff_for(run)
    model = _model()
    assert isinstance(model, Forecaster)
    model.fit(view(spot, cutoff), cutoff)
    pred = model.predict(view(spot, cutoff), run, cutoff, range(2, 8))
    assert list(pred.columns) == [*PREDICTION_COLUMNS, *QUANTILE_COLUMNS]
    assert len(pred) == 6 * 24
    assert not pred[["yhat", *QUANTILE_COLUMNS]].isna().any().any()
    assert (pred["yhat_p10"] <= pred["yhat"]).all()
    assert (pred["yhat"] <= pred["yhat_p90"]).all()


def test_purga_etiquetas_no_publicadas(spot):
    run = date(2025, 6, 10)
    cutoff = cutoff_for(run)
    seen = {}

    def spy(data, run_dates, horizons, run_time_local):
        table = sf.build_table(data, run_dates, horizons)
        seen["table"] = table
        return table

    model = LightGBMDirect(SMALL, table_builder=spy, n_jobs=1)
    model.fit(view(spot, cutoff), cutoff)
    table = seen["table"]
    assert max(table["run_date"]) == date(2025, 6, 9)
    assert min(table["run_date"]) == date(2025, 2, 10)  # ventana de 120 días
    # El precio de D+1 (11-jun) se publica a las 13:00 del 10: visible; el 12-jun no.
    assert table.loc[table["target_date"] == date(2025, 6, 11), "y"].notna().all()
    assert table.loc[table["target_date"] >= date(2025, 6, 12), "y"].isna().all()


def test_ventana_creciente_empieza_tras_historial_minimo(spot):
    dates = training_run_dates(view(spot, cutoff_for(date(2025, 3, 1))),
                               cutoff_for(date(2025, 3, 1)))
    assert dates[0] == date(2025, 1, 29) and dates[-1] == date(2025, 2, 28)


def test_aprende_una_relacion_no_lineal():
    table = sf.random_table(n_days=200)
    train = table[table["run_date"] < date(2024, 6, 1)]
    test = table[table["run_date"] >= date(2024, 6, 1)]
    model = LightGBMDirect({"n_estimators": 200, "learning_rate": 0.05, "num_leaves": 15,
                            "min_child_samples": 20}, n_jobs=1)
    model.fit_table(train)
    pred = model.predict_table(test.drop(columns="y"))
    merged = pred.merge(test[["horizon", "start_utc", "y"]], on=["horizon", "start_utc"])
    mae = np.mean(np.abs(merged["y"] - merged["yhat"]))
    naive = np.mean(np.abs(merged["y"] - train["y"].median()))
    assert mae < 0.4 * naive
    coverage = ((merged["y"] >= merged["yhat_p10"]) & (merged["y"] <= merged["yhat_p90"])).mean()
    assert 0.65 < coverage < 0.95


def test_sin_cuantiles_solo_yhat():
    table = sf.random_table(n_days=60)
    model = LightGBMDirect(SMALL, quantiles=False, n_jobs=1)
    model.fit_table(table)
    pred = model.predict_table(table.drop(columns="y"))
    assert list(pred.columns) == list(PREDICTION_COLUMNS)


def test_predict_antes_de_fit_falla():
    with pytest.raises(RuntimeError):
        _model().predict_table(sf.random_table(n_days=5))


def test_params_json_tiene_ambos_modelos():
    assert {"n_estimators", "num_leaves"} <= set(load_params("lgbm"))
    assert "alpha" in load_params("lasso_ar")


def test_integracion_con_el_motor(spot):
    model = _model()
    result = run_backtest([model], {"spot_hourly": spot}, "2025-06-01", "2025-06-03",
                          refit_every_days=28)
    assert len(result) == 3 * 6 * 24
    assert np.isfinite(result["yhat"]).all()


@pytest.mark.parametrize("make", [
    lambda: LightGBMDirect(SMALL, n_jobs=1),
    lambda: LassoAR({"alpha": 0.5, "asinh_target": False, "train_window_days": 120}),
])
def test_integracion_con_features_reales_y_motor(spot, make):
    """Con ``pulso.features`` real (sin builders inyectados) y el motor de backtest."""
    model = make()
    result = run_backtest([model], {"spot_hourly": spot}, "2025-06-01", "2025-06-02")
    assert len(result) == 2 * 6 * 24
    assert np.isfinite(result["yhat"]).all()
    assert model.features and all(c.startswith("f_") for c in model.features)


class _Const:
    """Sustituto de un regresor ajustado que devuelve un valor fijo."""

    def __init__(self, value: float) -> None:
        self.value = value

    def predict(self, x):
        return np.full(len(x), self.value)


def test_cruces_conservan_p50_y_ensanchan_intervalo():
    table = sf.random_table(n_days=40)
    model = LightGBMDirect(SMALL, conformal=False, n_jobs=1)
    model.fit_table(table)
    p50 = {h: m["yhat"].predict(table.loc[table["horizon"] == h, model.features]
                                .to_numpy(dtype=float)) for h, m in model.models.items()}
    # Cruces forzados: P10 por encima del P50 en D+2; P10 > P90 en D+3.
    model.models[2]["yhat_p10"], model.models[2]["yhat_p90"] = _Const(1e4), _Const(2e4)
    model.models[3]["yhat_p10"], model.models[3]["yhat_p90"] = _Const(500.0), _Const(-500.0)
    pred = model.predict_table(table.drop(columns="y"))
    assert (pred["yhat_p10"] <= pred["yhat"]).all() and (pred["yhat"] <= pred["yhat_p90"]).all()
    for h in (2, 3):
        rows = pred[pred["horizon"] == h]
        expected = table.loc[table["horizon"] == h].assign(p50=p50[h]).sort_values("start_utc")
        np.testing.assert_allclose(rows["yhat"].to_numpy(), expected["p50"].to_numpy())
    d2, d3 = pred[pred["horizon"] == 2], pred[pred["horizon"] == 3]
    assert (d2["yhat_p10"] == d2["yhat"]).all() and (d2["yhat_p90"] == 2e4).all()
    assert (d3["yhat_p10"] == -500.0).all() and (d3["yhat_p90"] == 500.0).all()


def test_offset_conformal_corregido():
    y = np.arange(10, dtype=float)
    # Puntuación = y - 0 con lo = hi = 0; n = 10 -> nivel ceil(11 * 0.8) / 10 = 0.9.
    assert conformal_offset(np.zeros(10), np.zeros(10), y) == 9.0
    assert conformal_offset(np.zeros(4), np.zeros(4), y[:4]) == 3.0  # nivel recortado a 1


def test_reserva_conformal_sin_fuga():
    table = sf.random_table(n_days=150)
    fit_mask, cal_mask = conformal_split(table)
    run = pd.to_datetime(table["run_date"]).dt.date
    target = pd.to_datetime(table["target_date"]).dt.date
    assert run[cal_mask].nunique() == CONFORMAL_DAYS
    # Todo objetivo de entrenamiento es anterior a cualquier ejecución de la reserva.
    assert target[fit_mask].max() < run[cal_mask].min()
    assert not (fit_mask & cal_mask).any()


def _sobreajuste(n_days: int) -> pd.DataFrame:
    """Ruido de cola pesada + variables inútiles: el cuantil de LightGBM se sobreajusta."""
    table = sf.random_table(n_days=n_days, horizons=[2, 5])
    rng = np.random.default_rng(1)
    for k in range(8):
        table[f"f_ruido{k}"] = rng.normal(size=len(table))
    table["y"] = 50 + 30 * table["f_a"] + 15 * rng.standard_t(3, size=len(table))
    return table


def test_cqr_acerca_la_cobertura_a_0_8():
    table = _sobreajuste(260)
    split = date(2024, 7, 19)  # 200 días de entrenamiento, 60 de prueba
    train, test = table[table["run_date"] < split], table[table["run_date"] >= split]
    loose = {"n_estimators": 200, "learning_rate": 0.1, "num_leaves": 63,
             "min_child_samples": 5}
    coverage = {}
    for conformal in (False, True):
        model = LightGBMDirect(loose, conformal=conformal, n_jobs=1)
        model.fit_table(train)
        pred = model.predict_table(test.drop(columns="y")).merge(
            test[["horizon", "start_utc", "y"]], on=["horizon", "start_utc"])
        coverage[conformal] = ((pred["y"] >= pred["yhat_p10"])
                               & (pred["y"] <= pred["yhat_p90"])).mean()
        if conformal:
            assert set(model.calibration) == {2, 5}
            assert all(c["offset"] > 0 for c in model.calibration.values())
    assert coverage[False] < 0.72
    assert abs(coverage[True] - 0.8) < 0.05


@pytest.mark.parametrize("cls", [LightGBMDirect, LassoAR])
def test_hora_de_ejecucion_0930_se_propaga(spot, cls):
    """Con el motor a las 09:30, entrenamiento y predicción usan esa misma hora de corte."""
    from pulso import features

    calls = []

    def table(data, run_dates, horizons, *, run_time_local):
        calls.append(("table", run_time_local))
        return features.build_training_table(data, run_dates, horizons,
                                             run_time_local=run_time_local)

    def feats(data, run_date, cutoff_utc, horizons, *, run_time_local):
        calls.append(("features", run_time_local))
        return features.build_prediction_features(data, run_date, cutoff_utc, horizons,
                                                  run_time_local=run_time_local)

    params = ({**SMALL} if cls is LightGBMDirect
              else {"alpha": 0.5, "asinh_target": False, "train_window_days": 120})
    model = cls(params, table_builder=table, feature_builder=feats)
    result = run_backtest([model], {"spot_hourly": spot}, "2025-06-01", "2025-06-02",
                          run_time_local="09:30")
    assert np.isfinite(result["yhat"]).all()
    assert model.run_time_local == "09:30:00"
    assert {kind for kind, _ in calls} == {"table", "features"}
    assert {rt for _, rt in calls} == {"09:30:00"}
