"""python -m pulso.forecast [--run-date YYYY-MM-DD] [--run-time-local 14:00]."""

import argparse
from datetime import date

from pulso.config import DEMAND_DIR, METEO_DIR, OUTPUTS_DIR, PVPC_DIR, SPOT_HOURLY_DIR
from pulso.features import meteo_publication
from pulso.forecast import MAIN_MODEL, banda, run_forecast, write_forecast
from pulso.ingest.storage import read_dataset


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-date", type=date.fromisoformat)
    parser.add_argument("--run-time-local", default="14:00")
    parser.add_argument("--allow-future", action="store_true",
                        help="Permitir simulaciones futuras sin escribir histórico")
    args = parser.parse_args(argv)
    data = {
        "spot_hourly": read_dataset(SPOT_HOURLY_DIR),
        "redata_demand": read_dataset(DEMAND_DIR),
        "redata_pvpc": read_dataset(PVPC_DIR),
    }
    # Obligatorio: run_forecast falla con un mensaje claro si viene vacío.
    data["meteo"] = meteo_publication(read_dataset(METEO_DIR))
    frame, metadata = run_forecast(data, args.run_date, args.run_time_local,
                                   allow_future=args.allow_future,
                                   pasados=banda.pronosticos_pasados(OUTPUTS_DIR, MAIN_MODEL))
    write_forecast(frame, metadata)
    print(f"Pronóstico {metadata['run_date']}: {len(frame)} filas guardadas.")


if __name__ == "__main__":
    main()
