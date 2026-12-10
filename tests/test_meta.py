"""Hora local de Madrid y momento de publicación (clave para el backtest sin fugas)."""

from __future__ import annotations

import pandas as pd

from pulso.ingest import meta, omie, storage


def _native(fixture_text, name: str) -> pd.DataFrame:
    return omie.parse_marginalpdbc(fixture_text(f"marginalpdbc_{name}.1"))


def test_omie_publication_rule_is_1300_madrid_of_previous_day(fixture_text):
    # Entrega 26-oct-2025 (día de 25 h): se publica el 25-oct a las 13:00 CEST = 11:00 UTC.
    df = omie.annotate(_native(fixture_text, "20251026").assign(
        downloaded_utc=pd.Timestamp("2026-12-01 10:00", tz="UTC")))
    assert (df["published_utc"] == pd.Timestamp("2025-10-25 11:00", tz="UTC")).all()
    assert df["published_estimated"].all()
    # Entrega 29-mar-2026 (día de 23 h): publicado el 28-mar a las 13:00 CET = 12:00 UTC.
    df = omie.annotate(_native(fixture_text, "20260329"))
    assert (df["published_utc"] == pd.Timestamp("2026-03-28 12:00", tz="UTC")).all()


def test_published_never_after_real_data_time(fixture_text):
    """Nunca se publica después de empezar la entrega (si no, la regla estaría mal)."""
    for name in ("20210328", "20211031", "20251001", "20251026", "20260329"):
        df = omie.annotate(_native(fixture_text, name))
        assert (df["published_utc"] < df["start_utc"]).all()


def test_start_local_handles_23_and_25_hour_days(fixture_text):
    fall = omie.to_hourly(_native(fixture_text, "20211031"))
    local = fall["start_local"]
    assert str(local.dt.tz) == "Europe/Madrid"
    # La hora local 02:00 aparece dos veces (CEST y CET) pero con desfases distintos.
    assert (local.dt.hour == 2).sum() == 2
    assert local.is_unique
    spring = omie.to_hourly(_native(fixture_text, "20210328"))
    assert (spring["start_local"].dt.hour == 2).sum() == 0
    assert len(spring) == 23


def test_download_before_rule_uses_observed_time():
    start = pd.Series(pd.to_datetime(["2026-12-02 23:00"], utc=True))  # entrega 3-dic local
    rule = meta.day_ahead_publication(start, meta.OMIE_PUBLICATION_LOCAL)
    early = pd.Timestamp("2026-12-02 11:50", tz="UTC")  # antes de las 13:00 de D-1 (12:00 UTC)
    out = meta.annotate(pd.DataFrame({"start_utc": start, "downloaded_utc": early}), rule)
    assert out["published_utc"].iloc[0] == early
    assert not out["published_estimated"].iloc[0]


def test_upsert_keeps_first_seen_metadata_when_value_unchanged(tmp_path):
    t0 = pd.Timestamp("2026-01-01", tz="UTC")
    t1 = pd.Timestamp("2026-02-01", tz="UTC")
    start = pd.date_range("2025-06-01", periods=3, freq="h", tz="UTC")
    first = pd.DataFrame({"start_utc": start, "v": [1.0, 2.0, 3.0], "downloaded_utc": t0})
    storage.upsert_by_month(first, tmp_path / "ds")
    again = pd.DataFrame({"start_utc": start, "v": [1.0, 2.5, 3.0], "downloaded_utc": t1})
    storage.upsert_by_month(again, tmp_path / "ds")
    out = storage.read_dataset(tmp_path / "ds")
    assert list(out["downloaded_utc"]) == [t0, t1, t0]
    assert list(out["v"]) == [1.0, 2.5, 3.0]
