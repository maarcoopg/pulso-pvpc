"""Comprobación mínima del pronóstico recién calculado antes de publicarlo.

Falla (y no se sube nada) si el pronóstico no es de hoy, si al modelo principal le faltan
horas o si hay precios vacíos o absurdos. GitHub avisa por correo cuando un workflow falla.
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

hoy = os.environ.get("FECHA") or datetime.now(ZoneInfo("Europe/Madrid")).date().isoformat()
meta = json.loads(Path("data/outputs/forecast_latest.json").read_text(encoding="utf-8"))
fc = pd.read_parquet("data/outputs/forecast_latest.parquet")
principal = fc[fc["model"] == meta["main_model"]]

errores = []
if meta["run_date"] != hoy:
    errores.append(f"run_date {meta['run_date']} no es hoy ({hoy})")
if sorted(principal["horizon"].unique()) != [2, 3, 4, 5, 6, 7]:
    errores.append(f"horizontes del modelo principal: {sorted(principal['horizon'].unique())}")
if not 6 * 23 <= len(principal) <= 6 * 25:
    errores.append(f"{len(principal)} horas para el modelo principal")
for columna in ["yhat", "yhat_p10", "yhat_p90"]:
    if principal[columna].isna().any():
        errores.append(f"{columna} tiene huecos")
if principal["yhat"].notna().any() and not principal["yhat"].between(-500, 3000).all():
    errores.append("precios fuera de rango (-500..3000 €/MWh)")
if principal["pvpc_eur_mwh"].isna().all():
    print("::warning::Pronóstico sin PVPC estimado (la calculadora usará el mayorista).")

for aviso in meta.get("warnings", []):
    print(f"::notice::{aviso}")
if errores:
    for e in errores:
        print(f"::error::{e}")
    sys.exit(1)
print(f"OK: pronóstico {meta['run_date']}, {len(principal)} horas del modelo principal.")
