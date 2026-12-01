"""Rival serio: LASSO autorregresivo *inspirado en* LEAR (no es una reproducción de LEAR).

Un modelo lineal con penalización L1 por horizonte (D+2..D+7) y hora de reloj de Madrid
(0..23): 6 x 24 = 144 regresiones pequeñas. Consume la misma tabla ``f_*`` que LightGBM
(``pulso.features``, construida por corte original), imputa nulos con la mediana de
entrenamiento y estandariza cada variable antes del LASSO.

En qué difiere de LEAR (Lago, Marcjasz, De Schutter y Weron, Applied Energy 293, 2021):

- **Horizonte.** LEAR pronostica el día siguiente (day-ahead) con los precios de D-1, D-2,
  D-3 y D-7. Aquí el objetivo es D+2..D+7 desde la ejecución de las 14:00 de D, así que
  los lags disponibles son otros (último día publicado, normalmente D+1, y semanas
  anteriores) y se entrena un modelo directo por horizonte.
- **Entradas.** LEAR usa los 24 precios horarios de cada día de lag y previsiones
  exógenas (carga, renovables) del día objetivo. Aquí se usan las variables compartidas
  ``f_*`` (lags de la misma hora, resúmenes diarios, calendario, demanda con retraso;
  meteo a partir de la fase 6), no la matriz completa 24 x lags.
- **Regularización.** LEAR elige ``alpha`` por hora con LARS + AIC en cada recalibración.
  Aquí ``alpha`` es fijo y obligatorio: se elige una vez en el tuning por bloques
  temporales previos al test con reentrenos purgados por publicación (``params.json``).
  No hay validación cruzada dentro de ``fit``, así que la mediana de imputación y la
  estandarización se calculan sobre la partición de entrenamiento completa sin fuga hacia
  ninguna partición de validación (una ``LassoCV`` con ``TimeSeriesSplit`` habría exigido
  Pipeline por partición y purga entre particiones, y 144 búsquedas por reentreno).
- **Transformación.** LEAR aplica la transformación asinh (estabilizadora de varianza)
  a precios de entrada y salida. Aquí es opcional y solo sobre el objetivo
  (``asinh_target``), normalizado con mediana y MAD de cada regresión.
- **Ventanas.** LEAR promedia varias ventanas de calibración (56, 84, 1092, 1456 días).
  Aquí hay una sola (``train_window_days``; None = creciente) y no hay ensemble.
- Sin cuantiles: solo devuelve ``yhat``.
"""

from __future__ import annotations

import time as _time
import warnings
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from pulso.config import MARKET_TZ
from pulso.models.base import DataBundle
from pulso.models.lgbm import (
    DEFAULT_HORIZONS,
    FeatureBuilder,
    TableBuilder,
    default_feature_builder,
    default_table_builder,
    feature_columns,
    labelled,
    load_params,
    local_run_time,
    prediction_frame,
    training_run_dates,
)

DEFAULT_LASSO_PARAMS: dict[str, Any] = {
    "alpha": 0.5,
    "asinh_target": False,
    "train_window_days": 730,
}
#: Escala de la MAD para que sea consistente con la desviación típica (normal).
_MAD_SCALE = 1.4826
#: Filas mínimas para ajustar una regresión hora-horizonte.
MIN_ROWS = 30


def _local_hour(start_utc: pd.Series) -> np.ndarray:
    return pd.to_datetime(start_utc, utc=True).dt.tz_convert(MARKET_TZ).dt.hour.to_numpy()


class _HourModel:
    """Imputación + estandarización + LASSO (+ asinh opcional) de un horizonte y hora."""

    def __init__(self, alpha: float, asinh_target: bool, seed: int) -> None:
        self.alpha, self.asinh_target, self.seed = alpha, asinh_target, seed

    def fit(self, x: np.ndarray, y: np.ndarray) -> _HourModel:
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.linear_model import Lasso

        with warnings.catch_warnings():  # columnas enteras nulas (p. ej. sin demanda)
            warnings.simplefilter("ignore", RuntimeWarning)
            self.median = np.nanmedian(x, axis=0)
        self.median = np.where(np.isfinite(self.median), self.median, 0.0)
        x = np.where(np.isfinite(x), x, self.median)
        self.mean, self.std = x.mean(axis=0), x.std(axis=0)
        self.std = np.where(self.std > 1e-12, self.std, 1.0)
        z = (x - self.mean) / self.std
        self.y_center, self.y_scale = 0.0, 1.0
        target = y
        if self.asinh_target:
            self.y_center = float(np.median(y))
            mad = float(np.median(np.abs(y - self.y_center))) * _MAD_SCALE
            self.y_scale = mad if mad > 1e-9 else max(float(np.std(y)), 1.0)
            target = np.arcsinh((y - self.y_center) / self.y_scale)
        alpha = float(self.alpha)
        if self.asinh_target:
            # alpha está en EUR/MWh; en la escala asinh se reescala con la MAD.
            alpha /= self.y_scale
        model = Lasso(alpha=alpha, max_iter=5000)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)
            self.model = model.fit(z, target)
        return self

    def predict(self, x: np.ndarray) -> np.ndarray:
        x = np.where(np.isfinite(x), x, self.median)
        out = self.model.predict((x - self.mean) / self.std)
        if self.asinh_target:
            out = np.sinh(out) * self.y_scale + self.y_center
        return out


class LassoAR:
    """LASSO autorregresivo por horizonte y hora local (ver docstring del módulo)."""

    def __init__(
        self,
        params: Mapping[str, Any] | None = None,
        *,
        name: str = "lasso_ar",
        horizons: Sequence[int] = DEFAULT_HORIZONS,
        seed: int = 42,
        table_builder: TableBuilder | None = None,
        feature_builder: FeatureBuilder | None = None,
    ) -> None:
        self.name = name
        self.params = dict(params) if params is not None else load_params("lasso_ar")
        if self.params.get("alpha") is None:
            raise ValueError(f"{name}: alpha obligatorio (se fija en el tuning, params.json)")
        self.horizons = list(horizons)
        self.seed = seed
        self._table_builder = table_builder
        self._feature_builder = feature_builder
        self.models: dict[tuple[int, int], _HourModel] = {}
        self.fallback: dict[int, _HourModel] = {}
        self.features: list[str] = []
        self.fit_seconds: float | None = None
        #: Hora local de ejecución del último ``fit`` (la de su corte).
        self.run_time_local: str | None = None

    def fit(self, data: DataBundle, cutoff_utc: pd.Timestamp) -> None:
        build = self._table_builder or default_table_builder()
        run_dates = training_run_dates(data, cutoff_utc, self.params.get("train_window_days"))
        self.run_time_local = local_run_time(cutoff_utc)
        self.fit_table(build(data, run_dates, self.horizons,
                             run_time_local=self.run_time_local))

    def _new(self) -> _HourModel:
        return _HourModel(self.params.get("alpha"), bool(self.params.get("asinh_target")),
                          self.seed)

    def fit_table(self, table: pd.DataFrame) -> None:
        start = _time.perf_counter()
        table = labelled(table).sort_values(["run_date", "start_utc"], kind="stable")
        if table.empty:
            raise ValueError(f"{self.name}: ninguna fila con objetivo publicado")
        self.features = feature_columns(table)
        hours = _local_hour(table["start_utc"])
        self.models, self.fallback = {}, {}
        for horizon in np.unique(table["horizon"].to_numpy(dtype=int)):
            in_h = table["horizon"].to_numpy(dtype=int) == horizon
            x_h = table.loc[in_h, self.features].to_numpy(dtype=float)
            y_h = table.loc[in_h, "y"].to_numpy(dtype=float)
            # Respaldo por horizonte (todas las horas) para horas con pocas filas.
            self.fallback[int(horizon)] = self._new().fit(x_h, y_h)
            for hour in np.unique(hours[in_h]):
                mask = hours[in_h] == hour
                if mask.sum() >= MIN_ROWS:
                    self.models[(int(horizon), int(hour))] = self._new().fit(
                        x_h[mask], y_h[mask]
                    )
        self.fit_seconds = _time.perf_counter() - start

    def predict(
        self,
        data: DataBundle,
        run_date: date,
        cutoff_utc: pd.Timestamp,
        horizons: Sequence[int],
    ) -> pd.DataFrame:
        build = self._feature_builder or default_feature_builder()
        return self.predict_table(build(data, run_date, cutoff_utc, list(horizons),
                                        run_time_local=local_run_time(cutoff_utc)))

    def predict_table(self, features: pd.DataFrame) -> pd.DataFrame:
        if not self.fallback:
            raise RuntimeError(f"{self.name}: predict antes de fit")
        missing = set(self.features) - set(features.columns)
        if missing:
            raise ValueError(f"{self.name}: faltan features {sorted(missing)}")
        x = features[self.features].to_numpy(dtype=float)
        horizons = features["horizon"].to_numpy(dtype=int)
        hours = _local_hour(features["start_utc"])
        yhat = np.full(len(features), np.nan)
        for horizon, hour in set(zip(horizons.tolist(), hours.tolist(), strict=True)):
            if horizon not in self.fallback:
                raise ValueError(f"{self.name}: horizonte {horizon} no entrenado")
            mask = (horizons == horizon) & (hours == hour)
            model = self.models.get((horizon, hour), self.fallback[horizon])
            yhat[mask] = model.predict(x[mask])
        return prediction_frame(features, {"yhat": yhat})
