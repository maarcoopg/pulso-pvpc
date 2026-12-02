"""Modelo principal: 6 LightGBM directos (uno por horizonte D+2..D+7) con cuantiles.

Por horizonte se entrenan tres modelos con los mismos hiperparámetros: P50 (objetivo L1,
es ``yhat``), P10 y P90 (objetivo ``quantile``). Las variables las construye
``pulso.features`` por *corte original*: cada fila de entrenamiento (fecha de ejecución D,
horizonte h, hora) usa la vista as-of de su propio corte D 14:00. Este módulo solo consume
columnas numéricas ``f_*``.

Anti-fuga: ``fit`` recibe la vista ya filtrada por el motor (``published_utc <= cutoff``),
así que el objetivo ``y`` de los días aún no publicados sale NaN y esas filas se descartan
(etiquetas purgadas). Las fechas de ejecución de entrenamiento terminan el día anterior al
corte, por lo que ninguna fila puede ser del propio día de ejecución.

Intervalo P10-P90 con calibración conformal (CQR, Romano et al. 2019) por horizonte: en
``fit_table`` se reservan las últimas ``CONFORMAL_DAYS`` fechas de ejecución con etiqueta
publicada, se entrenan P10/P90 con las filas cuyo objetivo es anterior a esa reserva, se
puntúa ``max(P10 - y, y - P90)`` en la reserva y se guarda su cuantil corregido
``ceil((n + 1) * 0.8) / n``. Después se entrena el modelo final con todo y en ``predict`` se
ensancha (o estrecha, si sale negativo) el intervalo con ese ajuste. Solo usa la tabla que
recibe ``fit_table``, ya purgada al corte: nada del futuro.

Los hiperparámetros salen de ``params.json`` (congelados por ``pulso.models.tuning``).
"""

from __future__ import annotations

import json
import time as _time
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from pulso.config import MARKET_TZ
from pulso.models.base import PREDICTION_COLUMNS, QUANTILE_COLUMNS, DataBundle

PARAMS_PATH = Path(__file__).with_name("params.json")
FEATURE_PREFIX = "f_"
#: Variables meteorológicas opcionales; solo las usa quien lo pide (ablación limpia).
METEO_PREFIX = "f_meteo_"
SPOT_DATASET = "spot_hourly"
#: Días iniciales del histórico sin fila de entrenamiento (los lags aún no existen).
MIN_HISTORY_DAYS = 28
#: Columnas clave de las tablas de ``pulso.features``.
KEY_COLUMNS = ("run_date", "horizon", "start_utc", "start_local", "target_date")
DEFAULT_HORIZONS: tuple[int, ...] = tuple(range(2, 8))
#: Días de fechas de ejecución reservados para la calibración conformal.
CONFORMAL_DAYS = 56
#: Filas mínimas (entrenamiento y reserva) para calibrar un horizonte; si no, ajuste 0.
CONFORMAL_MIN_ROWS = 200
#: Cobertura nominal del intervalo P10-P90.
TARGET_COVERAGE = 0.8

#: Los builders reciben además el keyword ``run_time_local`` ("HH:MM:SS" de Madrid).
TableBuilder = Callable[..., pd.DataFrame]
FeatureBuilder = Callable[..., pd.DataFrame]

DEFAULT_LGBM_PARAMS: dict[str, Any] = {
    "n_estimators": 400,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 50,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "reg_lambda": 1.0,
    "train_window_days": None,
}


# --- Utilidades compartidas con lasso_ar y tuning ----------------------------------------


def load_params(section: str, path: Path = PARAMS_PATH) -> dict[str, Any]:
    """Hiperparámetros congelados de ``section`` ("lgbm" o "lasso_ar") en ``params.json``."""
    with path.open(encoding="utf-8") as fh:
        return dict(json.load(fh)[section]["params"])


def default_table_builder() -> TableBuilder:
    from pulso.features import build_training_table  # import diferido: módulo de Codex

    return build_training_table


def default_feature_builder() -> FeatureBuilder:
    from pulso.features import build_prediction_features

    return build_prediction_features


def feature_columns(table: pd.DataFrame, include_meteo: bool = False) -> list[str]:
    """Columnas ``f_*`` en orden de aparición (sin ``f_meteo_*`` salvo ``include_meteo``)."""
    cols = [
        c for c in table.columns
        if str(c).startswith(FEATURE_PREFIX)
        and (include_meteo or not str(c).startswith(METEO_PREFIX))
    ]
    if not cols:
        raise ValueError("Tabla de features sin columnas f_*")
    return cols


def cutoff_local_date(cutoff_utc: pd.Timestamp) -> date:
    return pd.Timestamp(cutoff_utc).tz_convert(MARKET_TZ).date()


def local_run_time(cutoff_utc: pd.Timestamp) -> str:
    """Hora local de Madrid del corte (``"HH:MM:SS"``), la misma que usa el motor."""
    return pd.Timestamp(cutoff_utc).tz_convert(MARKET_TZ).time().isoformat()


def training_run_dates(
    data: DataBundle, cutoff_utc: pd.Timestamp, window_days: int | None = None
) -> list[date]:
    """Fechas de ejecución de entrenamiento visibles en ``cutoff_utc``.

    Desde el primer día spot + ``MIN_HISTORY_DAYS`` (o ``window_days`` antes del corte,
    si es más tarde) hasta el día anterior al corte. Las etiquetas aún no publicadas se
    purgan después (``y`` NaN).
    """
    spot = data[SPOT_DATASET]
    if spot.empty:
        raise ValueError("Vista spot_hourly vacía: no hay con qué entrenar")
    first_day = (
        pd.to_datetime(spot["start_utc"], utc=True).min().tz_convert(MARKET_TZ).date()
    )
    last = cutoff_local_date(cutoff_utc) - timedelta(days=1)
    first = first_day + timedelta(days=MIN_HISTORY_DAYS)
    if window_days is not None:
        first = max(first, last - timedelta(days=int(window_days) - 1))
    if first > last:
        raise ValueError("Histórico insuficiente para entrenar")
    return [d.date() for d in pd.date_range(first, last, freq="D")]


def labelled(table: pd.DataFrame) -> pd.DataFrame:
    """Filas con objetivo conocido (descarta etiquetas no publicadas)."""
    if "y" not in table:
        raise ValueError("Tabla de entrenamiento sin columna y")
    y = pd.to_numeric(table["y"], errors="coerce")
    return table[np.isfinite(y.to_numpy(dtype=float))].reset_index(drop=True)


def prediction_frame(features: pd.DataFrame, columns: Mapping[str, np.ndarray]) -> pd.DataFrame:
    """Salida con ``PREDICTION_COLUMNS`` (+ cuantiles si se pasan) a partir de las claves."""
    out = features[["start_utc", "start_local", "target_date", "horizon"]].copy()
    for name, values in columns.items():
        out[name] = np.asarray(values, dtype=float)
    out["target_date"] = pd.to_datetime(out["target_date"]).dt.date
    out["horizon"] = out["horizon"].astype(int)
    ordered = [*PREDICTION_COLUMNS, *(c for c in QUANTILE_COLUMNS if c in out)]
    return out[ordered].sort_values(["horizon", "start_utc"]).reset_index(drop=True)


def conformal_split(
    table: pd.DataFrame, days: int = CONFORMAL_DAYS
) -> tuple[np.ndarray, np.ndarray]:
    """Máscaras (entrenamiento, reserva) para calibrar con filas ya etiquetadas.

    Reserva: fechas de ejecución desde ``split = última ejecución etiquetada - days + 1``.
    Entrenamiento: objetivos anteriores a ``split``, así que toda etiqueta usada para
    entrenar ya estaba publicada al emitir cualquier pronóstico de la reserva.
    """
    run = pd.to_datetime(table["run_date"]).dt.date
    target = pd.to_datetime(table["target_date"]).dt.date
    split = max(run) - timedelta(days=days - 1)
    return (target < split).to_numpy(), (run >= split).to_numpy()


def conformal_offset(lo: np.ndarray, hi: np.ndarray, y: np.ndarray,
                     coverage: float = TARGET_COVERAGE) -> float:
    """Cuantil corregido de ``max(lo - y, y - hi)`` (CQR, muestra finita)."""
    scores = np.maximum(lo - y, y - hi)
    n = len(scores)
    level = min(1.0, float(np.ceil((n + 1) * coverage) / n))
    return float(np.quantile(scores, level, method="higher"))


def ordered_interval(
    yhat: np.ndarray, lo: np.ndarray, hi: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """P10/P90 ordenados y ensanchados para contener el P50 (que no se toca)."""
    lo, hi = np.minimum(lo, hi), np.maximum(lo, hi)
    return np.minimum(lo, yhat), np.maximum(hi, yhat)


# --- Modelo ---------------------------------------------------------------------------------


class LightGBMDirect:
    """LightGBM directo por horizonte con P10/P50/P90.

    ``params`` (si no se pasa, se lee de ``params.json``) admite los argumentos de
    ``lightgbm.LGBMRegressor`` más ``train_window_days`` (None = ventana creciente).
    ``quantiles=False`` entrena solo el P50 (lo usa el tuning para ir más rápido) y
    ``conformal=False`` desactiva la calibración CQR del intervalo. ``use_meteo=True`` añade
    las columnas ``f_meteo_*`` (exige que la tabla las traiga); por defecto se excluyen.
    """

    QUANTILE_ALPHAS: ClassVar[dict[str, float]] = {"yhat_p10": 0.1, "yhat_p90": 0.9}

    def __init__(
        self,
        params: Mapping[str, Any] | None = None,
        *,
        quantiles: bool = True,
        conformal: bool = True,
        name: str = "lgbm_direct",
        horizons: Sequence[int] = DEFAULT_HORIZONS,
        seed: int = 42,
        n_jobs: int = -1,
        table_builder: TableBuilder | None = None,
        feature_builder: FeatureBuilder | None = None,
        use_meteo: bool = False,
    ) -> None:
        self.name = name
        self.use_meteo = use_meteo
        self.params = dict(params) if params is not None else load_params("lgbm")
        self.quantiles = quantiles
        self.conformal = conformal
        self.horizons = list(horizons)
        self.seed = seed
        self.n_jobs = n_jobs
        self._table_builder = table_builder
        self._feature_builder = feature_builder
        self.models: dict[int, dict[str, Any]] = {}
        self.features: list[str] = []
        #: Ajuste CQR por horizonte: {"offset", "n_calibration", "coverage_raw"}.
        self.calibration: dict[int, dict[str, float]] = {}
        self.fit_seconds: float | None = None
        #: Hora local de ejecución del último ``fit`` (la de su corte).
        self.run_time_local: str | None = None

    # -- entrenamiento
    def _regressor(self, objective: str, alpha: float | None = None):
        from lightgbm import LGBMRegressor

        kwargs = {k: v for k, v in self.params.items() if k != "train_window_days"}
        if alpha is not None:
            kwargs["alpha"] = alpha
        return LGBMRegressor(
            objective=objective, random_state=self.seed, n_jobs=self.n_jobs,
            verbose=-1, **kwargs,
        )

    def fit(self, data: DataBundle, cutoff_utc: pd.Timestamp) -> None:
        build = self._table_builder or default_table_builder()
        run_dates = training_run_dates(data, cutoff_utc, self.params.get("train_window_days"))
        self.run_time_local = local_run_time(cutoff_utc)
        table = build(data, run_dates, self.horizons, run_time_local=self.run_time_local)
        self.fit_table(table)

    def fit_table(self, table: pd.DataFrame) -> None:
        """Entrena desde una tabla ya construida (filas con ``y`` NaN se descartan)."""
        start = _time.perf_counter()
        table = labelled(table)
        if table.empty:
            raise ValueError(f"{self.name}: ninguna fila con objetivo publicado")
        self.features = feature_columns(table, include_meteo=self.use_meteo)
        if self.use_meteo and not any(c.startswith(METEO_PREFIX) for c in self.features):
            raise ValueError(f"{self.name}: sin columnas {METEO_PREFIX}* (¿falta meteo?)")
        self.models = {}
        self.calibration = (
            self._calibrate(table) if self.quantiles and self.conformal else {}
        )
        for horizon, rows in table.groupby("horizon"):
            x = rows[self.features].to_numpy(dtype=float)
            y = rows["y"].to_numpy(dtype=float)
            fitted = {"yhat": self._regressor("l1").fit(x, y)}
            if self.quantiles:
                for column, alpha in self.QUANTILE_ALPHAS.items():
                    fitted[column] = self._regressor("quantile", alpha).fit(x, y)
            self.models[int(horizon)] = fitted
        self.fit_seconds = _time.perf_counter() - start

    def _calibrate(self, table: pd.DataFrame) -> dict[int, dict[str, float]]:
        """Ajuste CQR por horizonte con una reserva temporal de la propia tabla."""
        fit_mask, cal_mask = conformal_split(table)
        out = {}
        for horizon in np.unique(table["horizon"].to_numpy(dtype=int)):
            in_h = table["horizon"].to_numpy(dtype=int) == horizon
            train, cal = table[in_h & fit_mask], table[in_h & cal_mask]
            if min(len(train), len(cal)) < CONFORMAL_MIN_ROWS:
                out[int(horizon)] = {"offset": 0.0, "n_calibration": len(cal),
                                     "coverage_raw": float("nan")}
                continue
            x, y = train[self.features].to_numpy(dtype=float), train["y"].to_numpy(dtype=float)
            x_cal = cal[self.features].to_numpy(dtype=float)
            y_cal = cal["y"].to_numpy(dtype=float)
            lo, hi = (
                self._regressor("quantile", alpha).fit(x, y).predict(x_cal)
                for alpha in (self.QUANTILE_ALPHAS["yhat_p10"], self.QUANTILE_ALPHAS["yhat_p90"])
            )
            lo, hi = np.minimum(lo, hi), np.maximum(lo, hi)
            out[int(horizon)] = {
                "offset": conformal_offset(lo, hi, y_cal),
                "n_calibration": len(cal),
                "coverage_raw": float(np.mean((y_cal >= lo) & (y_cal <= hi))),
            }
        return out

    # -- predicción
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
        if not self.models:
            raise RuntimeError(f"{self.name}: predict antes de fit")
        missing = set(self.features) - set(features.columns)
        if missing:
            raise ValueError(f"{self.name}: faltan features {sorted(missing)}")
        outputs: dict[str, np.ndarray] = {}
        names = ["yhat", *(self.QUANTILE_ALPHAS if self.quantiles else ())]
        for name in names:
            outputs[name] = np.full(len(features), np.nan)
        horizons = features["horizon"].to_numpy(dtype=int)
        for horizon in np.unique(horizons):
            if int(horizon) not in self.models:
                raise ValueError(f"{self.name}: horizonte {horizon} no entrenado")
            mask = horizons == horizon
            x = features.loc[mask, self.features].to_numpy(dtype=float)
            for name in names:
                outputs[name][mask] = self.models[int(horizon)][name].predict(x)
            if self.quantiles and int(horizon) in self.calibration:
                offset = self.calibration[int(horizon)]["offset"]
                outputs["yhat_p10"][mask] -= offset
                outputs["yhat_p90"][mask] += offset
        if self.quantiles:
            # El P50 (yhat) no se toca: P10/P90 se ordenan y se ensanchan para contenerlo.
            outputs["yhat_p10"], outputs["yhat_p90"] = ordered_interval(
                outputs["yhat"], outputs["yhat_p10"], outputs["yhat_p90"]
            )
        return prediction_frame(features, outputs)
