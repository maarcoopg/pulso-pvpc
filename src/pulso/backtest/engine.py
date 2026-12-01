"""Evaluación diaria sin acceso del modelo a los objetivos reales futuros."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, time, timedelta
from numbers import Integral

import numpy as np
import pandas as pd

from pulso.config import MARKET_TZ
from pulso.features import feature_run_time
from pulso.models.base import PREDICTION_COLUMNS, QUANTILE_COLUMNS, DataBundle, Forecaster

RESULT_COLUMNS = ["model", "run_date", "cutoff_utc", *PREDICTION_COLUMNS, "y"]


def _utc(values: pd.Series, label: str) -> pd.Series:
    """Exige instantes con zona horaria, sin interpretar fechas ingenuas como UTC."""
    if values.isna().any():
        raise ValueError(f"{label}: timestamps nulos")
    if not isinstance(values.dtype, pd.DatetimeTZDtype) and any(
        pd.Timestamp(value).tzinfo is None for value in values
    ):
        raise ValueError(f"{label}: timestamps sin zona horaria")
    return pd.to_datetime(values, utc=True)


def _expected(run_date: date, horizons: Sequence[int]) -> pd.DataFrame:
    parts = []
    for horizon in horizons:
        target = run_date + timedelta(days=horizon)
        hours = pd.date_range(
            pd.Timestamp(target, tz=MARKET_TZ),
            pd.Timestamp(target + timedelta(days=1), tz=MARKET_TZ),
            freq="h",
            inclusive="left",
        )
        parts.append(
            pd.DataFrame(
                {
                    "start_utc": hours.tz_convert("UTC"),
                    "start_local": hours,
                    "target_date": target,
                    "horizon": horizon,
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def _validate(prediction: pd.DataFrame, expected: pd.DataFrame) -> pd.DataFrame:
    missing = set(PREDICTION_COLUMNS) - set(prediction.columns)
    if missing:
        raise ValueError(f"Predicción sin columnas obligatorias: {sorted(missing)}")
    optional = [c for c in QUANTILE_COLUMNS if c in prediction]
    result = prediction.loc[:, [*PREDICTION_COLUMNS, *optional]].copy()
    if result.isna().any().any():
        raise ValueError("Predicción con NaN")
    result["start_utc"] = _utc(result["start_utc"], "predicción.start_utc")
    local_utc = _utc(result["start_local"], "predicción.start_local")
    if not local_utc.equals(result["start_utc"]):
        raise ValueError("start_local y start_utc no representan el mismo instante")
    result["start_local"] = local_utc.dt.tz_convert(MARKET_TZ)
    if (
        not pd.api.types.is_numeric_dtype(result["yhat"])
        or not np.isfinite(result["yhat"].to_numpy(dtype=float)).all()
    ):
        raise ValueError("yhat debe ser numérico y finito")
    for column in optional:
        if (
            not pd.api.types.is_numeric_dtype(result[column])
            or not np.isfinite(result[column].to_numpy(dtype=float)).all()
        ):
            raise ValueError(f"{column} debe ser numerico y finito")
    if "yhat_p10" in result and (result.yhat_p10 > result.yhat).any():
        raise ValueError("Cuantiles cruzados: P10 > P50")
    if "yhat_p90" in result and (result.yhat > result.yhat_p90).any():
        raise ValueError("Cuantiles cruzados: P50 > P90")
    result["target_date"] = pd.to_datetime(result["target_date"]).dt.date
    keys = ["horizon", "start_utc"]
    if result.duplicated(keys).any():
        raise ValueError("Predicción con horas duplicadas")
    ordered = result.sort_values(keys).reset_index(drop=True)
    wanted = expected.sort_values(keys).reset_index(drop=True)
    if len(ordered) != len(wanted) or any(
        not ordered[column].eq(wanted[column]).all() for column in [*keys, "target_date"]
    ):
        raise ValueError("Predicción con horas faltantes, extras u horizonte/fecha incorrectos")
    return ordered


def prepare_data(data: DataBundle) -> dict[str, pd.DataFrame]:
    """Normaliza publicaciones y elimina el objetivo reservado antes del corte."""
    prepared = {}
    for name, frame in data.items():
        frame = frame.drop(columns="y", errors="ignore").copy()
        if frame.empty:
            prepared[name] = frame
            continue
        if "published_utc" not in frame:
            raise ValueError(f"{name}: falta published_utc")
        frame["published_utc"] = _utc(frame["published_utc"], f"{name}.published_utc")
        prepared[name] = frame.sort_values(
            ["published_utc", "start_utc"],
            kind="stable",
        ).reset_index(drop=True)
    return prepared


def as_of(prepared: DataBundle, cutoff: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Vista de datos preparados con publicación inclusiva al corte."""
    return {
        name: (frame if frame.empty else frame.iloc[
            :frame["published_utc"].searchsorted(cutoff, side="right")
        ]).copy(deep=True)
        for name, frame in prepared.items()
    }


def run_backtest(
    forecasters: Sequence[Forecaster],
    data: DataBundle,
    start_date: date | str,
    end_date: date | str,
    horizons: Sequence[int] = range(2, 8),
    run_time_local: str = "14:00",
    refit_every_days: int = 28,
) -> pd.DataFrame:
    """Evalúa fechas de ejecución inclusivas; entrena al inicio y cada N días.

    Cada llamada recibe copias as-of independientes. Los reales se unen después
    de predict desde spot_hourly.price_es; la columna reservada y nunca se entrega.
    Datos reales ausentes o duplicados y salidas incompletas son errores explícitos.
    """
    models, horizons = list(forecasters), tuple(horizons)
    start, end = pd.Timestamp(start_date).date(), pd.Timestamp(end_date).date()
    if start > end or not models or not horizons:
        raise ValueError("Se requieren modelos, horizontes y un intervalo válido")
    if any(not isinstance(h, Integral) or h < 2 for h in horizons):
        raise ValueError("Los horizontes deben ser enteros >= 2")
    if len(set(horizons)) != len(horizons):
        raise ValueError("Horizontes duplicados")
    if not isinstance(refit_every_days, Integral) or refit_every_days < 1:
        raise ValueError("refit_every_days debe ser un entero positivo")
    if len({model.name for model in models}) != len(models):
        raise ValueError("Los nombres de modelo deben ser únicos")
    run_time = time.fromisoformat(run_time_local)
    if run_time.tzinfo is not None:
        raise ValueError("run_time_local debe ser una hora local sin zona")
    prepared = prepare_data(data)
    if "spot_hourly" not in prepared or prepared["spot_hourly"].empty:
        raise ValueError("Se requiere spot_hourly con reales")
    actual = prepared["spot_hourly"][["start_utc", "price_es"]].copy()
    actual["start_utc"] = _utc(actual["start_utc"], "spot_hourly.start_utc")
    if actual["start_utc"].duplicated().any():
        raise ValueError("Reales con horas duplicadas")
    actual = actual.rename(columns={"price_es": "y"})
    expected_by_day = {
        day.date(): _expected(day.date(), horizons) for day in pd.date_range(start, end, freq="D")
    }
    required_hours = pd.DatetimeIndex(
        pd.concat(
            expected_by_day.values(),
            ignore_index=True,
        )["start_utc"].unique()
    )
    missing_hours = required_hours.difference(actual["start_utc"])
    if len(missing_hours):
        raise ValueError(
            f"Reales ausentes: {len(missing_hours)} horas; primera: {missing_hours.min()}"
        )
    required_actual = actual.loc[actual["start_utc"].isin(required_hours), "y"]
    if (
        not pd.api.types.is_numeric_dtype(required_actual)
        or not np.isfinite(required_actual.to_numpy(dtype=float)).all()
    ):
        raise ValueError("Reales ausentes, NaN o no finitos en el intervalo")
    results = []
    for day_index, day in enumerate(pd.date_range(start, end, freq="D")):
        run_date = day.date()
        cutoff = (
            pd.Timestamp.combine(run_date, run_time)
            .tz_localize(
                MARKET_TZ,
                ambiguous="raise",
                nonexistent="raise",
            )
            .tz_convert("UTC")
        )
        visible = as_of(prepared, cutoff)
        expected = expected_by_day[run_date]
        for model in models:
            try:
                with feature_run_time(run_time_local):
                    if day_index % refit_every_days == 0:
                        model.fit({k: v.copy(deep=True) for k, v in visible.items()}, cutoff)
                    prediction = model.predict(
                        {k: v.copy(deep=True) for k, v in visible.items()},
                        run_date,
                        cutoff,
                        horizons,
                    )
            except Exception as exc:
                raise RuntimeError(f"{model.name}, ejecución {run_date}: {exc}") from exc
            try:
                result = _validate(prediction, expected).merge(
                    actual,
                    on="start_utc",
                    how="left",
                    validate="many_to_one",
                )
                if (
                    not pd.api.types.is_numeric_dtype(result["y"])
                    or not np.isfinite(result["y"].to_numpy(dtype=float)).all()
                ):
                    raise ValueError("Reales ausentes, NaN o no finitos")
            except ValueError as exc:
                raise ValueError(f"{model.name}, ejecución {run_date}: {exc}") from exc
            result["model"], result["run_date"], result["cutoff_utc"] = (
                model.name,
                run_date,
                cutoff,
            )
            results.append(result[[*RESULT_COLUMNS, *[c for c in QUANTILE_COLUMNS if c in result]]])
    return pd.concat(results, ignore_index=True)
