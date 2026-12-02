"""Estimación PVPC as-of por periodo 2.0TD; validación exclusivamente local."""

from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from functools import cache

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from pulso.backtest.engine import _utc
from pulso.config import MARKET_TZ, OUTPUTS_DIR, PVPC_DIR, SPOT_HOURLY_DIR
from pulso.features import easter
from pulso.ingest.storage import read_dataset

PVPC_COLUMNS = ["pvpc_eur_mwh", "pvpc_p10", "pvpc_p90", "tariff_period"]


@cache
def _national_holidays(year: int) -> frozenset[date]:
    # Same national dates and Easter calculation as features; its regional
    # proxies (Maundy Thursday and Monday transfers) are not national holidays.
    return frozenset({date(year, month, day) for month, day in (
        (1, 1), (1, 6), (5, 1), (8, 15), (10, 12), (11, 1), (12, 6), (12, 8), (12, 25),
    )} | {easter(year) - timedelta(days=2)})


def tariff_period(start_utc) -> str:
    """Periodo peninsular para un instante con zona (incluidas las dos horas DST)."""
    stamp = pd.Timestamp(start_utc)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError("start_utc debe tener zona horaria y no ser nulo")
    local = stamp.tz_convert(MARKET_TZ)
    if local.weekday() >= 5 or local.date() in _national_holidays(local.year):
        return "P3"
    if 10 <= local.hour < 14 or 18 <= local.hour < 22:
        return "P1"
    return "P3" if local.hour < 8 else "P2"


def fit_pvpc(pvpc: pd.DataFrame, spot: pd.DataFrame, cutoff_utc) -> dict:
    """Ajuste Huber con pendiente positiva sobre los últimos 28 días visibles.

    La ventana termina al finalizar el último día de entrega PVPC publicado
    al corte. Se requieren al menos 24 pares finitos por periodo.
    """
    cutoff = _utc(pd.Series([cutoff_utc]), "cutoff_utc").iloc[0]
    sources = []
    for frame, value in ((pvpc, "pvpc_eur_mwh"), (spot, "price_es")):
        required = {"start_utc", "published_utc", value}
        if frame.empty or not required.issubset(frame):
            raise ValueError(f"Mapa PVPC: faltan datos/columnas {sorted(required)}")
        rows = frame[list(required)].copy()
        for column in ("start_utc", "published_utc"):
            rows[column] = _utc(rows[column], column)
        rows = rows[rows.published_utc.le(cutoff)]
        # Si una hora se republicó, vale la última versión publicada al corte.
        rows = rows.sort_values("published_utc").drop_duplicates("start_utc", keep="last")
        sources.append(rows)
    visible, prices = sources
    if visible.empty:
        raise ValueError("Mapa PVPC: ningún PVPC publicado al corte")
    end = visible.start_utc.max().tz_convert(MARKET_TZ).normalize() + pd.DateOffset(days=1)
    if end < cutoff.tz_convert(MARKET_TZ).normalize():
        raise ValueError("Mapa PVPC: datos publicados obsoletos al corte")
    start = end - pd.DateOffset(days=28)
    visible = visible[visible.start_utc.ge(start) & visible.start_utc.lt(end)]
    pairs = visible.merge(prices[["start_utc", "price_es"]], on="start_utc",
                          validate="one_to_one")
    pairs = pairs[np.isfinite(pairs[["price_es", "pvpc_eur_mwh"]]).all(axis=1)]
    pairs["tariff_period"] = pairs.start_utc.map(tariff_period)
    coefs = {}
    for period in ("P1", "P2", "P3"):
        part = pairs[pairs.tariff_period.eq(period)]
        if len(part) < 24:
            raise ValueError(f"Mapa PVPC: datos insuficientes para {period}: {len(part)} pares")
        x, y = part.price_es.to_numpy(), part.pvpc_eur_mwh.to_numpy()
        fit = least_squares(lambda ab, x=x, y=y: ab[0] + ab[1] * x - y,
                            [float(np.median(y - 0.5 * x)), 0.5],
                            bounds=([-np.inf, 1e-8], [np.inf, np.inf]),
                            loss="huber", f_scale=10.0, x_scale="jac")
        if not fit.success:
            raise ValueError(f"Mapa PVPC: ajuste no convergente para {period}")
        coefs[period] = {"a": float(fit.x[0]), "b": float(fit.x[1])}
    return coefs


def estimate_pvpc(frame_with_spot_cols: pd.DataFrame, coefs: dict) -> pd.DataFrame:
    """Transforma yhat/P10/P90; cuantiles ausentes permanecen ausentes."""
    out = frame_with_spot_cols.copy()
    out["tariff_period"] = out.start_utc.map(tariff_period)
    for period in ("P1", "P2", "P3"):
        a, b = coefs[period]["a"], coefs[period]["b"]
        if not np.isfinite([a, b]).all() or b <= 0:
            raise ValueError("Mapa PVPC: coeficientes finitos y pendiente b > 0 obligatorios")
    a = out.tariff_period.map({p: c["a"] for p, c in coefs.items()})
    b = out.tariff_period.map({p: c["b"] for p, c in coefs.items()})
    for source, target in zip(("yhat", "yhat_p10", "yhat_p90"), PVPC_COLUMNS[:3], strict=True):
        out[target] = a + b * out[source] if source in out else np.nan
    return out


def validate() -> dict:
    """Evalúa las emisiones del año de test; cada ajuste usa su corte original."""
    pvpc, spot = read_dataset(PVPC_DIR), read_dataset(SPOT_HOURLY_DIR)
    predictions = pd.read_parquet(OUTPUTS_DIR / "backtest_predictions.parquet")
    test_start, test_end = "2025-11-25", "2026-11-24"
    days = pd.to_datetime(predictions.run_date)
    predictions = predictions[predictions.model.eq("lgbm_meteo")
                              & days.between(test_start, test_end)
                              & predictions.horizon.between(2, 7)]
    if predictions.empty:
        raise ValueError("Validación PVPC: no hay predicciones en el año de test")
    parts = []
    for (_, cutoff), group in predictions.groupby(["run_date", "cutoff_utc"]):
        coefs = fit_pvpc(pvpc, spot, cutoff)
        result = estimate_pvpc(group, coefs).rename(columns={"pvpc_eur_mwh": "pvpc_estimate"})
        result = result.merge(pvpc[["start_utc", "pvpc_eur_mwh"]], on="start_utc",
                              how="left", validate="many_to_one")
        result = result.merge(spot[["start_utc", "price_es"]], on="start_utc",
                              how="left", validate="many_to_one")
        if not np.isfinite(result[["pvpc_eur_mwh", "price_es", "yhat"]]).all().all():
            raise ValueError("Validación PVPC: faltan reales o predicciones")
        real_spot = result[["start_utc", "price_es"]].rename(columns={"price_es": "yhat"})
        result["pvpc_map"] = estimate_pvpc(real_spot, coefs).pvpc_eur_mwh
        result["abs_error_map"] = (result.pvpc_map - result.pvpc_eur_mwh).abs()
        result["abs_error_total"] = (result.pvpc_estimate - result.pvpc_eur_mwh).abs()
        parts.append(result)
    rows = pd.concat(parts, ignore_index=True)
    summary = {
        "mae_map": float(rows.abs_error_map.mean()),
        "mae_by_horizon": rows.groupby("horizon").abs_error_total.mean().to_dict(),
        "mae_by_period": rows.groupby("tariff_period").abs_error_total.mean().to_dict(),
        "n": len(rows), "test_start": test_start, "test_end": test_end,
    }
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    rows.groupby(["horizon", "tariff_period"]).agg(
        mae_map=("abs_error_map", "mean"),
        mae_total=("abs_error_total", "mean"),
        n=("abs_error_total", "size"),
    ).reset_index().to_csv(OUTPUTS_DIR / "pvpc_validation.csv", index=False)
    (OUTPUTS_DIR / "pvpc_validation_summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validate", action="store_true", required=True)
    parser.parse_args(argv)
    print(json.dumps(validate(), indent=2))


if __name__ == "__main__":
    main()
