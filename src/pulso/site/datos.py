"""Lectura de data/outputs para la web estática (mismo criterio que app/datos.py, sin Streamlit).

A diferencia de la app, si falta el pronóstico del día el build falla: una web estática
no debe publicar una curva de ejemplo; se queda la versión anterior desplegada.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

TZ = "Europe/Madrid"

FORECAST_COLUMNS = (
    "run_date", "cutoff_utc", "model", "horizon", "target_date",
    "start_utc", "start_local", "yhat", "yhat_p10", "yhat_p90",
)  # fmt: skip
MODELO_PUBLICADO = "omie_publicado"
MODELO_PRINCIPAL = "lgbm_meteo"
MODELO_V1 = "lgbm_direct"
REFERENCIA = "persistence_last_day"

MODELOS = {
    "lgbm_meteo": (
        "Pulso (con meteo)", "LightGBM directo por horizonte con previsión meteorológica",
    ),
    "lgbm_direct": ("Pulso v1 (sin meteo)", "LightGBM directo por horizonte, sin meteorología"),
    "lasso_ar": ("LASSO-AR", "LASSO autorregresivo, inspirado en LEAR"),
    "persistence_last_day": ("Ref. persistencia", "repite el último día de precios ya publicado"),
    "lag7_weekly": ("Ref. semanal", "repite el mismo día de la semana anterior"),
}  # fmt: skip
ORDEN_MODELOS = ("lgbm_meteo", "lgbm_direct", "lasso_ar", "persistence_last_day", "lag7_weekly")

# --- Calculadora: mismos valores que app/ahorro.py (un test comprueba que coinciden) ---
IMPUESTO_ELECTRICO = 0.0511
IVA = 0.21
# (id, nombre, kWh, horas); "personalizado" lleva los valores por defecto de la app.
PRESETS: tuple[tuple[str, str, float, int], ...] = (
    ("coche", "Coche eléctrico", 40.0, 6),
    ("lavadora", "Lavadora", 1.0, 2),
    ("lavavajillas", "Lavavajillas", 1.2, 2),
    ("bomba", "Bomba de calor / ACS", 3.0, 3),
    ("personalizado", "Personalizado", 5.0, 3),
)


class DatosError(RuntimeError):
    """Faltan o están rotos los ficheros imprescindibles para publicar la web."""


def modelo_principal(modelos) -> str:
    presentes = set(modelos)
    if MODELO_PRINCIPAL not in presentes and MODELO_V1 in presentes:
        return MODELO_V1
    return MODELO_PRINCIPAL


@dataclass
class Entradas:
    forecast: pd.DataFrame
    meta: dict
    resumen: pd.DataFrame | None
    meta_bt: dict
    preds: pd.DataFrame | None
    val_pvpc: dict
    avisos: list[str] = field(default_factory=list)


def _leer_json(path: Path, avisos: list[str]) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        avisos.append(f"No se pudo leer {path.name} ({type(exc).__name__}); se ignora.")
        return {}
    if not isinstance(data, dict):
        avisos.append(f"{path.name} no tiene el formato esperado; se ignora.")
        return {}
    return data


def normalizar_forecast(df: pd.DataFrame) -> pd.DataFrame:
    faltan = [c for c in FORECAST_COLUMNS if c not in df.columns]
    if faltan:
        raise DatosError(f"forecast_latest.parquet no cumple el contrato; faltan {faltan}")
    df = df.copy()
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    df["start_local"] = df["start_utc"].dt.tz_convert(TZ)  # el día de 25 h tiene sus dos 02:00
    df["target_date"] = pd.to_datetime(df["target_date"]).dt.date
    df["run_date"] = pd.to_datetime(df["run_date"]).dt.date
    df["horizon"] = df["horizon"].astype(int)
    return df.sort_values(["model", "start_utc"]).reset_index(drop=True)


def leer_predicciones(path: Path) -> pd.DataFrame:
    cols = ["model", "horizon", "start_utc", "yhat", "y", "yhat_p10", "yhat_p90"]
    df = pd.read_parquet(path, columns=cols)
    df = df[df["model"] == modelo_principal(df["model"].unique())].drop(columns="model")
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    df["start_local"] = df["start_utc"].dt.tz_convert(TZ)
    df["mes"] = df["start_local"].dt.strftime("%Y-%m")
    df["horizon"] = df["horizon"].astype(int)
    return df.sort_values(["horizon", "start_utc"]).reset_index(drop=True)


def cargar(outputs: Path) -> Entradas:
    avisos: list[str] = []
    parquet = outputs / "forecast_latest.parquet"
    if not parquet.exists():
        raise DatosError(f"No existe {parquet}: no se publica una web sin pronóstico real.")
    forecast = normalizar_forecast(pd.read_parquet(parquet))
    if forecast.empty:
        raise DatosError("forecast_latest.parquet está vacío.")
    meta = _leer_json(outputs / "forecast_latest.json", avisos)

    resumen = None
    path = outputs / "backtest_summary.csv"
    if path.exists():
        try:
            resumen = pd.read_csv(path, dtype={"value": str})
            necesarias = {"dimension", "value", "model", "mae", "skill", "coverage_p10_p90", "n"}
            if not necesarias.issubset(resumen.columns):
                raise ValueError("faltan columnas")
        except Exception as exc:
            avisos.append(f"No se pudo leer backtest_summary.csv ({type(exc).__name__}).")
            resumen = None

    preds = None
    path = outputs / "backtest_predictions.parquet"
    if path.exists():
        try:
            preds = leer_predicciones(path)
        except Exception as exc:
            avisos.append(f"No se pudo leer backtest_predictions.parquet ({type(exc).__name__}).")

    return Entradas(
        forecast=forecast,
        meta=meta,
        resumen=resumen,
        meta_bt=_leer_json(outputs / "backtest_metadata.json", avisos),
        preds=preds,
        val_pvpc=_leer_json(outputs / "pvpc_validation_summary.json", avisos),
        avisos=avisos,
    )


def cobertura(df: pd.DataFrame) -> float:
    ok = df[["y", "yhat_p10", "yhat_p90"]].notna().all(axis=1)
    d = df[ok]
    if d.empty:
        return float("nan")
    return float(((d["y"] >= d["yhat_p10"]) & (d["y"] <= d["yhat_p90"])).mean())


def mae_horizonte(resumen: dict, h: int) -> float:
    por_h = resumen.get("mae_by_horizon") or {}
    if not isinstance(por_h, dict):
        return float("nan")
    v = por_h.get(str(h), por_h.get(h))
    if isinstance(v, dict):
        v = v.get("mae")
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


# --- Presentación -------------------------------------------------------------

DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
MESES_LARGOS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip


def num(x, dec: int = 1) -> str:
    """Formato español: 1.234,5. NaN/None -> raya."""
    if x is None or pd.isna(x):
        return "—"
    s = f"{x:,.{dec}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def fecha_corta(d) -> str:
    return f"{DIAS[d.weekday()]} {d.day} {MESES[d.month - 1]}"


def fecha_larga(d) -> str:
    return f"{d.day} de {MESES_LARGOS[d.month - 1]} de {d.year}"


def mes_legible(ym: str) -> str:
    y, m = ym.split("-")
    return f"{MESES[int(m) - 1]} {y}"


def hora_local(t: pd.Timestamp) -> str:
    """'HH:MM'; en el cambio de hora de octubre la hora repetida lleva (1ª) o (2ª)."""
    texto = f"{t:%H:%M}"
    una_h = pd.Timedelta(hours=1)
    if f"{t + una_h:%H:%M}" == texto:
        return f"{texto} (1ª)"
    if f"{t - una_h:%H:%M}" == texto:
        return f"{texto} (2ª)"
    return texto
