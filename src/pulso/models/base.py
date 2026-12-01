"""Contrato común entre los modelos y el motor de backtest.

Regla anti-fuga: un modelo nunca lee datos por su cuenta. El motor le entrega
un ``DataBundle`` ya filtrado "as-of": solo filas con ``published_utc <= cutoff_utc``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Protocol, runtime_checkable

import pandas as pd

#: Datasets por nombre ("spot_hourly", "redata_demand", "redata_pvpc", ...),
#: con columnas start_utc, start_local, published_utc y la variable propia.
DataBundle = Mapping[str, pd.DataFrame]

#: Columnas obligatorias de la salida de ``Forecaster.predict``.
PREDICTION_COLUMNS: tuple[str, ...] = (
    "start_utc",
    "start_local",
    "target_date",
    "horizon",
    "yhat",
)

#: Columnas opcionales de cuantiles (P10/P90; ``yhat`` actúa como P50).
#: El motor las conserva si existen y calcula pinball loss y cobertura.
QUANTILE_COLUMNS: tuple[str, ...] = ("yhat_p10", "yhat_p90")


@runtime_checkable
class Forecaster(Protocol):
    """Modelo que pronostica el precio spot horario (EUR/MWh) de días futuros."""

    name: str

    def fit(self, data: DataBundle, cutoff_utc: pd.Timestamp) -> None:
        """Entrena con los datos visibles en ``cutoff_utc`` (no-op en los rivales)."""
        ...

    def predict(
        self,
        data: DataBundle,
        run_date: date,
        cutoff_utc: pd.Timestamp,
        horizons: Sequence[int],
    ) -> pd.DataFrame:
        """Devuelve una fila por hora local de cada día ``run_date + h`` (h en ``horizons``).

        Columnas: ``PREDICTION_COLUMNS``. ``target_date`` es fecha local de Madrid;
        los días de 23 y 25 horas tienen 23 y 25 filas.
        """
        ...
