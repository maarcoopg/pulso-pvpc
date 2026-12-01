"""Constructores sintéticos con el contrato de ``pulso.features`` (para probar modelos).

``build_table(data, run_dates, horizons)`` devuelve ``run_date, horizon, start_utc,
start_local, target_date, y`` + ``f_*``; ``y`` sale del precio de la vista recibida (NaN si
aún no está publicado), como hará la tabla real. Las variables se calculan con la fórmula de
``synthetic.value`` (lag de 7 días, hora, horizonte), así que no miran el futuro.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np
import pandas as pd

from pulso.config import MARKET_TZ
from tests.models.synthetic import ORIGIN


def calendar(first: date, last: date) -> pd.DataFrame:
    """Horas locales entre dos días (inclusive) con su fecha local."""
    start = pd.Timestamp(first).tz_localize(MARKET_TZ)
    end = pd.Timestamp(last + timedelta(days=1)).tz_localize(MARKET_TZ)
    utc = pd.Series(pd.date_range(start, end, freq="h", inclusive="left").tz_convert("UTC"))
    local = utc.dt.tz_convert(MARKET_TZ)
    return pd.DataFrame({"start_utc": utc, "start_local": local,
                         "target_date": local.dt.date})


def build_table(data, run_dates: Sequence[date], horizons: Sequence[int],
                run_time_local: str = "14:00") -> pd.DataFrame:
    run_dates = list(run_dates)
    runs = pd.DataFrame([(r, h, r + timedelta(days=h)) for r in run_dates for h in horizons],
                        columns=["run_date", "horizon", "target_date"])
    cal = calendar(runs["target_date"].min(), runs["target_date"].max())
    table = runs.merge(cal, on="target_date", how="left")
    hour = table["start_local"].dt.hour
    days = np.array([(d - ORIGIN).days for d in table["target_date"]])
    table["f_lag7"] = (days - 7) * 100 + hour
    table["f_hour"] = hour.astype(float)
    table["f_horizon"] = table["horizon"].astype(float)
    spot = data["spot_hourly"][["start_utc", "price_es"]].rename(columns={"price_es": "y"})
    spot = spot.assign(start_utc=pd.to_datetime(spot["start_utc"], utc=True))
    spot = spot.groupby("start_utc", as_index=False)["y"].mean()
    table = table.merge(spot, on="start_utc", how="left")
    cols = ["run_date", "horizon", "start_utc", "start_local", "target_date", "y",
            "f_lag7", "f_hour", "f_horizon"]
    return table[cols]


def build_features(data, run_date: date, cutoff_utc, horizons: Sequence[int],
                   run_time_local: str = "14:00") -> pd.DataFrame:
    return build_table(data, [run_date], horizons).drop(columns="y")


def random_table(n_days: int = 400, seed: int = 0, horizons=range(2, 8)) -> pd.DataFrame:
    """Tabla estacionaria y = 50 + 30*f_a - 20*f_b*(f_c>0) + ruido (para medir aprendizaje)."""
    rng = np.random.default_rng(seed)
    runs = [date(2024, 1, 1) + timedelta(days=i) for i in range(n_days)]
    parts = []
    for h in horizons:
        for r in runs:
            target = r + timedelta(days=h)
            cal = calendar(target, target)
            cal["run_date"], cal["horizon"] = r, h
            parts.append(cal)
    table = pd.concat(parts, ignore_index=True)
    n = len(table)
    table["f_a"] = rng.normal(size=n)
    table["f_b"] = rng.normal(size=n)
    table["f_c"] = rng.normal(size=n)
    table["y"] = (50 + 30 * table["f_a"] - 20 * table["f_b"] * (table["f_c"] > 0)
                  + rng.normal(scale=5, size=n))
    return table
