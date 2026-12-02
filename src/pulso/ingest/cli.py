"""Punto de entrada de la ingesta: ``pulso-ingest`` (o ``python -m pulso.ingest``).

Es incremental: continúa desde lo último guardado en ``data/``. Ejemplos::

    pulso-ingest                     # actualiza OMIE y REData hasta hoy/mañana
    pulso-ingest --sources omie      # solo precios spot
    pulso-ingest --full              # rehace todo el histórico desde 2021
    pulso-ingest --check             # solo informa de huecos, sin descargar
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from pulso import config
from pulso.ingest import fuels, omie, openmeteo, redata, storage
from pulso.ingest.checks import check_hourly

log = logging.getLogger("pulso.ingest")

# REData revisa datos recientes: al actualizar se vuelven a pedir los últimos días.
REDATA_OVERLAP_DAYS = 3


def _today() -> date:
    return datetime.now(config.MARKET_TZ).date()


def _last_local_day(directory: Path) -> date | None:
    ts = storage.last_timestamp(directory)
    return None if ts is None else ts.tz_convert(config.MARKET_TZ).date()


def _stored_hole_days() -> list[date]:
    """Días de mercado con alguna hora ausente en la serie horaria ya guardada."""
    hourly = storage.read_dataset(config.SPOT_HOURLY_DIR)
    if hourly.empty:
        return []
    start, _ = omie.local_day_bounds_utc(config.HISTORY_START)
    missing = check_hourly(hourly["start_utc"], start=start).missing
    return sorted(set(missing.tz_convert(config.MARKET_TZ).date))


def _store_omie(result: omie.DownloadResult) -> None:
    storage.upsert_by_year(result.data, config.OMIE_RAW_DIR, key=("start_utc",))
    storage.upsert_by_year(omie.to_hourly(result.data), config.SPOT_HOURLY_DIR)


def ingest_omie(start: date | None, end: date, full: bool, workers: int) -> None:
    """Descarga precios OMIE pendientes y actualiza la serie nativa y la horaria.

    Además reintenta los días que quedaron como hueco en ejecuciones anteriores.
    """
    missing: list[date] = []
    if not full:
        for day in _stored_hole_days():
            log.info("OMIE: reintentando hueco %s", day)
            retry = omie.download_range(day, day, workers=1)
            _store_omie(retry)
            missing.extend(retry.missing_days)

    last = None if full else _last_local_day(config.OMIE_RAW_DIR)
    first = start or (last + timedelta(days=1) if last else config.HISTORY_START)
    if first > end:
        log.info("OMIE: nada nuevo que descargar (último día guardado %s)", last)
    else:
        result = omie.download_range(first, end, workers=workers)
        _store_omie(result)
        missing.extend(result.missing_days)

    today = _today()
    late = [d for d in missing if d > today]
    holes = [d for d in missing if d <= today]
    if late:
        log.info("OMIE: aún no publicado %s (normal antes de ~13:00)", ", ".join(map(str, late)))
    if holes:
        log.warning("OMIE: días sin fichero: %s", ", ".join(map(str, holes)))


def ingest_redata_series(
    name: str,
    directory: Path,
    fetch: Callable[[date, date], pd.DataFrame],
    history_start: date,
    start: date | None,
    end: date,
    full: bool,
    overlap_days: int = REDATA_OVERLAP_DAYS,
) -> None:
    """Actualiza una serie de REData con solape de unos días para recoger revisiones."""
    last = None if full else _last_local_day(directory)
    first = start or (
        last - timedelta(days=overlap_days) if last else history_start
    )
    if first > end:
        return
    log.info("REData %s: %s..%s", name, first, end)
    storage.upsert_by_year(fetch(first, end), directory)


def ingest_meteo(start: date | None, end: date, full: bool) -> None:
    """Descarga previsiones "de entonces" (Previous Runs) pendientes, en fechas UTC.

    Se vuelve a pedir desde 8 días antes de la última hora guardada (que suele ser futura,
    hasta hoy + 7): así se rellenan los plazos que aún no existían en la descarga anterior.
    """
    last = None if full else storage.last_timestamp(config.METEO_DIR)
    if start is not None:
        start = max(start, config.METEO_START)
    first = start or (
        max(config.METEO_START, last.tz_convert("UTC").date() - timedelta(days=8))
        if last is not None else config.METEO_START
    )
    if first > end:
        return
    frame = drop_unavailable_runs(openmeteo.download_range(first, end), _now_utc())
    storage.upsert_by_year(frame, config.METEO_DIR, key=("start_utc", "point", "lead_days"))


def ingest_fuel(name: str, start: date | None, end: date, full: bool) -> None:
    """Backfill from 2021, refreshing the current and previous year on updates."""
    directory = config.MIBGAS_DIR if name == "mibgas" else config.EUA_DIR
    fetch = fuels.fetch_mibgas if name == "mibgas" else fuels.fetch_eua
    key = ("start_utc", "product") if name == "mibgas" else ("start_utc",)
    last = None if full else _last_local_day(directory)
    first_year = start.year if start else (
        min(last.year, end.year - 1) if last else config.HISTORY_START.year
    )
    for year in range(max(config.HISTORY_START.year, first_year), end.year + 1):
        log.info("%s: %s", name, year)
        frame = fetch(year)
        if not frame.empty:
            days = frame["start_utc"].dt.tz_convert(config.MARKET_TZ).dt.date
            frame = frame.loc[(days >= (start or config.HISTORY_START)) & (days <= end)]
        storage.upsert_by_year(frame, directory, key=key)


def _now_utc() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def drop_unavailable_runs(frame: pd.DataFrame, now_utc: pd.Timestamp) -> pd.DataFrame:
    """Quita filas cuya corrida (floor_6h(T) - N días) aún no estaba disponible al descargar.

    Para horas futuras, Open-Meteo rellena los ``_previous_dayN`` que todavía no existen con
    la última corrida disponible. Guardarlos mezclaría plazos; se descartan y la siguiente
    descarga (con solape) los trae cuando la corrida real ya exista.
    """
    if frame.empty:
        return frame
    start = pd.to_datetime(frame["start_utc"], utc=True)
    init = start.dt.floor("6h") - pd.to_timedelta(frame["lead_days"].astype(int), unit="D")
    ready = init + pd.Timedelta(hours=config.METEO_AVAILABILITY_LAG_H) <= now_utc
    return frame.loc[ready.to_numpy()].reset_index(drop=True)


def report_spot_quality() -> bool:
    """Comprueba que la serie horaria de precios no tiene huecos ni duplicados."""
    hourly = storage.read_dataset(config.SPOT_HOURLY_DIR)
    if hourly.empty:
        log.warning("No hay serie horaria de precios todavía")
        return False
    start, _ = omie.local_day_bounds_utc(config.HISTORY_START)
    report = check_hourly(hourly["start_utc"], start=start)
    log.log(logging.INFO if report.ok else logging.WARNING, "Spot horario: %s", report.summary())
    if not report.ok:
        log.warning("Primeros huecos: %s", list(report.missing[:10]))
    return report.ok


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="pulso-ingest", description=__doc__.splitlines()[0])
    p.add_argument(
        "--sources", nargs="+", choices=["omie", "redata", "meteo", "generation", "mibgas", "eua"],
        default=["omie", "redata", "meteo", "generation", "mibgas", "eua"],
    )
    p.add_argument("--start", type=date.fromisoformat, help="fecha inicial (AAAA-MM-DD)")
    p.add_argument("--end", type=date.fromisoformat,
                   help="fecha final (mañana; meteo: hoy + 8 días)")
    p.add_argument("--full", action="store_true", help="ignora lo guardado y rehace el histórico")
    p.add_argument("--workers", type=int, default=4, help="descargas OMIE en paralelo")
    p.add_argument("--check", action="store_true", help="solo comprueba huecos, sin descargar")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Ejecuta la ingesta. Devuelve 0 si la serie de precios queda completa, 1 si no."""
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    meteo_failed = False
    generation_failed = False
    fuels_failed = False
    if not args.check:
        tomorrow = _today() + timedelta(days=1)
        end = args.end or tomorrow
        if "omie" in args.sources:
            ingest_omie(args.start, end, args.full, args.workers)
        if "redata" in args.sources:
            ingest_redata_series(
                "PVPC", config.PVPC_DIR, redata.fetch_pvpc, config.PVPC_START,
                args.start, end, args.full,
            )
            ingest_redata_series(
                "demanda", config.DEMAND_DIR, redata.fetch_demand, config.HISTORY_START,
                args.start, min(end, _today()), args.full,
            )
        if "generation" in args.sources:
            try:
                ingest_redata_series(
                    "generación", config.GENERATION_DIR, redata.fetch_generation,
                    config.HISTORY_START, args.start, min(end, _today()), args.full,
                    overlap_days=10,
                )
            except Exception:  # la generación no debe tumbar la ingesta de precios
                log.exception("Generación: la descarga ha fallado; se conserva lo ya guardado")
                generation_failed = True
        if "meteo" in args.sources:
            try:
                ingest_meteo(args.start, args.end or (_today() + timedelta(days=8)), args.full)
            except Exception:  # la meteo no debe tumbar la ingesta de precios
                log.exception("Meteo: la descarga ha fallado; se conserva lo ya guardado")
                meteo_failed = True
        for name in ("mibgas", "eua"):
            if name in args.sources:
                try:
                    ingest_fuel(name, args.start, min(end, _today()), args.full)
                except Exception:  # fuel failures must not interrupt other sources
                    log.exception("%s: download failed; previously stored data retained", name)
                    fuels_failed = True
    spot_ok = report_spot_quality()
    return 0 if spot_ok and not (meteo_failed or generation_failed or fuels_failed) else 1


if __name__ == "__main__":
    sys.exit(main())
