"""Generador de un pronóstico de EJEMPLO con el esquema de forecast_latest.parquet.

Solo se usa mientras no exista el fichero real (la web lo avisa en pantalla).
Curva "pato" típica del mercado ibérico: valle solar a mediodía y picos al
amanecer y por la tarde, fines de semana más baratos y banda que se abre con el
horizonte. Determinista (semilla fija) para que la web no cambie en cada carga.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TZ = ZoneInfo("Europe/Madrid")


def _curva_dia(d: date, horas: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Una cifra por hora real del día (23, 24 o 25), según la hora de reloj local."""
    h = np.asarray(horas.hour, dtype=float)
    base = 95 + 20 * np.cos((h - 21) / 24 * 2 * np.pi)  # pico de tarde
    valle_solar = 55 * np.exp(-(((h - 14) / 3.2) ** 2))
    pico_manana = 22 * np.exp(-(((h - 8) / 1.6) ** 2))
    curva = base - valle_solar + pico_manana
    if d.weekday() >= 5:
        curva *= 0.82
    curva *= rng.uniform(0.85, 1.15)
    return np.clip(curva + rng.normal(0, 4, len(h)), 2, None)


def _horas_locales(d: date) -> pd.DatetimeIndex:
    """Horas de medianoche local a la siguiente medianoche local (23/24/25 h)."""
    inicio = pd.Timestamp(datetime(d.year, d.month, d.day), tz=TZ)
    siguiente = d + timedelta(days=1)
    fin = pd.Timestamp(datetime(siguiente.year, siguiente.month, siguiente.day), tz=TZ)
    idx = pd.date_range(inicio.tz_convert("UTC"), fin.tz_convert("UTC"), freq="h", inclusive="left")
    return idx.tz_convert(TZ)


def forecast_de_ejemplo(run_date: date | None = None) -> tuple[pd.DataFrame, dict]:
    run_date = run_date or datetime.now(TZ).date()
    cutoff = pd.Timestamp(datetime(run_date.year, run_date.month, run_date.day, 14), tz=TZ)
    rng = np.random.default_rng(20261201)
    filas = []
    previo = None
    for h in range(1, 8):
        d = run_date + timedelta(days=h)
        horas = _horas_locales(d)
        real = _curva_dia(d, horas, rng)
        if h == 1:
            filas.append(_bloque(run_date, cutoff, "omie_publicado", 1, d, horas, real, None))
            previo = real
            continue
        ancho = 14 + 5 * h
        p50 = real + rng.normal(0, 3, len(real))
        filas.append(
            _bloque(run_date, cutoff, "lgbm_direct", h, d, horas, p50, (p50 - ancho, p50 + ancho))
        )
        filas.append(_bloque(run_date, cutoff, "persistence_last_day", h, d, horas, previo, None))
    df = pd.concat(filas, ignore_index=True)
    meta = {
        "run_date": run_date.isoformat(),
        "cutoff_utc": cutoff.tz_convert("UTC").isoformat(),
        "run_time_local": "14:00",
        "omie_d1_published": True,
        "quantiles": [0.1, 0.9],
        "ejemplo": True,
    }
    return df, meta


def _bloque(run_date, cutoff, model, h, d, horas, yhat, banda) -> pd.DataFrame:
    n = len(horas)
    yhat = np.resize(np.asarray(yhat, dtype=float), n)
    p10 = np.resize(banda[0], n) if banda else np.full(n, np.nan)
    p90 = np.resize(banda[1], n) if banda else np.full(n, np.nan)
    return pd.DataFrame(
        {
            "run_date": run_date,
            "cutoff_utc": cutoff.tz_convert("UTC"),
            "model": model,
            "horizon": h,
            "target_date": d,
            "start_utc": horas.tz_convert("UTC"),
            "start_local": horas,
            "yhat": np.round(yhat, 2),
            "yhat_p10": np.round(np.clip(p10, 0, None), 2),
            "yhat_p90": np.round(p90, 2),
        }
    )
