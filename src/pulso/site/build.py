"""Genera la web estática en site/ a partir de data/outputs (ver docstring del paquete)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from pulso.site import acertamos, web
from pulso.site.datos import (
    IMPUESTO_ELECTRICO,
    IVA,
    MODELO_PUBLICADO,
    PRESETS,
    TZ,
    Entradas,
    cargar,
    cobertura,
    fecha_corta,
    hora_local,
    mes_legible,
    modelo_principal,
)

RAIZ = Path(__file__).resolve().parents[3]
FORECAST_JSON = Path("data") / "forecast.json"
BACKTEST_DIR = Path("data") / "backtest"
WEB_JSON = Path("data") / "web.json"
ACERTAMOS_JSON = Path("data") / "acertamos.json"


def _iso(t) -> str:
    return pd.Timestamp(t).tz_convert("UTC").isoformat().replace("+00:00", "Z")


def _f(x, dec: int = 2):
    return None if x is None or pd.isna(x) else round(float(x), dec)


def _periodo(row, tiene_col: bool):
    if tiene_col and isinstance(row.get("tariff_period"), str):
        return row["tariff_period"]
    try:
        from pulso.pvpc import tariff_period

        return tariff_period(row["start_utc"])
    except Exception:
        return None


def separar(ent: Entradas) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(publicado D+1, pronóstico del modelo principal D+2…D+7), como la app."""
    fc_all = ent.forecast
    pub = fc_all[fc_all["model"] == MODELO_PUBLICADO].sort_values("start_utc")
    principal = modelo_principal(fc_all["model"].unique())
    fc = fc_all[(fc_all["model"] == principal) & (fc_all["horizon"] >= 2)].sort_values("start_utc")
    return pub.reset_index(drop=True), fc.reset_index(drop=True)


def forecast_json(ent: Entradas, pub: pd.DataFrame, fc: pd.DataFrame) -> dict:
    """Contrato de site/data/forecast.json (lo consume assets/ahorro.js)."""
    tiene_periodo = "tariff_period" in ent.forecast.columns
    dias = []
    for kind, df in (("publicado", pub), ("estimado", fc)):
        for d, g in df.groupby("target_date", sort=True):
            g = g.sort_values("start_utc")
            horas = []
            for _, r in g.iterrows():
                horas.append({
                    "start_utc": _iso(r["start_utc"]),
                    "label": hora_local(r["start_local"]),
                    "spot": _f(r["yhat"]),
                    "spot_p10": _f(r["yhat_p10"]),
                    "spot_p90": _f(r["yhat_p90"]),
                    "pvpc": _f(r.get("pvpc_eur_mwh")),
                    "pvpc_p10": _f(r.get("pvpc_p10")),
                    "pvpc_p90": _f(r.get("pvpc_p90")),
                    "period": _periodo(r, tiene_periodo),
                })  # fmt: skip
            dias.append({
                "date": d.isoformat(), "label": fecha_corta(d), "kind": kind,
                "horizon": int(g["horizon"].min()), "hours": horas,
            })  # fmt: skip
    dias.sort(key=lambda x: x["date"])
    por_h = (ent.val_pvpc or {}).get("mae_by_horizon")
    precision = None
    if isinstance(por_h, dict) and por_h:
        limpio = {}
        for k, v in por_h.items():
            v = v.get("mae") if isinstance(v, dict) else v
            if _f(v) is not None:
                limpio[str(k)] = _f(v, 3)
        precision = {"mae_by_horizon": limpio} if limpio else None
    run_date = ent.meta.get("run_date") or str(ent.forecast["run_date"].max())
    cutoff = ent.meta.get("cutoff_utc") or ent.forecast["cutoff_utc"].max()
    return {
        "run_date": str(run_date),
        "cutoff_utc": _iso(cutoff),
        "generated_utc": _iso(datetime.now(UTC).replace(microsecond=0)),
        "days": dias,
        "pvpc_accuracy": precision,
        "taxes": {"iee": IMPUESTO_ELECTRICO, "iva": IVA},
        "presets": [{"id": i, "name": n, "kwh": k, "hours": h} for i, n, k, h in PRESETS],
    }


def _leer_mes(carpeta: Path, dia, col: str) -> pd.DataFrame | None:
    """Datos de una fuente ingerida para el mes de ``dia`` (redata_pvpc_2026-12.parquet), o None.

    Acepta también el fichero anual antiguo (redata_pvpc_2026.parquet) por si aún no se migró.
    """
    files = [*carpeta.glob(f"*_{dia:%Y-%m}.parquet"), *carpeta.glob(f"*_{dia:%Y}.parquet")]
    try:
        partes = [pd.read_parquet(f, columns=["start_utc", col]) for f in sorted(files)]
    except Exception:
        return None
    if not partes:
        return None
    df = pd.concat(partes, ignore_index=True)
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    return df


def _real(datos_dir: Path, dia, es_pvpc: bool) -> pd.DataFrame | None:
    """Precio real ya ingerido del día local `dia`: PVPC de REE o OMIE mayorista."""
    carpeta, col = ((datos_dir / "raw" / "redata_pvpc", "pvpc_eur_mwh") if es_pvpc
                    else (datos_dir / "processed" / "spot_hourly", "price_es"))  # fmt: skip
    df = _leer_mes(carpeta, dia, col)
    if df is None:
        return None
    df = df[df["start_utc"].dt.tz_convert(TZ).dt.date == dia].rename(columns={col: "v"})
    return df[["start_utc", "v"]]


def _estimado(origen: pd.DataFrame, dia, es_pvpc: bool) -> pd.DataFrame | None:
    col = "pvpc_eur_mwh" if es_pvpc else "yhat"
    if origen.empty or col not in origen.columns:
        return None
    return origen.loc[origen["target_date"] == dia, ["start_utc", col]].rename(columns={col: "v"})


def _horas_del_dia(dia) -> list[pd.Timestamp]:
    """Inicio UTC de cada hora del día local `dia` (23, 24 o 25 según el cambio de hora)."""
    ini = pd.Timestamp(dia).tz_localize(TZ).tz_convert("UTC")
    fin = pd.Timestamp(dia + timedelta(days=1)).tz_localize(TZ).tz_convert("UTC")
    return list(pd.date_range(ini, fin, freq="h", inclusive="left"))


def hoy_json(datos_dir: Path, pub: pd.DataFrame, fc: pd.DataFrame, run_date) -> dict | None:
    """Datos del panel «Hoy en la luz»: el día del pronóstico y los dos siguientes.

    La web se regenera una vez al día, así que el navegador elige el día que toca según la hora
    de Madrid. Para cada día se usa lo mejor disponible: PVPC real (REE), PVPC estimado con el
    precio ya publicado de OMIE, precio mayorista real y, en último caso, el pronóstico.
    Solo se muestra: nada de esto entra en el pronóstico.
    """
    dias = []
    for k in range(3):
        d = run_date + timedelta(days=k)
        candidatos = [
            ("real", "PVPC real (REE)", True, lambda d=d: _real(datos_dir, d, True)),
            ("publicado", "PVPC estimado con el precio ya publicado de OMIE", True,
             lambda d=d: _estimado(pub, d, True)),
            ("real", "Precio mayorista real (OMIE)", False, lambda d=d: _real(datos_dir, d, False)),
            ("estimado", "PVPC estimado con el pronóstico de Pulso", True,
             lambda d=d: _estimado(fc, d, True)),
            ("estimado", "Precio mayorista estimado con el pronóstico de Pulso", False,
             lambda d=d: _estimado(fc, d, False)),
        ]  # fmt: skip
        for kind, fuente, es_pvpc, leer in candidatos:
            df = leer()
            if df is None:
                continue
            df = df.dropna(subset=["v"]).drop_duplicates("start_utc").sort_values("start_utc")
            if df["start_utc"].tolist() == _horas_del_dia(d):  # día completo: 23, 24 o 25 h
                dias.append((d, kind, fuente, df, es_pvpc))
                break
    if not dias:
        return None
    return {"days": [{
        "date": d.isoformat(), "label": fecha_corta(d), "kind": kind, "source": fuente,
        "pvpc": es_pvpc,
        "hours": [{"t": _iso(t), "label": hora_local(pd.Timestamp(t).tz_convert(TZ)), "v": _f(v)}
                  for t, v in zip(df["start_utc"], df["v"], strict=True)],
    } for d, kind, fuente, df, es_pvpc in dias]}  # fmt: skip


def _r(s: pd.Series, dec: int = 2) -> list:
    return [None if pd.isna(v) else round(float(v), dec) for v in s]


def serie_backtest(df: pd.DataFrame) -> dict:
    """Datos compactos de un horizonte x mes: instante UTC inicial (ms), desfases en horas
    solo si hay huecos, y valores con un decimal."""
    t = pd.to_datetime(df["start_utc"], utc=True)
    horas = ((t - t.iloc[0]) / pd.Timedelta(hours=1)).round().astype(int).tolist()
    out = {"t0": int(t.iloc[0].value // 1_000_000)}
    if horas != list(range(len(horas))):
        out["dt"] = horas
    for k, c in (("y", "y"), ("yhat", "yhat"), ("p10", "yhat_p10"), ("p90", "yhat_p90")):
        out[k] = _r(df[c], 1)
    return out


def explorador_backtest(ent: Entradas, salida: Path) -> dict | None:
    """Escribe un JSON por antelación x mes (meses completos); devuelve el índice para la web."""
    preds = ent.preds
    if preds is None or preds.empty:
        return None
    horizontes = sorted(int(h) for h in preds["horizon"].unique())
    meses = sorted(preds["mes"].unique())
    completos = [m for m in meses if (preds["mes"] == m).sum() >= 24 * 20 * len(horizontes)]
    meses_sel = completos or meses
    destino = salida / BACKTEST_DIR
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)
    stats: dict[str, dict] = {}
    for h in horizontes:
        todo_h = preds[preds["horizon"] == h]
        st = {"cov_h": _f(cobertura(todo_h) * 100, 0)}
        for m in meses_sel:
            sub = todo_h[todo_h["mes"] == m]
            if sub.empty:
                continue
            (destino / f"h{h}-{m}.json").write_text(
                json.dumps(serie_backtest(sub), separators=(",", ":")), encoding="utf-8"
            )
            st[m] = {"cov": _f(cobertura(sub) * 100, 0),
                     "mae": _f((sub["y"] - sub["yhat"]).abs().mean(), 1)}  # fmt: skip
        stats[str(h)] = st
    return {
        "horizontes": horizontes,
        "meses": [{"id": m, "label": mes_legible(m)} for m in meses_sel],
        "stats": stats, "h0": horizontes[0], "m0": meses_sel[-1],
    }  # fmt: skip


def _oraculo(outputs: Path, avisos: list[str]) -> dict | None:
    path = outputs / "ahorro_oraculo.json"
    if not path.exists():
        return None
    try:
        o = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        avisos.append("No se pudo leer ahorro_oraculo.json; se omite esa sección.")
        return None
    t = (o.get("titular") or {}).get("3") or {}
    claves = ("captura", "ahorro", "ahorro_oraculo", "arrepentimiento")
    # sin ahorro posible (p. ej. precios planos) no hay captura que mostrar
    return o if all(isinstance(t.get(c), (int, float)) for c in claves) else None


def construir(outputs: Path, salida: Path, url: str | None = None) -> dict:
    """Escribe site/data/*.json (los lee la app React de web/) y el favicon. Devuelve web.json."""
    ent = cargar(outputs)
    pub, fc = separar(ent)
    (salida / "data").mkdir(parents=True, exist_ok=True)
    (salida / "assets").mkdir(parents=True, exist_ok=True)
    viejas = salida / "data" / "figs"  # figuras Plotly de la web anterior
    if viejas.exists():
        shutil.rmtree(viejas)

    contrato = forecast_json(ent, pub, fc)
    (salida / FORECAST_JSON).write_text(
        json.dumps(contrato, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    run_date = pd.Timestamp(contrato["run_date"]).date()
    datos = web.datos_web(
        ent, pub, fc, contrato,
        # data/outputs -> data: el panel «Hoy en la luz» lee el precio real ya ingerido
        hoy=hoy_json(outputs.parent, pub, fc, run_date),
        oraculo=_oraculo(outputs, ent.avisos),
        backtest=explorador_backtest(ent, salida),
    )  # fmt: skip
    datos["url"] = (url or "").rstrip("/") or None
    acierto = acertamos.acertamos_json(outputs, acertamos.leer_precios(outputs.parent), ent.meta)
    datos["acertamos"] = bool(acierto)
    (salida / ACERTAMOS_JSON).write_text(
        json.dumps(acierto, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    (salida / WEB_JSON).write_text(
        json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    og = salida / "assets" / "og.png"
    origen_og = RAIZ / "docs" / "img" / "escritorio.png"
    if not og.exists() and origen_og.exists():
        shutil.copyfile(origen_og, og)
    return datos


def main(argv: list[str] | None = None) -> None:
    from pulso.config import OUTPUTS_DIR

    ap = argparse.ArgumentParser(prog="python -m pulso.site", description=__doc__)
    ap.add_argument("--outputs", type=Path, default=OUTPUTS_DIR, help="carpeta data/outputs")
    ap.add_argument("--site", type=Path, default=RAIZ / "site", help="carpeta de salida")
    ap.add_argument("--url", default=os.environ.get("PULSO_SITE_URL"),
                    help="URL pública (para og:image absoluta); o PULSO_SITE_URL")  # fmt: skip
    a = ap.parse_args(argv)
    construir(a.outputs, a.site, a.url)
    total = sum(p.stat().st_size for p in a.site.rglob("*") if p.is_file())
    print(f"Web generada en {a.site} ({total / 1024:.0f} KB)")
