"""Almacenamiento particionado por mes y detección de huecos/duplicados."""

from __future__ import annotations

import pandas as pd

from pulso.ingest import omie, storage
from pulso.ingest.checks import check_hourly


def _frame(start: str, periods: int, value: float = 1.0) -> pd.DataFrame:
    idx = pd.date_range(start, periods=periods, freq="h", tz="UTC")
    return pd.DataFrame({"start_utc": idx, "price_es": value})


def test_partition_month_follows_madrid_time(tmp_path):
    # 31-ene-2022 23:00 UTC ya es 1-feb-2022 en Madrid.
    df = _frame("2022-01-31 22:00", 2)
    storage.upsert_by_month(df, tmp_path / "ds")
    names = sorted(p.name for p in (tmp_path / "ds").glob("*.parquet"))
    assert names == ["ds_2022-01.parquet", "ds_2022-02.parquet"]


def test_solo_reescribe_el_mes_que_cambia(tmp_path):
    d = tmp_path / "ds"
    storage.upsert_by_month(_frame("2024-01-01", 24 * 60, 1.0), d)  # enero y febrero
    escritos = storage.upsert_by_month(_frame("2024-02-20", 24, 5.0), d)
    assert [p.name for p in escritos] == ["ds_2024-02.parquet"]


def test_migra_ficheros_anuales_sin_perder_filas(tmp_path):
    d = tmp_path / "ds"
    d.mkdir()
    viejo = _frame("2023-12-30", 24 * 40, 1.0)  # dic-2023 a feb-2024 en ficheros anuales
    anyos = viejo["start_utc"].dt.tz_convert("Europe/Madrid").dt.year
    for anyo, parte in viejo.groupby(anyos):
        parte.to_parquet(d / f"ds_{anyo}.parquet", index=False)
    assert storage.last_timestamp(d) == viejo["start_utc"].max()  # lee el formato antiguo
    storage.upsert_by_month(_frame("2024-02-07", 24, 9.0), d)
    names = sorted(p.name for p in d.glob("*.parquet"))
    assert names == ["ds_2023-12.parquet", "ds_2024-01.parquet", "ds_2024-02.parquet"]
    out = storage.read_dataset(d)
    assert len(out) == 24 * 40  # el día nuevo ya existía: se sustituye, no se duplica
    assert (out.set_index("start_utc").loc["2024-02-07 12:00+00:00", "price_es"]) == 9.0
    assert out["start_utc"].is_unique and out["start_utc"].min() == viejo["start_utc"].min()
    assert storage.migrar_a_meses(d) == []  # idempotente


def test_upsert_overrides_and_skips_unchanged(tmp_path):
    d = tmp_path / "ds"
    assert storage.upsert_by_month(_frame("2024-01-01", 48, 1.0), d)
    assert storage.upsert_by_month(_frame("2024-01-01", 48, 1.0), d) == []  # sin cambios

    storage.upsert_by_month(_frame("2024-01-02", 48, 2.0), d)
    out = storage.read_dataset(d)
    assert len(out) == 72 and out["start_utc"].is_unique
    assert out["price_es"].iloc[0] == 1.0 and out["price_es"].iloc[-1] == 2.0
    assert storage.last_timestamp(d) == out["start_utc"].max()


def test_empty_dataset(tmp_path):
    assert storage.read_dataset(tmp_path / "nada").empty
    assert storage.last_timestamp(tmp_path / "nada") is None


def test_check_hourly_detects_gaps_and_duplicates():
    ts = _frame("2024-01-01", 10)["start_utc"]
    ts = pd.concat([ts.drop(index=[3, 4]), ts.iloc[[7]]])
    report = check_hourly(ts)
    assert not report.ok
    assert len(report.missing) == 2 and len(report.duplicated) == 1


def test_dst_days_build_a_complete_hourly_series(fixture_text):
    """Días de 23 y 25 horas, horarios y en cuartos, no dejan huecos en UTC."""
    for spring, fall in [("20210328", "20211031"), ("20260329", "20251026")]:
        for name in (spring, fall):
            hourly = omie.to_hourly(omie.parse_marginalpdbc(
                fixture_text(f"marginalpdbc_{name}.1")))
            assert check_hourly(hourly["start_utc"]).ok
