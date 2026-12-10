"""REData (apidatos.ree.es): PVPC real horario y demanda peninsular. Sin token.

Particularidades comprobadas:
- Con ``time_trunc=hour`` la API admite como máximo 744 valores por petición, así que se
  pide en tramos de 15 días (un octubre con cambio de hora tiene 745 horas).
- Las fechas vienen en hora local con desfase (``...T00:00:00.000+02:00``): se pasan a UTC.
- Cuando no hay datos para el rango (p. ej. demanda de hoy) responde HTTP 502 con un JSON
  ``errors`` "No hay datos para los filtros seleccionados": se trata como vacío.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from pulso.config import REDATA_BASE_URL, REDATA_PENINSULAR_GEO_ID
from pulso.ingest import http, meta, storage

log = logging.getLogger(__name__)

CHUNK_DAYS = 15
GENERATION_CHUNK_DAYS = 365  # resolución diaria: como máximo un año por petición
PAUSE_S = 0.3  # cortesía entre peticiones consecutivas
_NO_DATA_MARKER = "no hay datos"


class RedataError(Exception):
    """Respuesta inesperada de REData."""


def _chunks(start: date, end: date, days: int = CHUNK_DAYS) -> Iterator[tuple[date, date]]:
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=days - 1), end)
        yield cur, stop
        cur = stop + timedelta(days=1)


def parse_series(payload: dict[str, Any], title: str, value_col: str) -> pd.DataFrame:
    """Extrae la serie ``title`` de una respuesta REData y la agrega a hora UTC.

    Si la API devolviera resolución subhoraria, se promedia dentro de cada hora.
    """
    for item in payload.get("included", []):
        attrs = item.get("attributes", {})
        if attrs.get("title") == title or item.get("type") == title:
            values = attrs.get("values") or []
            break
    else:
        return pd.DataFrame(columns=["start_utc", value_col])

    if not values:
        return pd.DataFrame(columns=["start_utc", value_col])
    df = pd.DataFrame(values)
    df["start_utc"] = pd.to_datetime(df["datetime"], utc=True, format="ISO8601")
    hourly = (
        df.assign(start_utc=df["start_utc"].dt.floor("h"))
        .groupby("start_utc")["value"]
        .mean()
        .round(4)
        .rename(value_col)
        .reset_index()
    )
    return hourly


def _request(path: str, start: date, end: date, extra: dict[str, Any]) -> dict[str, Any]:
    params = {
        "start_date": f"{start:%Y-%m-%d}T00:00",
        "end_date": f"{end:%Y-%m-%d}T23:59",
        "time_trunc": "hour",
        **extra,
    }
    resp = http.get(f"{REDATA_BASE_URL}/{path}", params=params)
    try:
        payload: dict[str, Any] = resp.json()
    except ValueError as exc:
        msg = f"{path} {start}..{end}: respuesta no JSON (HTTP {resp.status_code})"
        raise RedataError(msg) from exc
    if "errors" in payload:
        detail = " ".join(str(e.get("description", "")) for e in payload["errors"])
        if _NO_DATA_MARKER in detail.lower():
            return {}
        raise RedataError(f"{path} {start}..{end}: HTTP {resp.status_code} {detail}")
    resp.raise_for_status()
    return payload


PublicationRule = Callable[[pd.Series], pd.Series]


def _pvpc_rule(start_utc: pd.Series) -> pd.Series:
    return meta.day_ahead_publication(start_utc, meta.PVPC_PUBLICATION_LOCAL)


def _demand_rule(start_utc: pd.Series) -> pd.Series:
    return meta.demand_publication(start_utc)


def _fetch(
    path: str,
    title: str,
    value_col: str,
    start: date,
    end: date,
    extra: dict[str, Any],
    rule: PublicationRule,
) -> pd.DataFrame:
    """Descarga por tramos y añade hora local y metadatos de publicación (ver ``meta``)."""
    frames = []
    for a, b in _chunks(start, end):
        chunk = parse_series(_request(path, a, b, extra), title, value_col)
        chunk["downloaded_utc"] = meta.utc_now()
        frames.append(chunk)
        time.sleep(PAUSE_S)
    frames = [f for f in frames if not f.empty]
    columns = ["start_utc", value_col, *meta.META_COLUMNS]
    if not frames:
        return pd.DataFrame(columns=columns)
    out = pd.concat(frames, ignore_index=True).drop_duplicates("start_utc", keep="last")
    out = out.sort_values("start_utc").reset_index(drop=True)
    log.info("REData %s: %d horas (%s..%s)", value_col, len(out), start, end)
    return meta.annotate(out, rule(out["start_utc"]))[columns]


def fetch_pvpc(start: date, end: date) -> pd.DataFrame:
    """PVPC 2.0TD real (EUR/MWh) por hora: ``start_utc``, ``pvpc_eur_mwh`` + metadatos."""
    return _fetch(
        "mercados/precios-mercados-tiempo-real", "PVPC", "pvpc_eur_mwh", start, end, {},
        _pvpc_rule,
    )


def fetch_demand(start: date, end: date) -> pd.DataFrame:
    """Demanda peninsular real (MW medios por hora): ``start_utc``, ``demand_mw`` + metadatos."""
    extra = {
        "geo_trunc": "electric_system",
        "geo_limit": "peninsular",
        "geo_ids": REDATA_PENINSULAR_GEO_ID,
    }
    return _fetch("demanda/evolucion", "Demanda", "demand_mw", start, end, extra, _demand_rule)


def fetch_generation(start: date, end: date) -> pd.DataFrame:
    """Generación peninsular diaria (MWh), con inicio del día local expresado en UTC."""
    technologies = {
        "Eólica": "wind_mwh",
        "Solar fotovoltaica": "solar_pv_mwh",
        "Solar térmica": "solar_thermal_mwh",
    }
    columns = ["start_utc", *technologies.values(), *meta.META_COLUMNS]
    extra = {
        "time_trunc": "day",
        "geo_trunc": "electric_system",
        "geo_limit": "peninsular",
        "geo_ids": REDATA_PENINSULAR_GEO_ID,
    }
    frames = []
    for a, b in _chunks(start, end, days=GENERATION_CHUNK_DAYS):
        payload = _request("generacion/estructura-generacion", a, b, extra)
        rows: dict[pd.Timestamp, dict[str, Any]] = {}
        for item in payload.get("included", []):
            attrs = item.get("attributes", {})
            column = technologies.get(attrs.get("title"))
            for value in attrs.get("values") or []:
                instant = pd.Timestamp(value["datetime"])
                if not a <= instant.date() <= b:
                    continue
                instant = instant.tz_convert("UTC")
                row = rows.setdefault(instant, {"start_utc": instant})
                if column is not None:
                    row[column] = value["value"]
        if rows:
            chunk = pd.DataFrame(rows.values()).reindex(
                columns=["start_utc", *technologies.values()]
            )
            chunk["downloaded_utc"] = meta.utc_now()
            frames.append(chunk)
        time.sleep(PAUSE_S)
    if not frames:
        return pd.DataFrame(columns=columns)
    out = pd.concat(frames, ignore_index=True).drop_duplicates("start_utc", keep="last")
    out = out.sort_values("start_utc").reset_index(drop=True)
    log.info("REData generación: %d días (%s..%s)", len(out), start, end)
    return meta.annotate(out, meta.generation_publication(out["start_utc"]))[columns]


def reannotate_demand(directory: Path) -> list[Path]:
    """Recalcula ``published_utc`` de la demanda guardada con la regla vigente.

    Conserva ``downloaded_utc`` (si se descargó antes de la hora de la regla, esa hora
    observada sigue mandando). Devuelve los ficheros reescritos.
    """
    stored = storage.read_dataset(directory)
    if stored.empty:
        return []
    columns = list(stored.columns)
    out = meta.annotate(stored, _demand_rule(stored["start_utc"]))[columns]
    return storage.upsert_by_month(out, directory, preserve=())
