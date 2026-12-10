"""Datos de la vista «¿Acertamos?»: pronósticos publicados frente al precio que hubo después.

Solo usa el historial real (``forecast_history.parquet``: lo que la web publicó cada día) y el
precio mayorista ya ingerido. Para cada día con precio real se guardan los pronósticos que se
emitieron para él (de D+7 a D+2), y un resumen del error acumulado. También compara la franja
fija con la banda adaptativa (``pulso.forecast.banda``) en el backtest y en los días reales.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from pulso.forecast import banda
from pulso.site.datos import (
    MODELO_PRINCIPAL,
    MODELOS,
    REFERENCIA,
    TZ,
    fecha_corta,
    hora_local,
    mes_legible,
)

#: Modelos que se comparan (en este orden) si están en el historial.
COMPARADOS = (MODELO_PRINCIPAL, "lgbm_direct", "lag7_weekly", REFERENCIA)


def _horas_del_dia(dia: date) -> list[pd.Timestamp]:
    """Inicio UTC de cada hora del día local (23, 24 o 25 según el cambio de hora)."""
    ini = pd.Timestamp(dia).tz_localize(TZ).tz_convert("UTC")
    fin = pd.Timestamp(dia + timedelta(days=1)).tz_localize(TZ).tz_convert("UTC")
    return list(pd.date_range(ini, fin, freq="h", inclusive="left"))


def _f(x, dec: int = 1):
    return None if x is None or not np.isfinite(x) else round(float(x), dec)


def _lista(s: pd.Series, dec: int = 2) -> list:
    return [_f(v, dec) for v in s]


def leer_precios(datos_dir: Path) -> pd.DataFrame:
    """Precio mayorista horario ingerido (``data/processed/spot_hourly``)."""
    carpeta = datos_dir / "processed" / "spot_hourly"
    if not carpeta.exists():
        return pd.DataFrame(columns=["start_utc", "price_es"])
    df = pd.read_parquet(carpeta, columns=["start_utc", "price_es"])
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    return df.dropna().drop_duplicates("start_utc", keep="last")


def _historial(outputs: Path) -> pd.DataFrame | None:
    path = outputs / "forecast_history.parquet"
    if not path.exists():
        return None
    df = pd.read_parquet(path)
    df = df[df["horizon"] >= 2].copy()
    df["run_date"] = pd.to_datetime(df["run_date"]).dt.date
    df["target_date"] = pd.to_datetime(df["target_date"]).dt.date
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    df["horizon"] = df["horizon"].astype(int)
    return df


def _cobertura(d: pd.DataFrame, lo: str, hi: str) -> dict:
    d = d.dropna(subset=[lo, hi, "y"])
    if d.empty:
        return {"cobertura": None, "ancho": None, "n": 0}
    dentro = (d["y"] >= d[lo]) & (d["y"] <= d[hi])
    return {"cobertura": _f(dentro.mean() * 100), "ancho": _f((d[hi] - d[lo]).mean()),
            "n": len(d)}  # fmt: skip


def banda_json(outputs: Path, precios: pd.DataFrame, meta: dict) -> dict | None:
    """Franja fija (conformal de LightGBM) frente a la banda adaptativa."""
    pasados = banda.pronosticos_pasados(outputs, MODELO_PRINCIPAL)
    if pasados.empty or precios.empty:
        return None
    err = banda.errores(pasados, precios)
    sim = banda.simular(err).dropna(subset=["lo", "hi"])
    if sim.empty:
        return None
    hoy = meta.get("banda") or {}
    if hoy.get("metodo") != "adaptativa" and meta.get("run_date"):
        # el último pronóstico aún usó la franja fija: márgenes que tendría con la adaptativa
        dia = pd.Timestamp(meta["run_date"]).date()
        cal = banda.calibrar(err, dia, range(2, 8))
        hoy = {"metodo": "simulada", "escala": _f(cal.get("escala"), 2), "horizontes": {
            str(h): {"abajo": _f(c["abajo"], 2), "arriba": _f(c["arriba"], 2), "n": c["n"]}
            for h, c in cal.get("horizontes", {}).items()}} if cal else None  # fmt: skip
    real_dias = [{"run_date": d.isoformat(), "label": fecha_corta(d),
                  "publicada": _f((g["yhat_p90"] - g["yhat_p10"]).mean()),
                  "adaptativa": _f((g["hi"] - g["lo"]).mean())}
                 for d, g in sim[sim["origen"] == "real"].groupby("run_date")]  # fmt: skip
    sim["mes"] = pd.to_datetime(sim["target_date"]).dt.strftime("%Y-%m")
    por_mes = []
    for mes, g in sim[sim["origen"] == "backtest"].groupby("mes"):
        if len(g) < 24 * 7:  # mes con muy pocos días en el backtest
            continue
        fija, adapt = _cobertura(g, "yhat_p10", "yhat_p90"), _cobertura(g, "lo", "hi")
        por_mes.append({"mes": mes, "label": mes_legible(mes), "mae": _f(g["e"].abs().mean()),
                        "fija": fija, "adaptativa": adapt})  # fmt: skip
    origen = {}
    for nombre in ("backtest", "real"):
        g = sim[sim["origen"] == nombre]
        # en el backtest la franja guardada es la fija; en el historial real, la publicada
        origen[nombre] = {"fija" if nombre == "backtest" else "publicada":
                          _cobertura(g, "yhat_p10", "yhat_p90"),
                          "adaptativa": _cobertura(g, "lo", "hi")}  # fmt: skip
    return {"nominal": round(banda.COBERTURA * 100), "escala_dias": banda.ESCALA_DIAS,
            "ventana_dias": banda.VENTANA_DIAS, **origen, "por_mes": por_mes,
            "real_por_dia": real_dias, "hoy": hoy}  # fmt: skip


def _dia(d: date, real: pd.DataFrame, hist: pd.DataFrame) -> dict:
    horas = real["start_utc"].tolist()
    pron = []
    principal = hist[hist["model"] == MODELO_PRINCIPAL]
    ref = hist[hist["model"] == REFERENCIA]
    for (h, run), g in principal.groupby(["horizon", "run_date"]):
        g = g.set_index("start_utc").reindex(horas)
        r = ref[(ref["horizon"] == h) & (ref["run_date"] == run)].set_index("start_utc")
        y = real.set_index("start_utc")["y"]
        pron.append({
            "h": int(h), "run_date": run.isoformat(), "run_label": fecha_corta(run),
            "yhat": _lista(g["yhat"]), "lo": _lista(g["yhat_p10"]), "hi": _lista(g["yhat_p90"]),
            "mae": _f((g["yhat"] - y).abs().mean()),
            "mae_ref": _f((r["yhat"].reindex(horas) - y).abs().mean()) if len(r) else None,
            "dentro": _f((((y >= g["yhat_p10"]) & (y <= g["yhat_p90"])).mean()) * 100, 0),
        })  # fmt: skip
    pron.sort(key=lambda p: -p["h"])
    return {"date": d.isoformat(), "label": fecha_corta(d),
            "horas": [hora_local(pd.Timestamp(t).tz_convert(TZ)) for t in horas],
            "real": _lista(real["y"]), "pron": pron}  # fmt: skip


def acertamos_json(outputs: Path, precios: pd.DataFrame, meta: dict) -> dict | None:
    """Pronósticos publicados por día objetivo y error acumulado; None sin historial."""
    hist = _historial(outputs)
    if hist is None or hist.empty or precios.empty:
        return None
    y = precios.rename(columns={"price_es": "y"})
    con_y = hist.merge(y, on="start_utc", how="inner")
    principal = con_y[con_y["model"] == MODELO_PRINCIPAL]
    if principal.empty:
        return None
    # mismas horas para todos los modelos: las que tiene el principal
    claves = principal[["run_date", "horizon", "start_utc"]]
    comun = con_y.merge(claves, on=["run_date", "horizon", "start_utc"])
    comun = comun.assign(a=(comun["yhat"] - comun["y"]).abs())
    modelos = []
    for m in COMPARADOS:
        g = comun[comun["model"] == m]
        if len(g):
            modelos.append({"id": m, "nombre": MODELOS[m][0], "mae": _f(g["a"].mean()),
                            "principal": m == MODELO_PRINCIPAL})  # fmt: skip
    p = comun[comun["model"] == MODELO_PRINCIPAL]
    r = comun[comun["model"] == REFERENCIA]
    por_h = [{"h": int(h), "mae": _f(g["a"].mean()),
              "mae_ref": _f(r.loc[r["horizon"] == h, "a"].mean()), "n": len(g)}
             for h, g in p.groupby("horizon")]  # fmt: skip
    dias = []
    for d in sorted(principal["target_date"].unique(), reverse=True):
        real = y[pd.to_datetime(y["start_utc"]).dt.tz_convert(TZ).dt.date == d]
        real = real.sort_values("start_utc")
        if real["start_utc"].tolist() != _horas_del_dia(d):  # 23, 24 o 25 h, sin huecos
            continue
        dias.append(_dia(d, real, hist[hist["target_date"] == d]))
    if not dias:
        return None
    return {
        "desde": dias[-1]["date"], "hasta": dias[0]["date"], "n_dias": len(dias),
        "n_horas": len(p), "modelos": modelos, "por_h": por_h,
        "franja": _cobertura(principal, "yhat_p10", "yhat_p90"),
        "dias": dias, "banda": banda_json(outputs, precios, meta),
    }  # fmt: skip
