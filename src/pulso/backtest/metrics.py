"""Errores horarios y skill frente a persistencia sobre las mismas observaciones."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from pulso.config import MARKET_TZ


def mae(y: Sequence[float], yhat: Sequence[float]) -> float:
    """Error absoluto medio."""
    return float(np.mean(np.abs(np.asarray(y) - np.asarray(yhat))))


def rmse(y: Sequence[float], yhat: Sequence[float]) -> float:
    """Raíz del error cuadrático medio."""
    return float(np.sqrt(np.mean((np.asarray(y) - np.asarray(yhat)) ** 2)))


def pinball_loss(y: Sequence[float], yhat: Sequence[float], quantile: float) -> float:
    """Mean quantile loss (P50 is half the MAE)."""
    if not 0 < quantile < 1:
        raise ValueError("quantile must be between zero and one")
    residual = np.asarray(y) - np.asarray(yhat)
    return float(np.mean(np.maximum(quantile * residual, (quantile - 1) * residual)))


def skill(mae_model: float, mae_ref: float) -> float:
    """1 - MAE/MAE_ref; NaN si la referencia tiene error cero."""
    return float(1 - mae_model / mae_ref) if mae_ref != 0 else float("nan")


def metric_table(
    predictions: pd.DataFrame,
    reference_model: str = "persistence_last_day",
    by: Sequence[str] = (),
) -> pd.DataFrame:
    """Agrupa por horizonte, hora local o mes; exige muestras iguales por modelo.

    hour agrupa las dos horas repetidas de otoño; month representa año-mes local.
    Los meses pueden ser incompletos; n cuenta las predicciones observadas,
    sin rellenar ni extrapolar el mes.
    La unidad de evaluación es una predicción (ejecución, horizonte, instante).
    """
    frame = predictions.copy()
    required = {"model", "run_date", "horizon", "start_utc", "y", "yhat"}
    if not required.issubset(frame.columns) or frame.empty:
        raise ValueError("Se requieren predicciones no vacías con reales y metadatos")
    if not np.isfinite(frame[["y", "yhat"]].to_numpy(dtype=float)).all():
        raise ValueError("Predicciones y reales deben ser finitos")
    keys = ["run_date", "horizon", "start_utc"]
    if frame.duplicated(["model", *keys]).any():
        raise ValueError("Predicciones duplicadas")
    reference = frame.loc[frame["model"].eq(reference_model), [*keys, "y"]]
    if reference.empty:
        raise ValueError(f"Referencia ausente: {reference_model}")
    for name, group in frame.groupby("model"):
        paired = group.merge(reference, on=keys, suffixes=("", "_ref"), how="inner")
        if len(paired) != len(reference) or len(paired) != len(group):
            raise ValueError(f"{name}: muestra distinta de la referencia")
        if not paired["y"].eq(paired["y_ref"]).all():
            raise ValueError(f"{name}: reales distintos de la referencia")
    local = pd.to_datetime(frame["start_utc"], utc=True).dt.tz_convert(MARKET_TZ)
    frame["hour"] = local.dt.hour
    frame["month"] = local.dt.strftime("%Y-%m")
    if set(by) - {"horizon", "hour", "month"}:
        raise ValueError("Agrupaciones permitidas: horizon, hour, month")
    error = frame["yhat"] - frame["y"]
    frame["absolute_error"], frame["squared_error"] = error.abs(), error**2
    groups = ["model", *by]
    table = frame.groupby(groups, as_index=False).agg(
        n=("y", "size"),
        mae=("absolute_error", "mean"),
        mse=("squared_error", "mean"),
    )
    quantile_metrics = {}
    for suffix, column, q in (
        ("p10", "yhat_p10", 0.1),
        ("p50", "yhat", 0.5),
        ("p90", "yhat_p90", 0.9),
    ):
        if column in frame:
            residual = frame.y - frame[column]
            name = f"pinball_{suffix}"
            frame[name] = np.maximum(q * residual, (q - 1) * residual)
            quantile_metrics[name] = (name, "mean")
    if {"yhat_p10", "yhat_p90"}.issubset(frame):
        valid = frame[["yhat_p10", "yhat_p90"]].notna().all(axis=1)
        frame["coverage_p10_p90"] = (
            ((frame.y >= frame.yhat_p10) & (frame.y <= frame.yhat_p90)).astype(float).where(valid)
        )
        quantile_metrics["coverage_p10_p90"] = ("coverage_p10_p90", "mean")
    table = table.merge(frame.groupby(groups, as_index=False).agg(**quantile_metrics), on=groups)
    table["rmse"] = np.sqrt(table.pop("mse"))
    baseline = table.loc[table["model"].eq(reference_model), [*by, "mae"]]
    if by:
        table = table.merge(baseline.rename(columns={"mae": "mae_ref"}), on=list(by))
    else:
        table["mae_ref"] = baseline["mae"].iloc[0]
    table["skill"] = 1 - table["mae"] / table["mae_ref"].replace(0, np.nan)
    table["reference_model"] = reference_model
    return table.sort_values(groups).reset_index(drop=True)


def summary_table(
    predictions: pd.DataFrame,
    reference_model: str = "persistence_last_day",
) -> pd.DataFrame:
    """Tabla larga con resumen global, por horizonte, hora local y año-mes."""
    tables = []
    for dimension in ("global", "horizon", "hour", "month"):
        table = metric_table(
            predictions,
            reference_model,
            () if dimension == "global" else (dimension,),
        )
        table.insert(0, "dimension", dimension)
        table.insert(1, "value", "all" if dimension == "global" else table.pop(dimension))
        tables.append(table)
    return pd.concat(tables, ignore_index=True)
