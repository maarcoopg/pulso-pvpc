"""Comprobaciones de calidad de series horarias en UTC (huecos y duplicados)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class HourlyReport:
    """Resumen de completitud de una serie horaria."""

    first: pd.Timestamp
    last: pd.Timestamp
    n_rows: int
    n_expected: int
    missing: pd.DatetimeIndex
    duplicated: pd.DatetimeIndex

    @property
    def ok(self) -> bool:
        return self.missing.empty and self.duplicated.empty

    def summary(self) -> str:
        return (
            f"{self.first} -> {self.last}: {self.n_rows} filas de {self.n_expected} esperadas, "
            f"{len(self.missing)} huecos, {len(self.duplicated)} duplicados"
        )


def check_hourly(
    timestamps: pd.Series,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> HourlyReport:
    """Compara las marcas horarias (UTC) con la rejilla horaria completa ``start..end``."""
    ts = pd.DatetimeIndex(timestamps)
    if ts.tz is None:
        raise ValueError("las marcas temporales deben ser tz-aware (UTC)")
    ts = ts.tz_convert("UTC")
    first = start if start is not None else ts.min()
    last = end if end is not None else ts.max()
    grid = pd.date_range(first, last, freq="h", tz="UTC")
    return HourlyReport(
        first=first,
        last=last,
        n_rows=len(ts),
        n_expected=len(grid),
        missing=grid.difference(ts),
        duplicated=ts[ts.duplicated()].unique(),
    )
