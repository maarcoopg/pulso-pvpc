"""Constantes compartidas del proyecto: rutas, zona horaria, fechas y fuentes."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo


# --- Rutas -----------------------------------------------------------------
def _find_project_root() -> Path:
    for start in (Path(__file__).resolve().parent, Path.cwd().resolve()):
        for candidate in (start, *start.parents):
            if (candidate / "pyproject.toml").is_file():
                return candidate
    return Path.cwd().resolve()


PROJECT_ROOT: Path = _find_project_root()
DATA_DIR: Path = Path(
    os.environ.get("PULSO_DATA_DIR", PROJECT_ROOT / "data"),
).expanduser().resolve()
RAW_DIR: Path = DATA_DIR / "raw"
PROCESSED_DIR: Path = DATA_DIR / "processed"
OUTPUTS_DIR: Path = DATA_DIR / "outputs"

# Datasets (cada uno es una carpeta con un Parquet por año, ver ingest/storage.py)
OMIE_RAW_DIR: Path = RAW_DIR / "omie_marginal"  # resolución nativa (60 o 15 min)
SPOT_HOURLY_DIR: Path = PROCESSED_DIR / "spot_hourly"  # precio spot agregado a hora
PVPC_DIR: Path = RAW_DIR / "redata_pvpc"  # PVPC real horario (REE)
DEMAND_DIR: Path = RAW_DIR / "redata_demand"  # demanda peninsular horaria (REE)
# Previsiones meteo "de entonces" (Open-Meteo Previous Runs), formato largo:
# start_utc, point, lead_days (1..7), una columna por variable de METEO_VARIABLES.
METEO_DIR: Path = RAW_DIR / "meteo_previous_runs"
# Generación peninsular diaria por tecnología (REE): start_utc = inicio del día local,
# columnas wind_mwh, solar_pv_mwh, solar_thermal_mwh + published_utc (regla conservadora).
GENERATION_DIR: Path = RAW_DIR / "redata_generation"
# Combustibles (fase 6c). Una fila por día de negociación (trading_date, fecha local):
#   MIBGAS: start_utc (00:00 Madrid del trading day), product, price_eur_mwh, published_utc.
#   EUA (subasta primaria EEX): start_utc (00:00 Madrid del día), price_eur_t, published_utc.
MIBGAS_DIR: Path = RAW_DIR / "mibgas"
EUA_DIR: Path = RAW_DIR / "eex_eua_auctions"

# --- Tiempo ----------------------------------------------------------------
# Todo se guarda en UTC; Europe/Madrid solo para interpretar fechas de mercado y mostrar.
MARKET_TZ = ZoneInfo("Europe/Madrid")
HISTORY_START: date = date(2021, 1, 1)
# Primer día de entrega con subasta diaria en cuartos de hora (MTU 15 min).
OMIE_QUARTER_HOUR_START: date = date(2025, 10, 1)
# Primer día con PVPC 2.0TD (estructura tarifaria actual) en REData.
PVPC_START: date = date(2021, 6, 1)

# --- Fuentes ---------------------------------------------------------------
OMIE_DOWNLOAD_URL = "https://www.omie.es/es/file-download"
REDATA_BASE_URL = "https://apidatos.ree.es/es/datos"
# Identificador de sistema eléctrico peninsular en REData.
REDATA_PENINSULAR_GEO_ID = 8741

HTTP_USER_AGENT = "pulso-pvpc/0.1 (open-data forecasting project)"
HTTP_TIMEOUT_S = 30

# --- Meteorología (fase 6) ----------------------------------------------------
OPENMETEO_PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
# Modelo fijo (no "best_match", que puede cambiar de modelo con el tiempo).
# Su histórico en Previous Runs empieza en marzo de 2024.
METEO_MODEL = "ecmwf_ifs025"
METEO_START: date = date(2024, 3, 1)
METEO_VARIABLES: tuple[str, ...] = ("wind_speed_100m", "shortwave_radiation", "temperature_2m")
METEO_MAX_LEAD_DAYS = 7
# Puntos representativos: nombre -> (latitud, longitud, papel).
METEO_POINTS: dict[str, tuple[float, float, str]] = {
    "burgos": (42.34, -3.70, "viento"),
    "galicia": (43.00, -7.90, "viento"),
    "zaragoza": (41.65, -0.89, "viento"),
    "sevilla": (37.39, -5.98, "sol"),
    "ciudad_real": (38.99, -3.93, "sol"),
    "badajoz": (38.88, -6.97, "sol"),
    "madrid": (40.42, -3.70, "temperatura"),
    "barcelona": (41.39, 2.17, "temperatura"),
}
# Regla anti-fuga: el valor `_previous_dayN` de la hora T sale de una corrida iniciada
# como muy tarde en T - N*24h (comprobado empíricamente: bloques de 6 h, init = floor6(T) - N días).
# Una corrida se considera disponible METEO_AVAILABILITY_LAG_H horas después de su inicio.
# Con el corte de las 14:00 de Madrid (12-13 UTC) solo vale la corrida de las 00 UTC del día.
METEO_AVAILABILITY_LAG_H = 8

# Generación diaria REE: el día X se observa publicado ~6 días después; se usa X+7 a las
# 00:00 de Madrid como publicación (margen de un día) y se documenta como supuesto.
GENERATION_PUBLICATION_LAG_DAYS = 7

# --- Combustibles (fase 6c) ---------------------------------------------------
MIBGAS_URL = "https://www.mibgas.es/en/file-access/MIBGAS_Data_{year}.csv?path=AGNO_{year}/XLS"
MIBGAS_PRODUCTS: tuple[str, ...] = ("GDAES_D+1", "GMAES")  # día siguiente PVB y mes siguiente
EEX_EUA_URL = (
    "https://public.eex-group.com/eex/eua-auction-report/"
    "emission-spot-primary-market-auction-report-{year}-data.xlsx"
)
# Regla anti-fuga conservadora: un precio de combustible del día de negociación X se
# considera publicado a las 00:00 de Madrid de X+1 (cierre de mercado y publicación por la
# tarde de X). Con el corte de las 14:00 de D, solo se usan días <= D-1.
FUEL_PUBLICATION_LAG_DAYS = 1
