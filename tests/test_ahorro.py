"""Calculadora de ahorro de la web (app/ahorro.py) y su sección en Streamlit."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

import ahorro  # noqa: E402

TZ = ZoneInfo("Europe/Madrid")
F = ahorro.FACTOR_IMPUESTOS
R = chr(0x2013)  # raya entre horas
ORD = chr(0x00AA)  # ordinal: 1.a, 2.a


def dia(d: date, precios=None, pvpc=None, horizon: int = 2) -> pd.DataFrame:
    """Filas horarias reales (23/24/25) de un día local con precios dados o 100 + hora."""
    ini = pd.Timestamp(datetime(d.year, d.month, d.day), tz=TZ)
    sig = d + timedelta(days=1)
    fin = pd.Timestamp(datetime(sig.year, sig.month, sig.day), tz=TZ)
    utc = pd.date_range(ini.tz_convert("UTC"), fin.tz_convert("UTC"), freq="h", inclusive="left")
    n = len(utc)
    y = np.arange(n, dtype=float) + 100 if precios is None else np.asarray(precios, dtype=float)
    df = pd.DataFrame({
        "target_date": d, "horizon": horizon, "start_utc": utc, "start_local": utc.tz_convert(TZ),
        "yhat": y, "yhat_p10": y - 10, "yhat_p90": y + 10,
    })  # fmt: skip
    if pvpc is not None:
        p = np.asarray(pvpc, dtype=float)
        df["pvpc_eur_mwh"], df["pvpc_p10"], df["pvpc_p90"] = p, p - 20, p + 20
        df["tariff_period"] = "P3"
    return df


def test_coste_con_impuestos():
    assert ahorro.coste_eur(1, 100, impuestos=False) == pytest.approx(0.1)
    assert ahorro.coste_eur(40, 150) == pytest.approx(40 * 150 / 1000 * 1.0511 * 1.21)


def test_mejor_peor_y_medio_con_pvpc():
    precios = [200.0] * 24
    precios[3:6] = [50, 40, 60]  # mejor bloque de 3 h: 03:00-06:00
    precios[19:22] = [300, 310, 320]
    r = ahorro.mejor_bloque_dia(dia(date(2026, 12, 3), pvpc=precios), kwh=3, horas=3)
    assert r.pvpc
    assert ahorro.rango_horas(r) == f"03:00{R}06:00"
    assert r.coste_mejor == pytest.approx(3 * 50 / 1000 * F)
    assert r.coste_peor == pytest.approx(3 * 310 / 1000 * F)
    assert r.coste_medio == pytest.approx(3 * np.mean(precios) / 1000 * F)
    assert r.coste_mejor_p10 == pytest.approx(3 * 30 / 1000 * F)
    assert r.coste_mejor_p90 == pytest.approx(3 * 70 / 1000 * F)
    assert r.ahorro_vs_medio > 0 and r.ahorro_vs_peor > r.ahorro_vs_medio


def test_respaldo_spot_sin_impuestos():
    r = ahorro.mejor_bloque_dia(dia(date(2026, 12, 3)), kwh=1, horas=2)
    assert not r.pvpc
    assert ahorro.rango_horas(r) == f"00:00{R}02:00"
    assert r.coste_mejor == pytest.approx(1 * 100.5 / 1000)


def test_pvpc_vacio_usa_spot():
    df = dia(date(2026, 12, 3), pvpc=[np.nan] * 24)
    assert not ahorro.hay_pvpc(df)
    assert not ahorro.mejor_bloque_dia(df, 1, 2).pvpc


def test_bloque_al_final_del_dia_acaba_en_24():
    precios = [100.0] * 24
    precios[-2:] = [1, 1]
    r = ahorro.mejor_bloque_dia(dia(date(2026, 12, 3), precios), 1, 2)
    assert ahorro.rango_horas(r) == f"22:00{R}24:00"


def test_dias_cambio_de_hora():
    corto = dia(date(2026, 3, 29))  # 23 h: no existe 02:00
    largo = dia(date(2026, 10, 25))  # 25 h: 02:00 dos veces
    assert len(corto) == 23 and len(largo) == 25
    r = ahorro.mejor_bloque_dia(corto, 1, 3)  # precios crecientes: empieza a medianoche
    assert r.horas_dia == 23 and ahorro.rango_horas(r) == f"00:00{R}04:00"  # 3 h reales
    r = ahorro.mejor_bloque_dia(largo, 1, 3)
    assert r.horas_dia == 25 and ahorro.rango_horas(r) == f"00:00{R}02:00 (2{ORD})"  # 3 h reales
    # El bloque de 25 h cabe solo en el día largo; nunca cruza la medianoche.
    assert ahorro.mejor_bloque_dia(largo, 1, 25) is not None
    assert ahorro.mejor_bloque_dia(corto, 1, 24) is None


def test_fila_que_falta_no_es_contigua():
    df = dia(date(2026, 12, 3), [100.0] * 24)
    # 00:00 y 02:00 baratas, pero entre ellas falta la 01:00
    df.loc[[0, 2], ["yhat", "yhat_p10"]] = [1.0, 0.0]
    df = df.drop(index=1)
    assert not ahorro.ventanas_seguidas(df["start_utc"], 2)[0]
    r = ahorro.mejor_bloque_dia(df, 1, 2)
    assert ahorro.rango_horas(r) != f"00:00{R}03:00"
    assert r.coste_mejor == pytest.approx(1 * 50.5 / 1000)  # 02:00-04:00
    assert ahorro.rango_horas(r) == f"02:00{R}04:00"
    # La franja usa las mismas ventanas válidas.
    assert r.coste_mejor_p10 == pytest.approx(1 * 45 / 1000)  # (0 + 90) / 2


def test_hora_repetida_en_octubre_se_distingue():
    precios = [100.0] * 25
    precios[2:4] = [1.0, 1.0]  # 02:00 (1.a) y 02:00 (2.a)
    r = ahorro.mejor_bloque_dia(dia(date(2026, 10, 25), precios), 1, 2)
    assert ahorro.rango_horas(r) == f"02:00 (1{ORD}){R}03:00"
    precios = [100.0] * 25
    precios[1:3] = [1.0, 1.0]  # 01:00 y 02:00 (1.a): termina en 02:00 (2.a)
    r = ahorro.mejor_bloque_dia(dia(date(2026, 10, 25), precios), 1, 2)
    assert ahorro.rango_horas(r) == f"01:00{R}02:00 (2{ORD})"


def test_huecos_y_varios_dias():
    precios = [10.0, np.nan] + [100.0] * 22
    r = ahorro.mejor_bloque_dia(dia(date(2026, 12, 3), precios), 1, 2)
    assert ahorro.rango_horas(r) == f"02:00{R}04:00"  # la ventana con hueco se descarta
    df = pd.concat([dia(date(2026, 12, 3)), dia(date(2026, 12, 4), pvpc=[90.0] * 24)])
    res = ahorro.calcular(df, 1, 2)
    assert [x.pvpc for x in res] == [False, True]
    assert len(ahorro.calcular(df, 1, 2, dias=[date(2026, 12, 4)])) == 1
    assert ahorro.calcular(df.iloc[0:0], 1, 2) == []


def test_mae_horizonte():
    assert ahorro.mae_horizonte({"mae_by_horizon": {"2": 12.5}}, 2) == 12.5
    assert ahorro.mae_horizonte({"mae_by_horizon": {"7": {"mae": 20}}}, 7) == 20
    assert np.isnan(ahorro.mae_horizonte({}, 2))
    assert np.isnan(ahorro.mae_horizonte({"mae_by_horizon": [1, 2]}, 2))


# --- Sección en la web (Streamlit AppTest) ---------------------------------------


def _salidas(tmp: Path, con_pvpc: bool) -> None:
    from ejemplo import forecast_de_ejemplo

    df, meta = forecast_de_ejemplo(date(2026, 12, 2))
    if con_pvpc:
        df["pvpc_eur_mwh"] = df["yhat"] * 1.1 + 60
        df["pvpc_p10"] = df["yhat_p10"] * 1.1 + 60
        df["pvpc_p90"] = df["yhat_p90"] * 1.1 + 60
        df["tariff_period"] = "P2"
        resumen = {"mae_map": 8.0, "mae_by_horizon": {"2": 21.3, "7": 30.2},
                   "mae_by_period": {"P1": 25.0}, "n": 8000,
                   "test_start": "2025-11-25", "test_end": "2026-11-24"}  # fmt: skip
        (tmp / "pvpc_validation_summary.json").write_text(json.dumps(resumen), encoding="utf-8")
    df.to_parquet(tmp / "forecast_latest.parquet")
    (tmp / "forecast_latest.json").write_text(json.dumps(meta), encoding="utf-8")


def _html(at) -> str:
    return " ".join(str(getattr(e, "proto", e)) for e in at.get("html"))


@pytest.mark.parametrize("con_pvpc", [False, True])
def test_seccion_calculadora(tmp_path, monkeypatch, con_pvpc):
    pytest.importorskip("streamlit.testing.v1")
    import datos
    from streamlit.testing.v1 import AppTest

    _salidas(tmp_path, con_pvpc)
    monkeypatch.setattr(datos, "OUTPUTS_DIR", tmp_path)
    at = AppTest.from_file(str(APP / "streamlit_app.py"), default_timeout=60).run()
    assert not at.exception
    html = _html(at)
    assert "02 · Calculadora de ahorro" in html
    assert ("validación del 25 de noviembre de 2025" in html) is con_pvpc
    assert ("Sin PVPC estimado" in html) is (not con_pvpc)
    assert ("mayorista publicado · PVPC estimado" in html) is con_pvpc
    assert ("ordenan por el precio de OMIE" in html) is (not con_pvpc)
    assert "franja " in html  # la vista «Todos» también da la franja de coste
    assert ("se equivoca de media 21 €/MWh a 2 días" in html) is con_pvpc
    assert ("impuesto eléctrico (5,11 %)" in html) is con_pvpc

    at.selectbox(key="calc_preset").set_value("Lavadora").run()
    assert not at.exception
    assert at.number_input(key="calc_kwh_Lavadora").value == pytest.approx(1.0)
    assert len(at.get("button_group")[0].proto.options) == 8  # "Todos" + D+1..D+7
    at.get("button_group")[0].set_value(date(2026, 12, 5)).run()
    assert not at.exception
    assert "mejor bloque" in _html(at)
