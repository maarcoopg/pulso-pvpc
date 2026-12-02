"""Offline Previous Runs parsing, requests and incremental integration."""

import json
from datetime import date, timedelta
from unittest.mock import Mock

import pandas as pd
import pytest

from pulso import config
from pulso.ingest import cli, openmeteo, storage
from tests.conftest import FakeResponse


def test_long_format_and_nulls(fixture_text):
    frame = openmeteo.parse_hourly(
        json.loads(fixture_text("openmeteo_previous_runs.json")), "burgos"
    )
    assert list(frame) == ["start_utc", "point", "lead_days", *config.METEO_VARIABLES]
    assert len(frame) == 14
    assert str(frame.start_utc.dt.tz) == "UTC"
    assert frame.start_utc.eq(frame.start_utc.dt.floor("h")).all()
    assert str(frame.lead_days.dtype) == "int8"
    assert set(frame.point) == {"burgos"}
    assert set(frame.lead_days) == set(range(1, 8))
    assert not frame.duplicated(["start_utc", "point", "lead_days"]).any()
    assert frame.wind_speed_100m.isna().sum() == 7
    assert frame.temperature_2m.notna().all()
    assert frame.iloc[0].wind_speed_100m == 11.0
    assert all(frame[v].dtype == "float64" for v in config.METEO_VARIABLES)


def test_chunked_http_requests(monkeypatch, fixture_text):
    body = fixture_text("openmeteo_previous_runs.json")
    get = Mock(return_value=FakeResponse(body))
    monkeypatch.setattr(openmeteo.http, "get", get)
    start, end = date(2024, 3, 1), date(2024, 9, 2)
    chunks = list(openmeteo._chunks(start, end))
    assert chunks[0][0] == start and chunks[-1][1] == end
    for i, (a, b) in enumerate(chunks):
        assert 1 <= (b - a).days + 1 <= 90
        if i:
            assert a == chunks[i - 1][1] + timedelta(days=1)
    frame = openmeteo.download_range(start, end)
    assert set(frame.point) == set(config.METEO_POINTS)
    assert get.call_count == len(chunks) * len(config.METEO_POINTS)
    for call in get.call_args_list:
        assert call.args == (config.OPENMETEO_PREVIOUS_RUNS_URL,)
        params = call.kwargs["params"]
        assert params["timezone"] == "UTC"
        assert params["models"] == config.METEO_MODEL
        assert len(params["hourly"].split(",")) == 21
        assert (date.fromisoformat(params["start_date"]),
                date.fromisoformat(params["end_date"])) in chunks


def test_empty_and_http_error(monkeypatch, fixture_text):
    assert openmeteo.download_range(date(2024, 3, 2), date(2024, 3, 1)).empty
    payload = json.loads(fixture_text("openmeteo_previous_runs.json"))
    for key in payload["hourly"]:
        if key != "time":
            payload["hourly"][key] = [None] * 3
    assert openmeteo.parse_hourly(payload, "burgos").empty
    monkeypatch.setattr(openmeteo.http, "get", Mock(return_value=FakeResponse("{}", 400)))
    with pytest.raises(RuntimeError, match="HTTP 400"):
        openmeteo.download_range(date(2024, 3, 1), date(2024, 3, 1))


def test_incremental_storage(monkeypatch, tmp_path, fixture_text):
    monkeypatch.setattr(config, "METEO_DIR", tmp_path)
    frame = openmeteo.parse_hourly(
        json.loads(fixture_text("openmeteo_previous_runs.json")), "burgos"
    )
    fetch = Mock(return_value=frame)
    monkeypatch.setattr(openmeteo, "download_range", fetch)
    end = date(2024, 3, 20)
    cli.ingest_meteo(None, end, False)
    fetch.assert_called_with(config.METEO_START, end)
    assert len(storage.read_dataset(tmp_path)) == 14
    monkeypatch.setattr(storage, "last_timestamp", lambda _: pd.Timestamp("2024-03-15T23:00Z"))
    cli.ingest_meteo(None, end, False)
    fetch.assert_called_with(date(2024, 3, 7), end)
    assert len(storage.read_dataset(tmp_path)) == 14
    cli.ingest_meteo(None, end, True)
    fetch.assert_called_with(config.METEO_START, end)


def test_cli_future_end(monkeypatch):
    ingest = Mock()
    monkeypatch.setattr(cli, "ingest_meteo", ingest)
    monkeypatch.setattr(cli, "_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(cli, "report_spot_quality", lambda: True)
    assert "meteo" in cli._parse_args([]).sources
    assert cli.main(["--sources", "meteo"]) == 0
    ingest.assert_called_once_with(None, date(2026, 12, 10), False)
    cli.main(["--sources", "meteo", "--end", "2026-12-05"])
    ingest.assert_called_with(None, date(2026, 12, 5), False)


def test_drop_unavailable_runs_discards_future_fallback_values():
    import pandas as pd

    from pulso.ingest.cli import drop_unavailable_runs

    now = pd.Timestamp("2026-12-02 09:00", tz="UTC")  # corrida 00z ya disponible (lag 8 h)
    frame = pd.DataFrame({
        "start_utc": pd.to_datetime(
            ["2026-12-03 03:00", "2026-12-03 03:00", "2026-12-03 07:00", "2026-11-20 12:00"],
            utc=True,
        ),
        "point": "madrid",
        "lead_days": [1, 2, 1, 7],
        "temperature_2m": [1.0, 2.0, 3.0, 4.0],
    })
    kept = drop_unavailable_runs(frame, now)
    # lead 1 a las 03:00 del día 3 -> corrida 2 dic 00z: disponible a las 08:00 -> se queda.
    # lead 1 a las 07:00 -> corrida 2 dic 06z: no disponible -> fuera.
    assert kept.temperature_2m.tolist() == [1.0, 2.0, 4.0]
