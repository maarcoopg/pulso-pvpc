"""Vista «¿Acertamos?»: pronósticos publicados frente al precio real."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from pulso.site import acertamos


def _escenario(tmp_path):
    outputs = tmp_path / "data" / "outputs"
    spot_dir = tmp_path / "data" / "processed" / "spot_hourly"
    outputs.mkdir(parents=True)
    spot_dir.mkdir(parents=True)
    horas = pd.date_range("2026-12-01", "2026-12-12", freq="h", tz="Europe/Madrid",
                          inclusive="left").tz_convert("UTC")  # fmt: skip
    precio = pd.DataFrame({"start_utc": horas, "price_es": 100.0 + np.arange(len(horas)) % 24})
    precio.to_parquet(spot_dir / "spot_hourly_2026.parquet")
    filas = []
    for run in pd.date_range("2026-12-01", "2026-12-05", freq="D").date:
        for h in range(2, 8):
            t = run + timedelta(days=h)
            hs = pd.date_range(pd.Timestamp(t, tz="Europe/Madrid"), periods=24, freq="h")
            for modelo, sesgo in (("lgbm_meteo", 5.0), ("persistence_last_day", 20.0)):
                filas.append(pd.DataFrame({
                    "run_date": run, "model": modelo, "horizon": h, "target_date": t,
                    "start_utc": hs.tz_convert("UTC"), "yhat": 100.0 + np.arange(24) + sesgo,
                    "yhat_p10": 80.0, "yhat_p90": 200.0,
                }))  # fmt: skip
    pd.concat(filas).to_parquet(outputs / "forecast_history.parquet")
    return outputs


def test_acertamos_compara_cada_dia_con_su_precio_real(tmp_path):
    outputs = _escenario(tmp_path)
    a = acertamos.acertamos_json(outputs, acertamos.leer_precios(outputs.parent), {})
    # objetivos 3..12 dic, pero solo hay precio completo hasta el 11
    assert a["hasta"] == "2026-12-11" and a["desde"] == "2026-12-03"
    pulso = next(m for m in a["modelos"] if m["principal"])
    ref = next(m for m in a["modelos"] if m["id"] == "persistence_last_day")
    assert pulso["mae"] == 5.0 and ref["mae"] == 20.0
    dia = next(d for d in a["dias"] if d["date"] == "2026-12-08")
    assert [p["h"] for p in dia["pron"]] == [7, 6, 5, 4, 3]  # D+7 primero; D+2 sería del 6 (no hay)
    assert len(dia["horas"]) == len(dia["real"]) == 24
    assert all(p["mae"] == 5.0 and p["mae_ref"] == 20.0 and p["dentro"] == 100 for p in dia["pron"])
    assert a["franja"]["cobertura"] == 100.0


def test_sin_historial_no_hay_vista(tmp_path):
    outputs = tmp_path / "data" / "outputs"
    outputs.mkdir(parents=True)
    assert acertamos.acertamos_json(outputs, acertamos.leer_precios(outputs.parent), {}) is None
