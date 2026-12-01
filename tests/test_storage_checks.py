"""Almacenamiento particionado por año y detección de huecos/duplicados."""

from __future__ import annotations

import pandas as pd

from pulso.ingest import omie, storage
from pulso.ingest.checks import check_hourly


def _frame(start: str, periods: int, value: float = 1.0) -> pd.DataFrame:
    idx = pd.date_range(start, periods=periods, freq="h", tz="UTC")
    return pd.DataFrame({"start_utc": idx, "price_es": value})


def test_partition_year_follows_madrid_time(tmp_path):
    # 31-dic-2021 23:00 UTC ya es 1-ene-2022 en Madrid.
    df = _frame("2021-12-31 22:00", 2)
    storage.upsert_by_year(df, tmp_path / "ds")
    names = sorted(p.name for p in (tmp_path / "ds").glob("*.parquet"))
    assert names == ["ds_2021.parquet", "ds_2022.parquet"]


def test_upsert_overrides_and_skips_unchanged(tmp_path):
    d = tmp_path / "ds"
    assert storage.upsert_by_year(_frame("2024-01-01", 48, 1.0), d)
    assert storage.upsert_by_year(_frame("2024-01-01", 48, 1.0), d) == []  # sin cambios

    storage.upsert_by_year(_frame("2024-01-02", 48, 2.0), d)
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
