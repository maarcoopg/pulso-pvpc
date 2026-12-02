"""Ejecuta los dos rivales: python -m pulso.backtest.cli."""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import UTC, date, datetime
from importlib import import_module
from pathlib import Path

import pandas as pd

from pulso.backtest.engine import run_backtest
from pulso.backtest.metrics import metric_table, summary_table
from pulso.config import (
    DEMAND_DIR,
    MARKET_TZ,
    METEO_DIR,
    OUTPUTS_DIR,
    PVPC_DIR,
    SPOT_HOURLY_DIR,
)
from pulso.features import meteo_publication
from pulso.ingest.storage import read_dataset
from pulso.models.baselines import Lag7Weekly, PersistenceLastDay


def last_complete_day(spot: pd.DataFrame) -> pd.Timestamp:
    """Último día local con todas sus horas, incluidos los cambios de hora."""
    if spot.empty:
        raise ValueError("No hay ning\u00fan d\u00eda spot completo")
    utc = pd.to_datetime(spot["start_utc"], utc=True)
    dates = utc.dt.tz_convert(MARKET_TZ).dt.date
    last_complete = None
    for target in sorted(dates.unique(), reverse=True):
        begin = pd.Timestamp(target, tz=MARKET_TZ)
        end = pd.Timestamp(target + pd.Timedelta(days=1), tz=MARKET_TZ)
        expected = pd.date_range(begin, end, freq="h", inclusive="left").tz_convert("UTC")
        observed = pd.DatetimeIndex(utc[dates.eq(target)]).sort_values()
        if observed.equals(expected):
            last_complete = pd.Timestamp(target)
            break
    if last_complete is None:
        raise ValueError("No hay ningún día spot completo")
    return last_complete


def _git_version() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _load_models(names):
    """Import optional model dependencies only when requested."""
    registry = {
        "lgbm": ("pulso.models.lgbm", "LightGBMDirect", {}),
        # Ablación: mismos parámetros congelados que lgbm, más las columnas f_meteo_*.
        "lgbm_meteo": (
            "pulso.models.lgbm", "LightGBMDirect", {"use_meteo": True, "name": "lgbm_meteo"},
        ),
        "lasso_ar": ("pulso.models.lasso_ar", "LassoAR", {}),
    }
    models = []
    for name in dict.fromkeys(names):
        if name == "lag7":
            models.append(Lag7Weekly())
        elif name == "persistence":
            models.append(PersistenceLastDay())
        else:
            module, cls, kwargs = registry[name]
            try:
                constructor = getattr(import_module(module), cls)
                models.append(constructor(**kwargs))
            except (ImportError, AttributeError) as exc:
                raise ValueError(f"Modelo {name} no disponible ({module}.{cls}): {exc}") from exc
    return models


def main(argv: list[str] | None = None) -> None:
    """Evalúa el intervalo solicitado y guarda resultados con metadatos."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models",
        nargs="+",
        choices=["lag7", "persistence", "lgbm", "lgbm_meteo", "lasso_ar"],
        default=["lag7", "persistence"],
    )
    parser.add_argument("--start-date", type=date.fromisoformat)
    parser.add_argument("--end-date", type=date.fromisoformat)
    parser.add_argument("--horizons", type=int, nargs="+", default=list(range(2, 8)))
    parser.add_argument("--refit-every-days", type=int, default=28)
    parser.add_argument("--run-time-local", default="14:00")
    args = parser.parse_args(argv)
    if any(h < 2 for h in args.horizons) or len(set(args.horizons)) != len(args.horizons):
        parser.error("Los horizontes deben ser únicos y >= 2")
    if args.refit_every_days < 1:
        parser.error("--refit-every-days debe ser positivo")
    data = {
        "spot_hourly": read_dataset(SPOT_HOURLY_DIR),
        "redata_demand": read_dataset(DEMAND_DIR),
        "redata_pvpc": read_dataset(PVPC_DIR),
    }
    meteo = read_dataset(METEO_DIR)
    if not meteo.empty:  # opcional: sin descargar, el bundle queda como antes
        data["meteo"] = meteo_publication(meteo)
    end_date = (
        pd.Timestamp(args.end_date)
        if args.end_date
        else (last_complete_day(data["spot_hourly"]) - pd.Timedelta(days=max(args.horizons)))
    )
    start_date = (
        pd.Timestamp(args.start_date)
        if args.start_date
        else (end_date - pd.DateOffset(months=12) + pd.Timedelta(days=1))
    )
    reference = PersistenceLastDay()
    try:
        # Persistence is always included to compute the headline skill score.
        models = _load_models([*args.models, "persistence"])
    except ValueError as exc:
        parser.error(str(exc))
    run_date = datetime.now(UTC).isoformat()
    predictions = run_backtest(
        models,
        data,
        start_date,
        end_date,
        horizons=args.horizons,
        run_time_local=args.run_time_local,
        refit_every_days=args.refit_every_days,
    )
    summary = summary_table(predictions, reference.name)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    predictions.to_parquet(OUTPUTS_DIR / "backtest_predictions.parquet", index=False)
    summary.to_csv(OUTPUTS_DIR / "backtest_summary.csv", index=False)
    metadata = {
        "models": [model.name for model in models],
        "interval": {"start_date": str(start_date.date()), "end_date": str(end_date.date())},
        "horizons": args.horizons,
        "refit_every_days": args.refit_every_days,
        "cutoff": {
            "run_time_local": args.run_time_local,
            "timezone": str(MARKET_TZ),
            "first_utc": predictions["cutoff_utc"].min().isoformat(),
            "last_utc": predictions["cutoff_utc"].max().isoformat(),
            "publication_rule": "published_utc <= cutoff_utc",
        },
        "run_date_utc": run_date,
        "git_version": _git_version(),
    }
    (OUTPUTS_DIR / "backtest_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(metric_table(predictions, reference.name, ("horizon",)).to_string(index=False))


if __name__ == "__main__":
    main()
