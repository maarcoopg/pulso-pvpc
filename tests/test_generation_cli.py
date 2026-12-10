"""Offline CLI coverage for daily generation ingestion."""

from datetime import date, timedelta

import pandas as pd
import pytest

from pulso import config
from pulso.ingest import cli


@pytest.mark.parametrize("full,last", [(False, None), (False, date(2026, 11, 20)), (True, None)])
def test_generation_incremental_storage(monkeypatch, full, last):
    today = date(2026, 12, 2)
    calls = []
    stored = []
    frame = pd.DataFrame({"start_utc": [pd.Timestamp("2026-11-20", tz="UTC")]})
    monkeypatch.setattr(cli, "_today", lambda: today)
    monkeypatch.setattr(cli, "_last_local_day", lambda directory: last)
    monkeypatch.setattr(cli, "report_spot_quality", lambda: True)
    monkeypatch.setattr(cli.redata, "fetch_generation", lambda a, b: calls.append((a, b)) or frame)
    monkeypatch.setattr(cli.storage, "upsert_by_month", lambda f, d: stored.append((f, d)))
    args = ["--sources", "generation"] + (["--full"] if full else [])
    assert cli.main(args) == 0
    assert calls == [(last - timedelta(days=10) if last else config.HISTORY_START, today)]
    assert stored[0][0] is frame
    assert stored[0][1] == config.GENERATION_DIR


def test_generation_failure_keeps_prices_and_meteo(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "ingest_omie", lambda *a: calls.append("prices"))
    monkeypatch.setattr(cli, "ingest_meteo", lambda *a: calls.append("meteo"))
    monkeypatch.setattr(cli, "report_spot_quality", lambda: calls.append("quality") or True)

    def ingest(name, *args, **kwargs):
        calls.append(name)
        if name == "generación":
            raise RuntimeError("fixture failure")

    monkeypatch.setattr(cli, "ingest_redata_series", ingest)
    assert "generation" not in cli._parse_args([]).sources
    assert cli.main(["--sources", "omie", "redata", "meteo", "generation"]) == 1
    assert calls == ["prices", "PVPC", "demanda", "generación", "meteo", "quality"]
