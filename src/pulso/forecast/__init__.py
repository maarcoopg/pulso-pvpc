"""Pronóstico diario emitido exclusivamente con datos publicados al corte."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from datetime import date, datetime, time
from pathlib import Path

import numpy as np
import pandas as pd

from pulso.backtest.cli import _git_version
from pulso.backtest.engine import _expected, _validate, as_of, prepare_data
from pulso.config import MARKET_TZ, OUTPUTS_DIR
from pulso.features import feature_run_time
from pulso.forecast import banda
from pulso.models.base import DataBundle
from pulso.models.baselines import Lag7Weekly, PersistenceLastDay
from pulso.models.lgbm import PARAMS_PATH, LightGBMDirect
from pulso.pvpc import PVPC_COLUMNS, estimate_pvpc, fit_pvpc

FORECAST_COLUMNS = [
    "run_date", "cutoff_utc", "model", "horizon", "target_date",
    "start_utc", "start_local", "yhat", "yhat_p10", "yhat_p90",
    *PVPC_COLUMNS,
]
HISTORY_COLUMNS = [*FORECAST_COLUMNS, "model_version", "params_hash"]
HISTORY_KEY = ["run_date", "model", "start_utc"]
MAIN_MODEL = "lgbm_meteo"
# Generación del modelo principal: v2 = LightGBM directo con previsión meteorológica.
MODEL_GENERATION = "v2"
log = logging.getLogger(__name__)


def run_forecast(
    data: DataBundle,
    run_date: date | str | None = None,
    run_time_local: str = "14:00",
    *, allow_future: bool = False,
    pasados: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Entrena LightGBM (con meteo) y rivales; no necesita reales de los días pronosticados.

    ``pasados`` (ver ``banda.pronosticos_pasados``) activa la banda adaptativa del modelo
    principal; sin ellos se publica la franja conformal de LightGBM.

    El modelo principal exige el dataset ``meteo`` (ya pasado por ``meteo_publication``):
    sin él falla en vez de degradarse en silencio a un modelo sin meteorología.
    """
    meteo = data.get("meteo")
    if meteo is None or meteo.empty:
        raise ValueError(
            f"{MAIN_MODEL} necesita el dataset meteo (data/raw/meteo_previous_runs) y está "
            "vacío o no existe; descárguelo con `python -m pulso.ingest --sources meteo`",
        )
    day = datetime.now(MARKET_TZ).date() if run_date is None else pd.Timestamp(run_date).date()
    run_time = time.fromisoformat(run_time_local)
    if run_time.tzinfo is not None:
        raise ValueError("run_time_local debe ser una hora local sin zona")
    cutoff = pd.Timestamp.combine(day, run_time).tz_localize(
        MARKET_TZ, ambiguous="raise", nonexistent="raise",
    ).tz_convert("UTC")
    future_cutoff = cutoff > pd.Timestamp(datetime.now(MARKET_TZ))
    if future_cutoff and not allow_future:
        raise ValueError(f"El corte {cutoff.isoformat()} está en el futuro; use --allow-future "
                         "solo para simulaciones sin histórico")
    visible = as_of(prepare_data(data), cutoff)
    spot = visible.get("spot_hourly", pd.DataFrame())
    if spot.empty:
        raise ValueError("Se requiere spot_hourly visible al corte")
    if visible.get("meteo", pd.DataFrame()).empty:
        raise ValueError(f"{MAIN_MODEL}: ninguna corrida meteo publicada al corte "
                         f"{cutoff.isoformat()}")
    if spot.start_utc.duplicated().any():
        raise ValueError("spot_hourly contiene horas duplicadas")
    pvpc_error = None
    try:
        pvpc_coefs = fit_pvpc(visible.get("redata_pvpc", pd.DataFrame()), spot, cutoff)
    except ValueError as exc:  # el PVPC es secundario: no debe impedir el pronóstico del spot
        pvpc_coefs, pvpc_error = None, f"PVPC no estimado: {exc}"
    models = [LightGBMDirect(use_meteo=True, name=MAIN_MODEL), PersistenceLastDay(), Lag7Weekly()]
    expected = _expected(day, range(2, 8))
    parts = []
    for model in models:
        with feature_run_time(run_time_local):
            model.fit({k: v.copy(deep=True) for k, v in visible.items()}, cutoff)
            prediction = model.predict(
                {k: v.copy(deep=True) for k, v in visible.items()}, day, cutoff, range(2, 8),
            )
        result = _validate(prediction, expected)
        result["model"] = model.name
        parts.append(result)
    published = _expected(day, [1]).merge(
        spot[["start_utc", "price_es"]], on="start_utc", how="left", validate="one_to_one",
    ).rename(columns={"price_es": "yhat"})
    available = bool(np.isfinite(published.yhat.to_numpy(dtype=float)).all())
    warnings = []
    if available:
        published["model"] = "omie_publicado"
        parts.append(published)
    else:
        message = (
            "OMIE D+1 no está publicado completo al corte: se omiten sus filas; "
            "el pronóstico utiliza los datos visibles disponibles."
        )
        log.warning(message)
        warnings.append(message)
    result = pd.concat(parts, ignore_index=True)
    info_banda = {"metodo": "conformal"}
    if pasados is not None and len(pasados):
        err = banda.errores(pasados, spot)  # solo precios visibles al corte
        result, info_banda = banda.ajustar(result, err, day, MAIN_MODEL)
    if pvpc_error:
        warnings.append(pvpc_error)
        for column in PVPC_COLUMNS:
            result[column] = np.nan
    else:
        result = estimate_pvpc(result, pvpc_coefs)
    result["run_date"], result["cutoff_utc"] = day, cutoff
    for column in ("start_utc", "start_local", "cutoff_utc"):
        result[column] = result[column].dt.as_unit("ns")
    result = result.reindex(columns=FORECAST_COLUMNS).sort_values(
        ["model", "start_utc"], ignore_index=True,
    )
    params_hash = hashlib.sha256(PARAMS_PATH.read_bytes()).hexdigest()
    git_version = _git_version()
    model_version = MODEL_GENERATION + "-" + (
        git_version[:12] if git_version and git_version != "unknown" else params_hash[:12]
    )
    metadata = {
        "allow_future": allow_future, "future_cutoff": bool(future_cutoff),
        "model_version": model_version, "params_hash": params_hash,
        "run_date": day.isoformat(), "cutoff_utc": cutoff.isoformat(),
        "run_time_local": run_time_local, "timezone": str(MARKET_TZ),
        "publication_rule": "published_utc <= cutoff_utc",
        "git_version": git_version,
        "main_model": models[0].name, "model_generation": MODEL_GENERATION,
        "use_meteo": True,
        "hyperparameters": {models[0].name: models[0].params},
        "quantiles": [0.1, 0.9], "conformal": models[0].conformal, "banda": info_banda,
        "seed": models[0].seed,
        "omie_d1_published": available, "warnings": warnings,
        "pvpc_coefs": pvpc_coefs,
        "data_until": {
            name: {
                "rows": len(frame),
                "start_utc": frame.start_utc.max().isoformat() if len(frame) else None,
                "published_utc": frame.published_utc.max().isoformat() if len(frame) else None,
            } for name, frame in visible.items()
        },
    }
    return result, metadata


def write_forecast(frame: pd.DataFrame, metadata: dict, output_dir: Path = OUTPUTS_DIR) -> None:
    """Reemplaza la emisión completa del día, incluso si D+1 deja de estar visible."""
    # Serialize every artifact before touching published files.
    payload = {**metadata, "columns": FORECAST_COLUMNS,
               "forecast": json.loads(frame[FORECAST_COLUMNS].to_json(
                   orient="records", date_format="iso"))}
    json_bytes = (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
                  + "\n").encode("utf-8")
    latest_bytes = frame[FORECAST_COLUMNS].to_parquet(index=False)
    payloads = []
    history_path = output_dir / "forecast_history.parquet"
    if not metadata.get("allow_future", False) and not metadata.get("future_cutoff", False):
        history = (pd.read_parquet(history_path).reindex(columns=HISTORY_COLUMNS)
                   if history_path.exists() else pd.DataFrame(columns=HISTORY_COLUMNS))
        days = pd.to_datetime(frame.run_date).dt.date
        history = history.loc[~pd.to_datetime(history.run_date).dt.date.isin(days)]
        current = frame.reindex(columns=HISTORY_COLUMNS).copy()
        current["model_version"] = metadata["model_version"]
        current["params_hash"] = metadata["params_hash"]
        history = pd.concat([history, current], ignore_index=True).drop_duplicates(
            HISTORY_KEY, keep="last",
        ).sort_values(HISTORY_KEY, ignore_index=True)
        for column in ("start_utc", "start_local", "cutoff_utc"):
            zone = MARKET_TZ if column == "start_local" else "UTC"
            history[column] = pd.to_datetime(history[column], utc=True).dt.tz_convert(
                zone,
            ).dt.as_unit("ns")
        payloads.append((history_path, history.to_parquet(index=False)))
    payloads.extend([
        (output_dir / "forecast_latest.parquet", latest_bytes),
        (output_dir / "forecast_latest.json", json_bytes),
    ])
    output_dir.mkdir(parents=True, exist_ok=True)
    staged, backups, replaced = {}, {}, []

    def stage(payload: bytes) -> Path:
        with tempfile.NamedTemporaryFile(dir=output_dir, suffix=".tmp", delete=False) as file:
            path = Path(file.name)
            try:
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                path.unlink(missing_ok=True)
                raise
        return path

    try:
        for path, payload in payloads:
            staged[path] = stage(payload)
            backups[path] = stage(path.read_bytes()) if path.exists() else None
        for path, _ in payloads:
            os.replace(staged[path], path)
            replaced.append(path)
    except BaseException:
        for path in reversed(replaced):
            if backups[path] is None:
                path.unlink(missing_ok=True)
            else:
                os.replace(backups[path], path)
        raise
    finally:
        for path in [*staged.values(), *backups.values()]:
            if path is not None:
                path.unlink(missing_ok=True)
