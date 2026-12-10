"""Web estática (python -m pulso.site): build con datos reales y sintéticos, contrato y DST."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pulso.site import build, datos

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "app"))

import ahorro  # noqa: E402
from ejemplo import forecast_de_ejemplo  # noqa: E402

CLAVES = {"run_date", "cutoff_utc", "generated_utc", "days", "pvpc_accuracy", "taxes", "presets"}
CLAVES_DIA = {"date", "label", "kind", "horizon", "hours"}
CLAVES_HORA = {"start_utc", "label", "spot", "spot_p10", "spot_p90", "pvpc", "pvpc_p10",
               "pvpc_p90", "period"}  # fmt: skip
CLAVES_WEB = {"generado", "run_date", "actualizado", "corte", "nominal", "avisos", "autor",
              "linkedin", "hero", "proximos", "precision", "cobertura", "backtest", "calculadora",
              "hoy", "oraculo", "periodo", "tz", "url"}  # fmt: skip


def _salidas_sinteticas(carpeta: Path, run_date: date, pvpc: bool = False) -> Path:
    """data/outputs mínimo: pronóstico de ejemplo + backtest de 2 meses y 2 horizontes."""
    carpeta.mkdir(parents=True, exist_ok=True)
    df, meta = forecast_de_ejemplo(run_date)
    if pvpc:
        df["pvpc_eur_mwh"] = df["yhat"] * 0.9 + 60
        df["pvpc_p10"] = df["yhat_p10"] * 0.9 + 60
        df["pvpc_p90"] = df["yhat_p90"] * 0.9 + 60
    df.to_parquet(carpeta / "forecast_latest.parquet")
    (carpeta / "forecast_latest.json").write_text(json.dumps(meta), encoding="utf-8")

    utc = pd.date_range("2026-02-01", "2026-04-01", freq="h", inclusive="left", tz="Europe/Madrid")
    utc = utc.tz_convert("UTC")
    rng = np.random.default_rng(1)
    filas = []
    for m in ("lgbm_meteo", "persistence_last_day"):
        for h in (2, 3):
            y = 80 + 30 * np.sin(np.arange(len(utc)) / 24 * 2 * np.pi)
            yhat = y + rng.normal(0, 8, len(y))
            filas.append(pd.DataFrame({
                "model": m, "horizon": h, "start_utc": utc, "start_local": utc,
                "yhat": yhat, "y": y, "yhat_p10": yhat - 15, "yhat_p90": yhat + 15,
            }))  # fmt: skip
    pd.concat(filas).to_parquet(carpeta / "backtest_predictions.parquet")
    resumen = []
    for m, mae in (("lgbm_meteo", 20.0), ("persistence_last_day", 25.0)):
        resumen.append(("global", "all", m, 2000, mae, 1 - mae / 25, 0.78))
        for h in (2, 3):
            resumen.append(("horizon", str(h), m, 1000, mae + h, 1 - (mae + h) / (25 + h), 0.77))
        resumen.append(("month", "2026-02", m, 672, mae, 0.1, 0.70))
    pd.DataFrame(resumen, columns=["dimension", "value", "model", "n", "mae", "skill",
                                   "coverage_p10_p90"]).to_csv(carpeta / "backtest_summary.csv",
                                                               index=False)  # fmt: skip
    (carpeta / "backtest_metadata.json").write_text(json.dumps(
        {"interval": {"start_date": "2026-02-01", "end_date": "2026-03-31"}}), encoding="utf-8")
    (carpeta / "pvpc_validation_summary.json").write_text(json.dumps(
        {"mae_by_horizon": {"2": 22.4, "7": 27.7}, "test_start": "2025-11-25",
         "test_end": "2026-11-24"}), encoding="utf-8")  # fmt: skip
    return carpeta


def _comprobar_contrato(site: Path) -> dict:
    fc = json.loads((site / "data" / "forecast.json").read_text(encoding="utf-8"))
    assert set(fc) == CLAVES
    assert fc["taxes"] == {"iee": 0.0511, "iva": 0.21}
    assert fc["days"], "sin días"
    for d in fc["days"]:
        assert set(d) == CLAVES_DIA
        assert d["kind"] in ("publicado", "estimado")
        assert 1 <= d["horizon"] <= 7
        assert (d["kind"] == "publicado") == (d["horizon"] == 1)
        utc = [h["start_utc"] for h in d["hours"]]
        assert utc == sorted(utc) and len(set(utc)) == len(utc)
        for h in d["hours"]:
            assert set(h) == CLAVES_HORA
            assert h["period"] in ("P1", "P2", "P3", None)
            assert isinstance(h["spot"], (int, float))
    web = json.loads((site / "data" / "web.json").read_text(encoding="utf-8"))
    assert set(web) == CLAVES_WEB
    assert web["run_date"] == fc["run_date"]
    assert {d["date"] for d in web["proximos"]["dias"]} == {d["date"] for d in fc["days"]}
    assert all(len(d["curva"]) == len(dfc["hours"]) for d, dfc in zip(
        web["proximos"]["dias"], sorted(fc["days"], key=lambda x: x["date"]), strict=True))
    assert (site / "assets" / "og.png").exists()
    assert not (site / "index.html").exists()  # la página la compila web/ (Vite)
    return fc


def _web(site: Path) -> dict:
    return json.loads((site / "data" / "web.json").read_text(encoding="utf-8"))


@pytest.fixture
def site(tmp_path):
    s = tmp_path / "site"
    (s / "assets").mkdir(parents=True)
    return s


@pytest.mark.skipif(not (RAIZ / "data" / "outputs" / "forecast_latest.parquet").exists(),
                    reason="sin salidas reales")  # fmt: skip
def test_build_con_datos_reales(site):
    ctx = build.construir(RAIZ / "data" / "outputs", site)
    fc = _comprobar_contrato(site)
    assert ctx["hero"]["skill"] > 0  # hay backtest: la cifra del hero sale del resumen
    # D+2..D+7 siempre; D+1 (publicado) solo si OMIE lo había publicado al corte
    assert len(fc["days"]) in (6, 7)
    assert sum(d["kind"] == "estimado" for d in fc["days"]) == 6
    assert ctx["precision"]["modelos"] and ctx["oraculo"] is not None
    # el explorador del backtest tiene un fichero por antelación x mes
    assert len(list((site / "data" / "backtest").glob("h*-*.json"))) >= 6
    total = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
    assert total < 3_000_000


@pytest.mark.parametrize(("run_date", "dia_dst", "horas"), [
    (date(2026, 10, 23), "2026-10-25", 25),  # octubre: 25 h, dos 02:00
    (date(2027, 3, 26), "2027-03-28", 23),   # marzo: 23 h, sin 02:00
])  # fmt: skip
def test_build_sintetico_y_cambio_de_hora(tmp_path, site, run_date, dia_dst, horas):
    out = _salidas_sinteticas(tmp_path / "outputs", run_date)
    build.construir(out, site, url="https://ejemplo.test")
    fc = _comprobar_contrato(site)
    dias = {d["date"]: d for d in fc["days"]}
    assert len(dias[dia_dst]["hours"]) == horas
    etiquetas = [h["label"] for h in dias[dia_dst]["hours"]]
    if horas == 25:
        assert "02:00 (1ª)" in etiquetas and "02:00 (2ª)" in etiquetas
    else:
        assert not any(e.startswith("02:") for e in etiquetas)
    assert all(len(d["hours"]) == 24 for k, d in dias.items() if k != dia_dst)
    assert fc["pvpc_accuracy"] == {"mae_by_horizon": {"2": 22.4, "7": 27.7}}
    web = _web(site)
    assert web["url"] == "https://ejemplo.test"
    assert web["calculadora"]["sin_pvpc"] and not web["calculadora"]["con_pvpc"]
    # la serie del gráfico de próximos días recorre las horas reales, también en el cambio de hora
    assert len(web["proximos"]["serie"]) == sum(len(d["hours"]) for d in fc["days"])
    # 2 horizontes x 2 meses completos
    assert sorted(p.name for p in (site / "data" / "backtest").glob("*.json")) == [
        "h2-2026-02.json", "h2-2026-03.json", "h3-2026-02.json", "h3-2026-03.json"]
    serie = json.loads((site / "data" / "backtest" / "h2-2026-03.json").read_text("utf-8"))
    assert len(serie["y"]) == 31 * 24 - 1  # marzo de 2026 tiene un día de 23 h


def test_pvpc_en_contrato_oculta_aviso(tmp_path, site):
    out = _salidas_sinteticas(tmp_path / "outputs", date(2026, 12, 1), pvpc=True)
    build.construir(out, site)
    fc = _comprobar_contrato(site)
    assert all(h["pvpc"] is not None for d in fc["days"] for h in d["hours"])
    calc = _web(site)["calculadora"]
    assert not calc["sin_pvpc"] and calc["con_pvpc"]
    assert calc["precision"].startswith("La estimación del PVPC se equivoca de media 22 €/MWh")


def test_sin_pronostico_no_publica(tmp_path, site):
    with pytest.raises(datos.DatosError):
        build.construir(tmp_path / "vacio", site)


def test_presets_e_impuestos_iguales_que_la_app():
    assert datos.IMPUESTO_ELECTRICO == ahorro.IMPUESTO_ELECTRICO
    assert datos.IVA == ahorro.IVA
    app = {n: v or ahorro.PERSONALIZADO_DEFECTO for n, v in ahorro.PRESETS.items()}
    site = {n: (k, h) for _, n, k, h in datos.PRESETS}
    assert site == app
    assert datos.PRESETS[0][0] == "coche"


def _anual(carpeta: Path, nombre: str, col: str, dia: str, valor: float, horas: int = 24) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    t = pd.date_range(dia, periods=horas, freq="h", tz="Europe/Madrid").tz_convert("UTC")
    pd.DataFrame({"start_utc": t, col: valor + np.arange(horas)}).to_parquet(
        carpeta / f"{nombre}_{t[0].tz_convert(datos.TZ):%Y-%m}.parquet")


def test_panel_hoy_prefiere_el_precio_real(tmp_path, site):
    out = _salidas_sinteticas(tmp_path / "data" / "outputs", date(2026, 12, 1), pvpc=True)
    _anual(tmp_path / "data" / "raw" / "redata_pvpc", "redata_pvpc", "pvpc_eur_mwh",
           "2026-12-01", 150.0)
    ctx = build.construir(out, site)
    dias = {d["date"]: d for d in ctx["hoy"]["days"]}
    assert list(dias) == ["2026-12-01", "2026-12-02", "2026-12-03"]
    hoy = dias["2026-12-01"]
    assert (hoy["kind"], hoy["pvpc"], hoy["source"]) == ("real", True, "PVPC real (REE)")
    assert hoy["hours"][0] == {"t": "2026-11-30T23:00:00Z", "label": "00:00", "v": 150.0}
    # sin PVPC real de los días siguientes: estimaciones de la web (publicado o pronóstico)
    assert dias["2026-12-02"]["kind"] in ("publicado", "estimado")
    assert dias["2026-12-03"]["kind"] == "estimado" and dias["2026-12-03"]["pvpc"]
    assert _web(site)["hoy"] == ctx["hoy"]


def test_panel_hoy_sin_datos_ingeridos_usa_el_pronostico(tmp_path, site):
    out = _salidas_sinteticas(tmp_path / "outputs", date(2026, 10, 23))
    ctx = build.construir(out, site)
    # el día del pronóstico no tiene ni PVPC ni OMIE ingeridos: se omite
    assert "2026-10-23" not in {d["date"] for d in ctx["hoy"]["days"]}
    assert all(not d["pvpc"] for d in ctx["hoy"]["days"])


def test_panel_hoy_rechaza_dias_incompletos(tmp_path, site):
    out = _salidas_sinteticas(tmp_path / "data" / "outputs", date(2026, 10, 25))
    # 24 h en un día de 25 h (cambio de hora de octubre): incompleto, no se usa
    _anual(tmp_path / "data" / "raw" / "redata_pvpc", "redata_pvpc", "pvpc_eur_mwh",
           "2026-10-25", 150.0, horas=24)
    ctx = build.construir(out, site)
    assert "2026-10-25" not in {d["date"] for d in ctx["hoy"]["days"]}
    _anual(tmp_path / "data" / "raw" / "redata_pvpc", "redata_pvpc", "pvpc_eur_mwh",
           "2026-10-25", 150.0, horas=25)
    ctx = build.construir(out, site)
    hoy = ctx["hoy"]["days"][0]
    assert hoy["date"] == "2026-10-25" and len(hoy["hours"]) == 25
    assert [h["label"] for h in hoy["hours"]][2:4] == ["02:00 (1ª)", "02:00 (2ª)"]


def test_oraculo_en_web_json(tmp_path, site):
    out = _salidas_sinteticas(tmp_path / "outputs", date(2026, 12, 1))
    assert build.construir(out, site)["oraculo"] is None
    fila = {"captura": 0.95, "ahorro": 58.0, "ahorro_oraculo": 61.0, "media": 88.0, "elegido": 30.0,
            "oraculo": 27.0, "acierto": 0.34, "solape_50": 0.7, "arrepentimiento": 2.8, "dias": 365}
    oraculo = {
        "periodo": {"inicio": "2025-11-27", "fin": "2026-12-01"}, "modelo": "lgbm_meteo",
        "titular": {"3": fila}, "por_horizonte": {"3": {"2": 0.95}},
        "modelos_d2": {"lgbm_meteo": {"3": fila}},
        "coche": {"kwh": 40.0, "horas": 6, "ahorro_anual_eur": 800.0,
                  "ahorro_oraculo_anual_eur": 834.0},
    }  # fmt: skip
    (out / "ahorro_oraculo.json").write_text(json.dumps(oraculo), encoding="utf-8")
    assert build.construir(out, site)["oraculo"] == oraculo
    assert _web(site)["oraculo"]["titular"]["3"]["captura"] == 0.95
    # sin captura numérica (p. ej. precios planos) la vista se omite
    oraculo["titular"]["3"] = dict(fila, captura=None)
    (out / "ahorro_oraculo.json").write_text(json.dumps(oraculo), encoding="utf-8")
    assert build.construir(out, site)["oraculo"] is None
    (out / "ahorro_oraculo.json").write_text("{roto", encoding="utf-8")
    datos_web = build.construir(out, site)
    assert datos_web["oraculo"] is None
    assert any("ahorro_oraculo.json" in a for a in datos_web["avisos"])
