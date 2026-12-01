"""Precios marginales del mercado diario de OMIE (ficheros ``marginalpdbc``).

Formato del fichero (texto ``;``, latin-1)::

    MARGINALPDBC;
    2026;11;25;1;128.03;128.03;      año;mes;día;periodo;precio_PT;precio_ES;
    ...
    *

- Hasta el 30-sep-2025 hay un periodo por hora (23/24/25 según cambio de hora).
- Desde el 1-oct-2025 hay un periodo por cuarto de hora (92/96/100).
- Un día corregido se republica como ``.2``, ``.3``... y desaparece la ``.1``.
- Un día no publicado (o inexistente) devuelve una página HTML, a veces con HTTP 200,
  a veces con 404: por eso se detecta por contenido, no solo por código HTTP.
- Los años antiguos solo están como zip anual (``marginalpdbc_2021.zip``); los
  recientes, solo como ficheros diarios.

El periodo ``p`` de un día empieza en ``medianoche_local_en_UTC + (p - 1) * resolución``:
así los días de 23/25 horas quedan bien sin casos especiales.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import pandas as pd

from pulso.config import MARKET_TZ, OMIE_DOWNLOAD_URL
from pulso.ingest import http, meta

log = logging.getLogger(__name__)

HEADER = "MARGINALPDBC"
VALID_RESOLUTIONS_MIN = (60, 15)
MAX_FILE_VERSION = 4  # versiones .1 .. .4 de un mismo día
BASE_COLUMNS = ["delivery_date", "period", "resolution_min", "start_utc", "price_es", "price_pt"]
NATIVE_COLUMNS = BASE_COLUMNS + meta.META_COLUMNS
HOURLY_COLUMNS = [
    "start_utc", "start_local", "price_es", "price_pt", "n_periods",
    "published_utc", "published_estimated", "downloaded_utc",
]

_MEMBER_RE = re.compile(r"marginalpdbc_(\d{8})\.(\d+)$", re.IGNORECASE)


class OmieError(Exception):
    """Error genérico de la ingesta de OMIE."""


class OmieNotPublishedError(OmieError):
    """OMIE ha devuelto HTML en vez del fichero: el día no está (aún) publicado."""


class OmieFormatError(OmieError):
    """El fichero no tiene el formato esperado (cambio de formato en origen)."""


# --------------------------------------------------------------------------- parseo


def looks_like_html(content: bytes | str) -> bool:
    """True si el contenido es una página HTML (p. ej. 'Página no encontrada' o redirección)."""
    head = content[:512].decode("latin-1") if isinstance(content, bytes) else content[:512]
    head = head.lstrip().lower()
    return head.startswith(("<!doctype", "<html", "<?xml")) or "<html" in head


def local_day_bounds_utc(day: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Inicio y fin (exclusivo) en UTC del día de mercado ``day`` en Europe/Madrid."""
    start = datetime(day.year, day.month, day.day, tzinfo=MARKET_TZ)
    nxt = day + timedelta(days=1)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=MARKET_TZ)
    return pd.Timestamp(start.astimezone(UTC)), pd.Timestamp(end.astimezone(UTC))


def infer_resolution_min(day: date, n_periods: int) -> int:
    """Deduce la resolución (60 o 15 min) a partir de la duración real del día local."""
    start, end = local_day_bounds_utc(day)
    minutes = int((end - start).total_seconds() // 60)
    if n_periods <= 0 or minutes % n_periods:
        raise OmieFormatError(f"{day}: {n_periods} periodos no encajan en un día de {minutes} min")
    resolution = minutes // n_periods
    if resolution not in VALID_RESOLUTIONS_MIN:
        raise OmieFormatError(f"{day}: resolución inesperada de {resolution} min")
    return resolution


def parse_marginalpdbc(text: str, expected_day: date | None = None) -> pd.DataFrame:
    """Convierte el texto de un fichero ``marginalpdbc`` en un DataFrame en UTC.

    Devuelve las columnas de ``BASE_COLUMNS`` (un registro por periodo), sin metadatos.
    Lanza ``OmieNotPublishedError`` si es HTML y ``OmieFormatError`` si el formato no cuadra.
    """
    if looks_like_html(text):
        raise OmieNotPublishedError("respuesta HTML en lugar de fichero de precios")

    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    if not lines or not lines[0].upper().startswith(HEADER):
        raise OmieFormatError("falta la cabecera MARGINALPDBC")

    rows: list[tuple[date, int, float, float]] = []
    for ln in lines[1:]:
        if ln.startswith("*"):
            break
        parts = [p.strip() for p in ln.split(";")]
        if len(parts) < 6:
            raise OmieFormatError(f"línea con columnas insuficientes: {ln!r}")
        try:
            day = date(int(parts[0]), int(parts[1]), int(parts[2]))
            rows.append((day, int(parts[3]), float(parts[5]), float(parts[4])))
        except ValueError as exc:
            raise OmieFormatError(f"línea no numérica: {ln!r}") from exc

    if not rows:
        raise OmieFormatError("fichero sin datos")

    days = {r[0] for r in rows}
    if len(days) != 1:
        raise OmieFormatError(f"el fichero mezcla varios días: {sorted(days)}")
    day = rows[0][0]
    if expected_day is not None and day != expected_day:
        raise OmieFormatError(f"se esperaba {expected_day} y el fichero es de {day}")

    periods = [r[1] for r in rows]
    n = len(periods)
    if sorted(periods) != list(range(1, n + 1)):
        raise OmieFormatError(f"{day}: periodos no consecutivos o duplicados")

    resolution = infer_resolution_min(day, n)
    day_start, _ = local_day_bounds_utc(day)
    df = pd.DataFrame(rows, columns=["delivery_date", "period", "price_es", "price_pt"])
    df["resolution_min"] = resolution
    df["start_utc"] = day_start + pd.to_timedelta((df["period"] - 1) * resolution, unit="min")
    df = df.astype({"period": "int16", "resolution_min": "int16"})
    return df.sort_values("period")[BASE_COLUMNS].reset_index(drop=True)


def to_hourly(native: pd.DataFrame) -> pd.DataFrame:
    """Agrega a hora UTC (media de los cuartos de hora; las horas nativas pasan tal cual).

    ``n_periods`` indica cuántos periodos forman cada hora (1 o 4), útil para auditar.
    Si la entrada no trae metadatos de publicación, se calculan con la regla de OMIE.
    """
    if native.empty:
        return pd.DataFrame(columns=HOURLY_COLUMNS)
    if "published_utc" not in native.columns:
        native = annotate(native)
    hour = native["start_utc"].dt.floor("h")
    grouped = native.groupby(hour)
    hourly = grouped[["price_es", "price_pt"]].mean().round(4)
    hourly["n_periods"] = grouped.size().astype("int16")
    hourly["published_utc"] = grouped["published_utc"].max()
    hourly["published_estimated"] = grouped["published_estimated"].any()
    hourly["downloaded_utc"] = grouped["downloaded_utc"].max()
    hourly = hourly.rename_axis("start_utc").reset_index()
    hourly["start_local"] = hourly["start_utc"].dt.tz_convert(MARKET_TZ)

    expected = (60 // native.groupby(hour)["resolution_min"].first()).to_numpy()
    incomplete = hourly["n_periods"].to_numpy() != expected
    if incomplete.any():
        log.warning("%d horas con cuartos incompletos", int(incomplete.sum()))
    return hourly[HOURLY_COLUMNS]


def annotate(native: pd.DataFrame) -> pd.DataFrame:
    """Añade hora local y publicación (regla OMIE: 13:00 Madrid de D-1). Ver ``meta``."""
    rule = meta.day_ahead_publication(native["start_utc"], meta.OMIE_PUBLICATION_LOCAL)
    return meta.annotate(native, rule)[NATIVE_COLUMNS]


# --------------------------------------------------------------------------- descarga


def _download(filename: str) -> bytes:
    resp = http.get(OMIE_DOWNLOAD_URL, params={"parents": "marginalpdbc", "filename": filename})
    if resp.status_code == 404 or looks_like_html(resp.content):
        raise OmieNotPublishedError(f"{filename}: no publicado (HTTP {resp.status_code})")
    resp.raise_for_status()
    return resp.content


def fetch_day(day: date) -> pd.DataFrame:
    """Descarga y parsea el fichero diario de ``day``.

    Cuando OMIE corrige un día lo republica como ``.2``, ``.3``... y retira la versión
    anterior (visto en 2023-05-28, 2025-10-30 y 2025-11-27), así que se prueban versiones.
    """
    content: bytes | None = None
    for version in range(1, MAX_FILE_VERSION + 1):
        try:
            content = _download(f"marginalpdbc_{day:%Y%m%d}.{version}")
            break
        except OmieNotPublishedError:
            continue
    if content is None:
        raise OmieNotPublishedError(f"{day}: ninguna versión publicada (1..{MAX_FILE_VERSION})")
    if version > 1:
        log.info("OMIE %s: usando la versión .%d", day, version)
    df = parse_marginalpdbc(content.decode("latin-1"), expected_day=day)
    df["downloaded_utc"] = meta.utc_now()
    return df


def parse_year_archive(content: bytes) -> pd.DataFrame:
    """Parsea un zip anual. Si hay varias versiones de un día (.1, .2...), usa la última."""
    latest: dict[str, tuple[int, str]] = {}
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        for name in zf.namelist():
            m = _MEMBER_RE.search(name)
            if m and int(m.group(2)) >= latest.get(m.group(1), (0, ""))[0]:
                latest[m.group(1)] = (int(m.group(2)), name)
        frames = [
            parse_marginalpdbc(zf.read(member).decode("latin-1"))
            for _, member in sorted(latest.values(), key=lambda v: v[1])
        ]
    if not frames:
        raise OmieFormatError("zip anual sin ficheros marginalpdbc")
    return pd.concat(frames, ignore_index=True)


def fetch_year_archive(year: int) -> pd.DataFrame | None:
    """Descarga el zip anual de ``year``; ``None`` si OMIE no lo ofrece."""
    try:
        content = _download(f"marginalpdbc_{year}.zip")
    except OmieNotPublishedError:
        return None
    df = parse_year_archive(content)
    df["downloaded_utc"] = meta.utc_now()
    return df


@dataclass
class DownloadResult:
    """Resultado de una descarga por rango: datos nativos (con metadatos) y días ausentes."""

    data: pd.DataFrame
    missing_days: list[date] = field(default_factory=list)


def _daterange(start: date, end: date) -> Iterable[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def download_range(start: date, end: date, *, workers: int = 4) -> DownloadResult:
    """Descarga los días ``start..end`` (inclusive).

    Para años ya cerrados intenta primero el zip anual (una petición en vez de 365) y,
    si no existe, cae a ficheros diarios descargados en paralelo con pocos hilos.
    """
    today = datetime.now(MARKET_TZ).date()
    frames: list[pd.DataFrame] = []
    pending: list[date] = []

    for year in range(start.year, end.year + 1):
        y_start, y_end = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        archive = fetch_year_archive(year) if year < today.year else None
        if archive is not None:
            mask = archive["delivery_date"].between(y_start, y_end)
            frames.append(archive[mask])
            have = set(archive.loc[mask, "delivery_date"])
            pending.extend(d for d in _daterange(y_start, y_end) if d not in have)
            log.info("OMIE %d: zip anual con %d días", year, len(have))
        else:
            pending.extend(_daterange(y_start, y_end))

    missing: list[date] = []

    def _one(day: date) -> pd.DataFrame | None:
        try:
            return fetch_day(day)
        except OmieNotPublishedError:
            missing.append(day)
            return None

    if pending:
        log.info("OMIE: descargando %d ficheros diarios (%s..%s)", len(pending), pending[0],
                 pending[-1])
        with ThreadPoolExecutor(max_workers=workers) as pool:
            frames.extend(f for f in pool.map(_one, pending) if f is not None)

    if not frames:
        return DownloadResult(pd.DataFrame(columns=NATIVE_COLUMNS), sorted(missing))
    data = pd.concat(frames, ignore_index=True).sort_values("start_utc").reset_index(drop=True)
    data = annotate(data)
    return DownloadResult(data=data, missing_days=sorted(missing))
