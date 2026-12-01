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
from pulso.ingest import omie, redata, storage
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
) -> None:
    """Actualiza una serie de REData con solape de unos días para recoger revisiones."""
    last = None if full else _last_local_day(directory)
    first = start or (
        last - timedelta(days=REDATA_OVERLAP_DAYS) if last else history_start
    )
    if first > end:
        return
    log.info("REData %s: %s..%s", name, first, end)
    storage.upsert_by_year(fetch(first, end), directory)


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
    p.add_argument("--sources", nargs="+", choices=["omie", "redata"], default=["omie", "redata"])
    p.add_argument("--start", type=date.fromisoformat, help="fecha inicial (AAAA-MM-DD)")
    p.add_argument("--end", type=date.fromisoformat, help="fecha final (por defecto, mañana)")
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
    return 0 if report_spot_quality() else 1


if __name__ == "__main__":
    sys.exit(main())
