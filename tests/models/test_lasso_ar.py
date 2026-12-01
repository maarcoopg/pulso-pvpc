"""LassoAR: contrato, modelos por horizonte y hora, días de 23/25 h y transformación asinh."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from pulso.models.base import PREDICTION_COLUMNS, Forecaster
from pulso.models.lasso_ar import LassoAR
from tests.models import synthetic_features as sf
from tests.models.synthetic import cutoff_for, spot_frame, value, view


@pytest.fixture(scope="module")
def spot() -> pd.DataFrame:
    return spot_frame()


def _model(**params) -> LassoAR:
    base = {"alpha": 0.01, "asinh_target": False, "train_window_days": 120}
    return LassoAR({**base, **params}, table_builder=sf.build_table,
                   feature_builder=sf.build_features)


@pytest.mark.parametrize("asinh", [False, True])
def test_contrato_y_precision_en_relacion_lineal(spot, asinh):
    run = date(2025, 6, 10)
    cutoff = cutoff_for(run)
    model = _model(asinh_target=asinh)
    assert isinstance(model, Forecaster)
    model.fit(view(spot, cutoff), cutoff)
    assert len(model.models) == 6 * 24
    pred = model.predict(view(spot, cutoff), run, cutoff, range(2, 8))
    assert list(pred.columns) == list(PREDICTION_COLUMNS)
    assert len(pred) == 6 * 24
    hours = pred["start_local"].dt.hour
    expected = [value(d, h) for d, h in zip(pred["target_date"], hours, strict=True)]
    # y = f_lag7 + 700 exactamente: el LASSO lo recupera. Con asinh la relación deja de ser
    # lineal y la tendencia sintética se extrapola peor: solo se exige error relativo < 10 %.
    error = np.abs(pred["yhat"] - expected)
    if asinh:
        assert np.max(error / np.asarray(expected)) < 0.10
    else:
        assert np.max(error) < 2


def test_dias_de_23_y_25_horas(spot):
    # 2025-10-26 tiene 25 h (objetivo D+2 desde el 24); 2025-03-30 tiene 23 h (D+2 desde el 28).
    for run, target, n in [(date(2025, 10, 24), date(2025, 10, 26), 25),
                           (date(2025, 3, 28), date(2025, 3, 30), 23)]:
        cutoff = cutoff_for(run)
        model = _model()
        model.fit(view(spot, cutoff), cutoff)
        pred = model.predict(view(spot, cutoff), run, cutoff, [2])
        assert len(pred) == n
        assert pred["target_date"].eq(target).all()
        assert np.isfinite(pred["yhat"]).all()


def test_alpha_es_obligatorio():
    # Sin validación cruzada interna: alpha sale del tuning purgado (params.json).
    with pytest.raises(ValueError, match="alpha"):
        LassoAR({"alpha": None, "asinh_target": False, "train_window_days": None})


def test_nulos_en_features_se_imputan():
    table = sf.random_table(n_days=60, horizons=[2])
    table.loc[table.index[::7], "f_a"] = np.nan
    model = LassoAR({"alpha": 0.1, "asinh_target": False, "train_window_days": None})
    model.fit_table(table)
    assert np.isfinite(model.predict_table(table.drop(columns="y"))["yhat"]).all()
