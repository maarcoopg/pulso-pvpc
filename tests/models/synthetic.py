"""Serie spot sintética con valores reconocibles para probar modelos y backtest.

Valor = índice de día local * 100 + hora de reloj (+0.5 en la segunda 02:00 del día de
25 h), así cada predicción se puede comprobar a mano. ``published_utc`` sigue la regla de
OMIE (13:00 Madrid de D-1).
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from pulso.config import MARKET_TZ
from pulso.ingest import meta

ORIGIN = date(2025, 1, 1)


def value(day: date, hour: int, second: bool = False) -> float:
    """Valor sintético de la hora de reloj ``hour`` del día local ``day``."""
    return (day - ORIGIN).days * 100 + hour + (0.5 if second else 0.0)


def spot_frame(first: date = ORIGIN, last: date = date(2025, 11, 30)) -> pd.DataFrame:
    """Dataset ``spot_hourly`` sintético entre dos días locales (inclusive)."""
    start = pd.Timestamp(first).tz_localize(MARKET_TZ)
    end = pd.Timestamp(last + timedelta(days=1)).tz_localize(MARKET_TZ)
    start_utc = pd.Series(pd.date_range(start, end, freq="h", inclusive="left").tz_convert("UTC"))
    local = start_utc.dt.tz_convert(MARKET_TZ)
    days, hours = local.dt.date, local.dt.hour
    second = pd.DataFrame({"d": days, "h": hours}).groupby(["d", "h"]).cumcount() > 0
    return pd.DataFrame({
        "start_utc": start_utc,
        "start_local": local,
        "price_es": [value(d, h, s) for d, h, s in zip(days, hours, second, strict=True)],
        "published_utc": meta.day_ahead_publication(start_utc, meta.OMIE_PUBLICATION_LOCAL),
    })


def cutoff_for(run_date: date, at: str = "14:00") -> pd.Timestamp:
    """Instante UTC de la ejecución local ``at`` del día ``run_date``."""
    return pd.Timestamp(f"{run_date} {at}").tz_localize(MARKET_TZ).tz_convert("UTC")


def view(frame: pd.DataFrame, cutoff: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Vista as-of como la que entrega el motor: solo lo publicado hasta ``cutoff``."""
    return {"spot_hourly": frame[frame["published_utc"] <= cutoff].reset_index(drop=True)}
