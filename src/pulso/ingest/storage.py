"""Almacenamiento en Parquet particionado por mes (``<dataset>_AAAA-MM.parquet``).

Por qué por mes: la actualización diaria solo reescribe el fichero del mes en curso, así el
historial de git crece poco aunque se hagan varios commits de datos al día (con ficheros
anuales cada commit guardaba de nuevo todo el año: ~2,5 MB). El mes se toma en hora de
Madrid para que coincida con los días de mercado.

Los ficheros anuales antiguos (``<dataset>_AAAA.parquet``) se parten en meses la primera vez
que se escribe en el dataset (``migrar_a_meses``); leer funciona con ambos formatos.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from pulso.config import MARKET_TZ

log = logging.getLogger(__name__)

TIME_COL = "start_utc"


def _month_file(directory: Path, month: str) -> Path:
    """``month`` en formato ``AAAA-MM``."""
    return directory / f"{directory.name}_{month}.parquet"


def _months(df: pd.DataFrame) -> pd.Series:
    return df[TIME_COL].dt.tz_convert(MARKET_TZ).dt.strftime("%Y-%m")


def _write(df: pd.DataFrame, path: Path) -> None:
    df.to_parquet(path, index=False, compression="zstd")


def migrar_a_meses(directory: Path) -> list[Path]:
    """Parte en meses los ficheros anuales que queden (idempotente). Devuelve los nuevos."""
    nuevos: list[Path] = []
    for anual in sorted(directory.glob(f"{directory.name}_[0-9][0-9][0-9][0-9].parquet")):
        df = pd.read_parquet(anual)
        for month, part in df.groupby(_months(df)):
            path = _month_file(directory, str(month))
            if path.exists():  # no debería pasar (se migra antes de escribir): manda el mensual
                continue
            _write(part.reset_index(drop=True), path)
            nuevos.append(path)
        anual.unlink()
        log.info("Migrado %s a %d ficheros mensuales", anual.name, len(nuevos))
    return nuevos


def read_dataset(directory: Path) -> pd.DataFrame:
    """Lee todos los ficheros (mensuales o anuales antiguos) de un dataset; vacío si no hay."""
    files = sorted(directory.glob("*.parquet"))
    if not files:
        return pd.DataFrame()
    df = pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
    return df.sort_values(TIME_COL).reset_index(drop=True)


def last_timestamp(directory: Path) -> pd.Timestamp | None:
    """Última marca temporal guardada (lee solo el fichero más reciente)."""
    # "_2026.parquet" (anual antiguo) se ordena detrás de "_2026-12.parquet": se mira el máximo
    files = sorted(directory.glob("*.parquet"))[-2:]
    if not files:
        return None
    ts = pd.concat([pd.read_parquet(f, columns=[TIME_COL])[TIME_COL] for f in files])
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


def upsert_by_month(
    df: pd.DataFrame,
    directory: Path,
    key: Sequence[str] = (TIME_COL,),
    preserve: Sequence[str] = ("published_utc", "published_estimated", "downloaded_utc"),
) -> list[Path]:
    """Fusiona ``df`` con lo ya guardado (gana lo nuevo) y escribe solo los meses que cambian.

    Las columnas ``preserve`` (metadatos de primera observación) no se sobrescriben si el
    valor del dato es idéntico al guardado. Devuelve la lista de ficheros escritos.
    """
    if df.empty:
        return []
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = migrar_a_meses(directory)
    for month, part in df.groupby(_months(df)):
        path = _month_file(directory, str(month))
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
        _write(merged, path)
        if path not in written:
            written.append(path)
        log.info("Escrito %s (%d filas)", path.name, len(merged))
    return written
