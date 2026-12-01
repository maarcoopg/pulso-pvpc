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
