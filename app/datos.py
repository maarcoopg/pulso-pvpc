"""Lectura (solo lectura) de los ficheros que alimentan la web.

La web nunca entrena ni descarga: lee `data/outputs/` y, si falta el pronóstico
del día, usa datos de ejemplo con el mismo esquema y lo dice claramente.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

# Antes de importar nada de `pulso`: la carpeta de datos es la del repo, aunque el
# paquete esté instalado sin -e (en site-packages su PROJECT_ROOT no apunta aquí).
RAIZ_REPO = Path(__file__).resolve().parents[1]
os.environ.setdefault("PULSO_DATA_DIR", str(RAIZ_REPO / "data"))
OUTPUTS_DIR = Path(os.environ["PULSO_DATA_DIR"]) / "outputs"

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from ejemplo import forecast_de_ejemplo  # noqa: E402

TZ = "Europe/Madrid"

# Contrato de datos de forecast_latest.parquet / forecast_history.parquet
FORECAST_COLUMNS = (
    "run_date",
    "cutoff_utc",
    "model",
    "horizon",
    "target_date",
    "start_utc",
    "start_local",
    "yhat",
    "yhat_p10",
    "yhat_p90",
)
MODELO_PUBLICADO = "omie_publicado"
MODELO_PRINCIPAL = "lgbm_meteo"
MODELO_V1 = "lgbm_direct"  # respaldo mientras las salidas no traigan aún lgbm_meteo
REFERENCIA = "persistence_last_day"

# Nombres para humanos: (corto, técnico)
MODELOS = {
    "lgbm_meteo": (
        "Pulso (con meteo)", "LightGBM directo por horizonte con previsión meteorológica",
    ),
    "lgbm_direct": ("Pulso v1 (sin meteo)", "LightGBM directo por horizonte, sin meteorología"),
    "lasso_ar": ("LASSO-AR", "LASSO autorregresivo, inspirado en LEAR"),
    "persistence_last_day": ("Ref. persistencia", "repite el último día de precios ya publicado"),
    "lag7_weekly": ("Ref. semanal", "repite el mismo día de la semana anterior"),
}
ORDEN_MODELOS = ("lgbm_meteo", "lgbm_direct", "lasso_ar", "persistence_last_day", "lag7_weekly")


def modelo_principal(modelos) -> str:
    """lgbm_meteo si los datos lo traen; si solo hay salidas de v1, lgbm_direct."""
    presentes = set(modelos)
    if MODELO_PRINCIPAL not in presentes and MODELO_V1 in presentes:
        return MODELO_V1
    return MODELO_PRINCIPAL


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@dataclass(frozen=True)
class Pronostico:
    df: pd.DataFrame
    meta: dict
    es_ejemplo: bool
    avisos: tuple[str, ...] = field(default_factory=tuple)


# --- Avisos (un fichero roto no tumba la web: se dice en pantalla) ------------


def reiniciar_avisos() -> None:
    st.session_state["avisos_datos"] = []


def _avisar(msg: str) -> None:
    avisos = st.session_state.setdefault("avisos_datos", [])
    if msg not in avisos:
        avisos.append(msg)


def avisos() -> list[str]:
    return list(st.session_state.get("avisos_datos", []))


def _leer_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _avisar(f"No se pudo leer {path.name} ({type(exc).__name__}); se ignora.")
        return {}
    if not isinstance(data, dict):
        _avisar(f"{path.name} no tiene el formato esperado; se ignora.")
        return {}
    return data


# --- Pronóstico del día ------------------------------------------------------


@st.cache_data(show_spinner=False)
def _leer_forecast(path: str, mtime_key: float) -> pd.DataFrame:
    df = pd.read_parquet(path)
    faltan = [c for c in FORECAST_COLUMNS if c not in df.columns]
    if faltan:
        raise ValueError(f"forecast_latest.parquet no cumple el contrato; faltan {faltan}")
    return _normalizar(df)


def _normalizar(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    # La hora local sale siempre del instante UTC: así el día de 25 h tiene sus dos 02:00.
    df["start_local"] = df["start_utc"].dt.tz_convert(TZ)
    df["target_date"] = pd.to_datetime(df["target_date"]).dt.date
    df["run_date"] = pd.to_datetime(df["run_date"]).dt.date
    df["horizon"] = df["horizon"].astype(int)
    return df.sort_values(["model", "start_local"]).reset_index(drop=True)


def cargar_pronostico() -> Pronostico:
    parquet = OUTPUTS_DIR / "forecast_latest.parquet"
    meta_path = OUTPUTS_DIR / "forecast_latest.json"
    motivo = "Todavía no existe <code>forecast_latest.parquet</code>"
    if parquet.exists():
        try:
            df = _leer_forecast(str(parquet), _mtime(parquet))
            if df.empty:
                raise ValueError("el fichero está vacío")
            return Pronostico(df=df, meta=_leer_json(meta_path), es_ejemplo=False)
        except Exception as exc:  # fichero corrupto o esquema roto: no tumbar la web
            motivo = f"<code>forecast_latest.parquet</code> no se pudo leer ({type(exc).__name__})"
    df, meta = _forecast_ejemplo_cacheado()
    return Pronostico(df=_normalizar(df), meta=meta, es_ejemplo=True, avisos=(motivo,))


@st.cache_data(show_spinner=False)
def _forecast_ejemplo_cacheado() -> tuple[pd.DataFrame, dict]:
    return forecast_de_ejemplo()


# --- Backtest ---------------------------------------------------------------


@st.cache_data(show_spinner=False)
def _leer_resumen(path: str, mtime_key: float) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"value": str})


def cargar_resumen() -> pd.DataFrame | None:
    path = OUTPUTS_DIR / "backtest_summary.csv"
    if not path.exists():
        return None
    try:
        df = _leer_resumen(str(path), _mtime(path))
        necesarias = {"dimension", "value", "model", "mae", "skill", "coverage_p10_p90", "n"}
        if not necesarias.issubset(df.columns):
            raise ValueError("faltan columnas")
        return df
    except Exception as exc:
        _avisar(f"No se pudo leer backtest_summary.csv ({type(exc).__name__}).")
        return None


def cargar_meta_backtest() -> dict:
    return _leer_json(OUTPUTS_DIR / "backtest_metadata.json")


def cargar_validacion_pvpc() -> dict:
    """Resumen del error de la estimación del PVPC ({} si aún no existe)."""
    return _leer_json(OUTPUTS_DIR / "pvpc_validation_summary.json")


@st.cache_data(show_spinner=False)
def _leer_predicciones(path: str, mtime_key: float) -> pd.DataFrame:
    cols = ["model", "horizon", "start_local", "yhat", "y", "yhat_p10", "yhat_p90"]
    df = pd.read_parquet(path, columns=cols)
    df = df[df["model"] == modelo_principal(df["model"].unique())].drop(columns="model")
    df["start_local"] = pd.to_datetime(df["start_local"], utc=True).dt.tz_convert(TZ)
    df["mes"] = df["start_local"].dt.strftime("%Y-%m")
    return df.sort_values(["horizon", "start_local"]).reset_index(drop=True)


def cargar_predicciones() -> pd.DataFrame | None:
    path = OUTPUTS_DIR / "backtest_predictions.parquet"
    if not path.exists():
        return None
    try:
        return _leer_predicciones(str(path), _mtime(path))
    except Exception as exc:
        _avisar(f"No se pudo leer backtest_predictions.parquet ({type(exc).__name__}).")
        return None


def cobertura(df: pd.DataFrame) -> float:
    """Fracción de horas reales dentro de [P10, P90]; ignora horas sin real o sin banda."""
    ok = df[["y", "yhat_p10", "yhat_p90"]].notna().all(axis=1)
    d = df[ok]
    if d.empty:
        return float("nan")
    return float(((d["y"] >= d["yhat_p10"]) & (d["y"] <= d["yhat_p90"])).mean())


# --- Utilidades de presentación ---------------------------------------------

DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
MESES_LARGOS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)  # fmt: skip


def num(x: float, dec: int = 1) -> str:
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
