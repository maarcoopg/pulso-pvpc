# ruff: noqa: E501, RUF001  (textos de la web: tipografía española)
"""Contrato de site/data/web.json: todo lo que pinta la app React (web/) salvo la calculadora,
que lee site/data/forecast.json, y el explorador del backtest, que lee site/data/backtest/*.json.

Solo datos y textos planos: la presentación vive en web/. Mismas cifras y textos que la app
Streamlit (app/), que sigue siendo la referencia.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from pulso.site.datos import (
    MODELOS,
    ORDEN_MODELOS,
    REFERENCIA,
    TZ,
    Entradas,
    fecha_corta,
    fecha_larga,
    mae_horizonte,
    mes_legible,
    modelo_principal,
    num,
)

AUTOR = "Marco Padilla Gómez"
LINKEDIN = "https://www.linkedin.com/in/marco-padilla-gomez/"


def _iso(t) -> str:
    return pd.Timestamp(t).tz_convert("UTC").isoformat().replace("+00:00", "Z")


def _f(x, dec: int = 2):
    return None if x is None or pd.isna(x) else round(float(x), dec)


def _nominal(meta: dict) -> int:
    q = meta.get("quantiles") or [0.1, 0.9]
    try:
        return round((float(max(q)) - float(min(q))) * 100)
    except (TypeError, ValueError):
        return 80


def _veces(nominal: int) -> str:
    return f"{nominal // 10} de cada 10 veces" if nominal % 10 == 0 else f"el {nominal} % de las veces"


def _hero(resumen: pd.DataFrame | None, principal: str, dias_test) -> dict | None:
    if resumen is None:
        return None
    g = resumen[resumen["dimension"] == "global"].set_index("model")
    if principal not in g.index or REFERENCIA not in g.index:
        return None
    return {
        "skill": _f(g.loc[principal, "skill"], 4),
        "mae": _f(g.loc[principal, "mae"], 2),
        "mae_ref": _f(g.loc[REFERENCIA, "mae"], 2),
        "horas": int(g.loc[principal, "n"]),
        "dias_test": dias_test,
    }


def _texto_cobertura(resumen: pd.DataFrame | None, principal: str, nominal: int) -> str | None:
    if resumen is None:
        return None
    r = resumen[resumen["model"] == principal]
    cov = pd.to_numeric(r.loc[r["dimension"] == "horizon", "coverage_p10_p90"], errors="coerce")
    cov = cov.dropna()
    if cov.empty:
        return None
    lo, hi = cov.min() * 100, cov.max() * 100
    rango = f"un {num(lo)} %" if abs(hi - lo) < 0.05 else f"entre un {num(lo)} % y un {num(hi)} %"
    texto = f"La franja aspira al {nominal} %. En el periodo de test cubre {rango} según la antelación"
    meses = r[r["dimension"] == "month"].copy()
    meses["n"] = pd.to_numeric(meses["n"], errors="coerce")
    meses["cov"] = pd.to_numeric(meses["coverage_p10_p90"], errors="coerce")
    meses = meses[(meses["n"] >= 24 * 20) & meses["cov"].notna()]
    if hi < nominal - 1:
        texto += ": el precio se movió más de lo que el modelo esperaba"
        if not meses.empty:
            peor = meses.loc[meses["cov"].idxmin()]
            texto += (f", y en {mes_legible(str(peor['value']))} se quedó en un "
                      f"{num(peor['cov'] * 100, 0)} %")  # fmt: skip
        return texto + (". Por eso la franja publicada ahora se recalibra cada día con el error "
                        "reciente: ver «¿Acertamos?».")
    if lo > nominal + 1:
        return texto + ": es algo más ancha de lo necesario (conservadora)."
    return texto + ": está bien calibrada."


def _dia(d, df: pd.DataFrame, estimado: bool) -> dict | None:
    df = df.dropna(subset=["yhat"])
    if df.empty:
        return None
    baratas = df.nsmallest(3, "yhat").sort_values("start_utc")
    franja = None
    if estimado and baratas[["yhat_p10", "yhat_p90"]].notna().all(axis=None):
        franja = [_f(baratas["yhat_p10"].mean(), 0), _f(baratas["yhat_p90"].mean(), 0)]
    return {
        "date": d.isoformat(), "label": fecha_corta(d),
        "etiqueta": f"estimado D+{int(df['horizon'].iloc[0])}" if estimado else "publicado",
        "estimado": estimado, "media": _f(df["yhat"].mean(), 1),
        "baratas": [f"{t.hour:02d}" for t in baratas["start_local"]], "franja_baratas": franja,
        "curva": [_f(v, 1) for v in df["yhat"]],
    }  # fmt: skip


def _serie(pub: pd.DataFrame, fc: pd.DataFrame) -> list[dict]:
    filas = []
    for tipo, df in (("publicado", pub), ("estimado", fc)):
        for r in df.itertuples():
            filas.append({"t": _iso(r.start_utc), "v": _f(r.yhat, 1), "lo": _f(r.yhat_p10, 1),
                          "hi": _f(r.yhat_p90, 1), "tipo": tipo, "h": int(r.horizon)})  # fmt: skip
    return sorted(filas, key=lambda x: x["t"])


def _precision(resumen: pd.DataFrame | None, principal: str) -> dict | None:
    if resumen is None:
        return None
    hz = resumen[resumen["dimension"] == "horizon"].copy()
    hz["h"] = hz["value"].astype(int)
    modelos = []
    for m in ORDEN_MODELOS:
        d = hz[hz["model"] == m].sort_values("h")
        if d.empty:
            continue
        corto, tecnico = MODELOS[m]
        modelos.append({"id": m, "nombre": corto, "descripcion": tecnico, "principal": m == principal,
                        "mae": {str(h): _f(v, 2) for h, v in zip(d["h"], d["mae"], strict=True)}})  # fmt: skip
    sk = hz[hz["model"] == principal].sort_values("h")
    return {"modelos": modelos,
            "skill": {str(h): _f(v, 4) for h, v in zip(sk["h"], sk["skill"], strict=True)}}  # fmt: skip


def datos_web(ent: Entradas, pub: pd.DataFrame, fc: pd.DataFrame, contrato: dict, *,
              hoy: dict | None, oraculo: dict | None, backtest: dict | None) -> dict:  # fmt: skip
    meta, resumen = ent.meta, ent.resumen
    nominal, corte = _nominal(meta), str(meta.get("run_time_local") or "14:00")
    principal = modelo_principal(resumen["model"].unique()) if resumen is not None else "lgbm_meteo"
    run_date = pd.Timestamp(contrato["run_date"]).date()
    intervalo = ent.meta_bt.get("interval") or {}
    ini, fin = intervalo.get("start_date"), intervalo.get("end_date")
    try:
        dias_test = (pd.Timestamp(fin) - pd.Timestamp(ini)).days + 1 if ini and fin else None
        periodo = (f"del {fecha_larga(pd.Timestamp(ini).date())} al "
                   f"{fecha_larga(pd.Timestamp(fin).date())}" if ini and fin else None)  # fmt: skip
    except (TypeError, ValueError):
        dias_test = periodo = None

    d1 = meta.get("omie_d1_published")
    d1_publicado = (not pub.empty) if d1 is None else (bool(d1) and not pub.empty)
    manana = fecha_corta(run_date + pd.Timedelta(days=1))
    veces = _veces(nominal)
    if d1_publicado:
        titulo = "Precio publicado de mañana y pronóstico a 2–7 días."
        lead = (f"La línea clara es el precio de mañana ({manana}), ya publicado por OMIE. La azul "
                f"es el pronóstico para los días siguientes, con la franja donde debería caer el "
                f"precio {veces}.")  # fmt: skip
    else:
        titulo = "Pronóstico a 2–7 días, con su incertidumbre."
        lead = (f"Pronóstico del precio para los próximos días, con la franja donde debería caer "
                f"{veces}. A las {corte} del {fecha_corta(run_date)} OMIE aún no había publicado "
                f"completo el precio de mañana ({manana}), así que hoy no se muestra.")  # fmt: skip

    dias = [_dia(d, df, estimado=False) for d, df in pub.groupby("target_date")]
    dias += [_dia(d, df, estimado=True) for d, df in fc.groupby("target_date")]
    ancho = (fc["yhat_p90"] - fc["yhat_p10"]).median() if not fc.empty else np.nan

    val = ent.val_pvpc or {}
    mae2, mae7 = mae_horizonte(val, 2), mae_horizonte(val, 7)
    precision_pvpc = None
    if pd.notna(mae2):
        extra = f" y {num(mae7, 0)} €/MWh a 7 días" if pd.notna(mae7) else ""
        precision_pvpc = (f"La estimación del PVPC se equivoca de media {num(mae2, 0)} €/MWh a 2 "
                          f"días vista ({num(mae2 / 10, 1)} céntimos por kWh){extra}.")  # fmt: skip
    con_pvpc = [any(h["pvpc"] is not None for h in d["hours"]) for d in contrato["days"]]

    return {
        "generado": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "run_date": run_date.isoformat(), "actualizado": fecha_larga(run_date), "corte": corte,
        "nominal": nominal, "avisos": list(ent.avisos), "autor": AUTOR, "linkedin": LINKEDIN,
        "hero": _hero(resumen, principal, dias_test),
        "proximos": {"titulo": titulo, "lead": lead, "d1_publicado": d1_publicado,
                     "serie": _serie(pub, fc), "dias": [d for d in dias if d],
                     "ancho_franja": _f(ancho, 0)},
        "precision": _precision(resumen, principal),
        "cobertura": _texto_cobertura(resumen, principal, nominal),
        "backtest": backtest,
        "calculadora": {"sin_pvpc": not all(con_pvpc), "con_pvpc": any(con_pvpc),
                        "precision": precision_pvpc},
        "hoy": hoy, "oraculo": oraculo, "periodo": periodo, "tz": TZ,
    }
