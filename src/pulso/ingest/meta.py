"""Metadatos temporales de cada dato: hora local de Madrid y momento de disponibilidad.

El backtest (fase 3) debe cortar por *lo que estaba publicado* en el momento de ejecución,
no por la fecha a la que se refiere el dato. Por eso cada fila lleva:

- ``start_local``: inicio del intervalo en Europe/Madrid (tz-aware; los días de 23/25 h
  quedan sin ambigüedad porque cada valor conserva su desfase +01:00/+02:00).
- ``downloaded_utc``: cuándo lo descargamos realmente (observado).
- ``published_utc``: cuándo se publicó. En el histórico no se conoce la hora exacta, así
  que se aplica una regla documentada (ver ``PUBLICATION_RULES``) y se marca
  ``published_estimated=True``. Si lo descargamos *antes* de la hora de la regla, la hora
  de descarga es una cota observada y se usa esa (``published_estimated=False``).
"""

from __future__ import annotations

from datetime import time

import pandas as pd

from pulso.config import MARKET_TZ

META_COLUMNS = ["start_local", "published_utc", "published_estimated", "downloaded_utc"]

# Reglas de publicación (hora local de Madrid del día anterior a la entrega, D-1).
# - OMIE: la casación del mercado diario se publica hacia las 12:45-13:00 de D-1.
# - PVPC: REE publica los precios del día siguiente hacia las 20:15 de D-1.
OMIE_PUBLICATION_LOCAL = time(13, 0)
PVPC_PUBLICATION_LOCAL = time(20, 15)
# - Demanda real: REE la actualiza casi en tiempo real; regla conservadora: 15 min
#   después del final de la hora.
DEMAND_PUBLICATION_LAG = pd.Timedelta(hours=1, minutes=15)

PUBLICATION_RULES = {
    "omie": "13:00 Madrid del día anterior a la entrega",
    "pvpc": "20:15 Madrid del día anterior a la entrega",
    "demand": "fin de la hora + 15 min",
}


def utc_now() -> pd.Timestamp:
    """Momento actual en UTC, truncado a segundos."""
    return pd.Timestamp.now(tz="UTC").floor("s")


def day_ahead_publication(start_utc: pd.Series, at: time) -> pd.Series:
    """Hora (UTC) de publicación estimada: ``at`` en hora de Madrid del día anterior."""
    local_midnight = start_utc.dt.tz_convert(MARKET_TZ).dt.tz_localize(None).dt.normalize()
    offset = pd.Timedelta(hours=at.hour, minutes=at.minute)
    naive = local_midnight - pd.Timedelta(days=1) + offset
    return naive.dt.tz_localize(MARKET_TZ).dt.tz_convert("UTC")


def annotate(df: pd.DataFrame, rule_utc: pd.Series) -> pd.DataFrame:
    """Añade ``META_COLUMNS``. Usa ``downloaded_utc`` si ya existe; si no, el momento actual."""
    out = df.copy()
    if "downloaded_utc" not in out.columns:
        out["downloaded_utc"] = pd.NaT
    out["downloaded_utc"] = pd.to_datetime(out["downloaded_utc"], utc=True).fillna(utc_now())
    out["start_local"] = out["start_utc"].dt.tz_convert(MARKET_TZ)
    estimated = rule_utc <= out["downloaded_utc"]
    out["published_utc"] = rule_utc.where(estimated, out["downloaded_utc"])
    out["published_estimated"] = estimated.astype(bool)
    return out
