"""Almacenamiento en Parquet particionado por año (un fichero por año y dataset).

Por qué por año: la actualización diaria solo reescribe el fichero del año en curso,
así el historial de git crece poco aunque se haga un commit de datos cada día.
El año se toma en hora de Madrid para que coincida con los días de mercado.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from pulso.config import MARKET_TZ

log = logging.getLogger(__name__)

TIME_COL = "start_utc"


def _year_file(directory: Path, year: int) -> Path:
    return directory / f"{directory.name}_{year}.parquet"


def read_dataset(directory: Path) -> pd.DataFrame:
    """Lee todos los ficheros anuales de un dataset (vacío si no existe)."""
    files = sorted(directory.glob("*.parquet"))
    if not files:
        return pd.DataFrame()
    df = pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
    return df.sort_values(TIME_COL).reset_index(drop=True)


def last_timestamp(directory: Path) -> pd.Timestamp | None:
    """Última marca temporal guardada (lee solo el fichero del año más reciente)."""
    files = sorted(directory.glob("*.parquet"))
    if not files:
        return None
    ts = pd.read_parquet(files[-1], columns=[TIME_COL])[TIME_COL]
    return None if ts.empty else ts.max()


def _keep_first_seen(
    new: pd.DataFrame, old: pd.DataFrame, key: Sequence[str], preserve: Sequence[str]
) -> pd.DataFrame:
    """En filas cuyo valor no ha cambiado, conserva los metadatos ya guardados.

    Así, volver a descargar un dato idéntico no altera cuándo lo vimos por primera vez.
    """
    preserve = [c for c in preserve if c in new.columns and c in old.columns]
    if not preserve:
        return new
    n = new.set_index(list(key))
    o = old.set_index(list(key))
    common = n.index.intersection(o.index)
    if common.empty:
        return new
    value_cols = [c for c in n.columns if c not in preserve and c in o.columns]
    a, b = n.loc[common, value_cols], o.loc[common, value_cols]
    same = (a.eq(b) | (a.isna() & b.isna())).all(axis=1)
    unchanged = common[same.to_numpy()]
    n.loc[unchanged, preserve] = o.loc[unchanged, preserve]
    return n.reset_index()[new.columns]


def upsert_by_year(
    df: pd.DataFrame,
    directory: Path,
    key: Sequence[str] = (TIME_COL,),
    preserve: Sequence[str] = ("published_utc", "published_estimated", "downloaded_utc"),
) -> list[Path]:
    """Fusiona ``df`` con lo ya guardado (gana lo nuevo) y escribe solo los años que cambian.

    Las columnas ``preserve`` (metadatos de primera observación) no se sobrescriben si el
    valor del dato es idéntico al guardado. Devuelve la lista de ficheros escritos.
    """
    if df.empty:
        return []
    directory.mkdir(parents=True, exist_ok=True)
    years = df[TIME_COL].dt.tz_convert(MARKET_TZ).dt.year
    written: list[Path] = []
    for year, part in df.groupby(years):
        path = _year_file(directory, int(year))
        old = pd.read_parquet(path) if path.exists() else None
        if old is not None:
            part = _keep_first_seen(part, old, key, preserve)
        merged = part if old is None else pd.concat([old, part], ignore_index=True)
        merged = (
            merged.drop_duplicates(subset=list(key), keep="last")
            .sort_values(list(key))
            .reset_index(drop=True)
        )
        if old is not None and merged.equals(old.reset_index(drop=True)):
            continue
        merged.to_parquet(path, index=False, compression="zstd")
        written.append(path)
        log.info("Escrito %s (%d filas)", path.name, len(merged))
    return written
