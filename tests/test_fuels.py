"""Offline fuel parsers, publication metadata and incremental CLI coverage."""

from datetime import date
from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

from pulso import config
from pulso.ingest import cli, fuels, meta, storage
from tests.conftest import FakeResponse

FIXTURES = Path(__file__).parent / "fixtures"
CSV_HEADER = (
    "Fecha Emisión :31/12/2024 - 21:33;\n"
    "Trading day;Product;Place of delivery;Area;First Day Delivery;Last Day Delivery;"
    "MIBGAS Daily Price [EUR/MWh];\n"
)


def workbook_bytes(rows, blank_rows=8):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "EU ETS1"
    for _ in range(blank_rows):
        sheet.append([None])
    sheet.append([None, "Date", "Status", "Auction Price €/tCO2"])
    for row in rows:
        sheet.append([None, *row])
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(meta, "utc_now", lambda: pd.Timestamp("2030-01-01", tz="UTC"))


def test_mibgas_fixture():
    frame = fuels.parse_mibgas((FIXTURES / "mibgas_2024_head.csv").read_bytes())
    assert list(frame) == fuels.MIBGAS_COLUMNS
    assert set(frame["product"]) == set(config.MIBGAS_PRODUCTS)
    row = frame.loc[(frame.start_local.dt.date == date(2024, 12, 31))
                    & frame["product"].eq("GDAES_D+1")].iloc[0]
    assert row.price_eur_mwh == 52.18
    assert row.start_utc == pd.Timestamp("2024-12-30T23:00Z")
    assert row.published_utc == pd.Timestamp("2024-12-31T23:00Z")
    assert frame.published_estimated.all()


@pytest.mark.parametrize("parser", ["mibgas", "eua"])
@pytest.mark.parametrize("day,start,published,hours", [
    ("31/03/2024", "2024-03-30T23:00Z", "2024-03-31T22:00Z", 23),
    ("27/10/2024", "2024-10-26T22:00Z", "2024-10-27T23:00Z", 25),
])
def test_dst_publication(parser, day, start, published, hours):
    if parser == "mibgas":
        frame = fuels.parse_mibgas(CSV_HEADER + f"{day};GDAES_D+1;PVB;ES;;;42;\n")
    else:
        frame = fuels.parse_eua(workbook_bytes([(day, "successful", 42)]))
    row = frame.iloc[0]
    assert row.start_utc == pd.Timestamp(start)
    assert row.published_utc == pd.Timestamp(published)
    assert row.published_utc - row.start_utc == pd.Timedelta(hours=hours)


def test_mibgas_filter_and_empty_prices():
    content = CSV_HEADER + "\n".join([
        "01/01/2024;GDAES_D+1;PVB;ES;;;42,5;",
        "01/01/2024;GMAES;PVB;ES;;;;",
        "02/01/2024;GMAES;PVB;ES;;; ;",
        "01/01/2024;OTHER;PVB;ES;;;99;",
        "01/01/2024;GMAES;OTHER;ES;;;99;",
        "01/01/2024;GMAES;PVB;PT;;;99;",
    ])
    frame = fuels.parse_mibgas(content)
    assert len(frame) == 1
    assert frame.iloc[0].price_eur_mwh == 42.5
    assert list(fuels.parse_mibgas(CSV_HEADER)) == fuels.MIBGAS_COLUMNS


def test_eua_fixture():
    frame = fuels.parse_eua((FIXTURES / "eex_eua_auction_2026.xlsx").read_bytes())
    assert list(frame) == fuels.EUA_COLUMNS
    assert not frame.start_utc.duplicated().any()
    days = frame.start_local.dt.date
    assert date(2026, 11, 24) not in set(days)  # cancelled auction
    assert frame.loc[days == date(2026, 12, 1), "price_eur_t"].item() == 83.01


@pytest.mark.parametrize("blank_rows", [0, 3, 12])
def test_eua_header_and_daily_mean(blank_rows):
    content = workbook_bytes([
        (date(2024, 1, 2), "successful", 60),
        (date(2024, 1, 2), "successful", 80),
        (date(2024, 1, 2), "cancelled", 999),
        (date(2024, 1, 3), "successful", None),
        (date(2024, 1, 4), "cancelled", None),
    ], blank_rows)
    frame = fuels.parse_eua(content)
    assert len(frame) == 1
    assert frame.iloc[0].price_eur_t == 70
    assert list(fuels.parse_eua(workbook_bytes([]))) == fuels.EUA_COLUMNS


def test_eua_missing_header():
    workbook = Workbook()
    workbook.active.title = "EU ETS1"
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    with pytest.raises(ValueError, match="header not found"):
        fuels.parse_eua(output.getvalue())


def test_publication_configuration_and_observed_download(monkeypatch):
    monkeypatch.setattr(config, "FUEL_PUBLICATION_LAG_DAYS", 2)
    content = CSV_HEADER + "31/03/2024;GMAES;PVB;ES;;;40;\n"
    frame = fuels.parse_mibgas(content)
    assert frame.iloc[0].published_utc == pd.Timestamp("2024-04-01T22:00Z")
    observed = pd.Timestamp("2024-03-31T15:00Z")
    monkeypatch.setattr(meta, "utc_now", lambda: observed)
    frame = fuels.parse_mibgas(content)
    assert frame.iloc[0].published_utc == observed
    assert not frame.iloc[0].published_estimated


@pytest.mark.parametrize("name,fixture", [
    ("mibgas", "mibgas_2024_head.csv"), ("eua", "eex_eua_auction_2026.xlsx"),
])
def test_fetch_fixture(monkeypatch, name, fixture):
    calls = []
    response = FakeResponse((FIXTURES / fixture).read_bytes())
    monkeypatch.setattr(fuels.http, "get", lambda url: calls.append(url) or response)
    assert not getattr(fuels, f"fetch_{name}")(2026).empty
    template = config.MIBGAS_URL if name == "mibgas" else config.EEX_EUA_URL
    assert calls == [template.format(year=2026)]


def test_eua_404_and_other_errors(monkeypatch, caplog):
    monkeypatch.setattr(fuels.http, "get", lambda url: FakeResponse(b"", 404))
    with caplog.at_level("INFO"):
        assert fuels.fetch_eua(2021).empty
    assert "2021" in caplog.text and "404" in caplog.text
    monkeypatch.setattr(fuels.http, "get", lambda url: FakeResponse(b"", 500))
    with pytest.raises(RuntimeError, match="500"):
        fuels.fetch_eua(2021)
    with pytest.raises(RuntimeError, match="500"):
        fuels.fetch_mibgas(2021)


@pytest.mark.parametrize("name", ["mibgas", "eua"])
@pytest.mark.parametrize("full,last,first", [
    (False, None, 2021), (False, date(2026, 12, 1), 2025),
    (False, date(2023, 1, 1), 2023), (True, date(2026, 12, 1), 2021),
])
def test_incremental_years(monkeypatch, name, full, last, first):
    calls, writes = [], []
    monkeypatch.setattr(cli, "_last_local_day", lambda directory: last)
    monkeypatch.setattr(fuels, f"fetch_{name}",
                        lambda year: calls.append(year) or pd.DataFrame())
    monkeypatch.setattr(storage, "upsert_by_year",
                        lambda frame, directory, key: writes.append((directory, key)))
    cli.ingest_fuel(name, None, date(2026, 12, 2), full)
    assert calls == list(range(first, 2027))
    expected = ((config.MIBGAS_DIR, ("start_utc", "product")) if name == "mibgas"
                else (config.EUA_DIR, ("start_utc",)))
    assert all(write == expected for write in writes)


def test_explicit_bounds_and_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "MIBGAS_DIR", tmp_path / "mibgas")
    frame = fuels.parse_mibgas(CSV_HEADER + "\n".join([
        "01/01/2024;GDAES_D+1;PVB;ES;;;40;",
        "01/01/2024;GMAES;PVB;ES;;;50;",
        "02/01/2024;GMAES;PVB;ES;;;60;",
    ]))
    calls = []
    monkeypatch.setattr(fuels, "fetch_mibgas", lambda year: calls.append(year) or frame)
    for _ in range(2):
        cli.ingest_fuel("mibgas", date(2024, 1, 1), date(2024, 1, 1), False)
    saved = storage.read_dataset(config.MIBGAS_DIR)
    assert len(saved) == 2
    assert set(saved["product"]) == set(config.MIBGAS_PRODUCTS)
    assert calls == [2024, 2024]
    assert (config.MIBGAS_DIR / "mibgas_2024.parquet").exists()


@pytest.mark.parametrize("failed", ["mibgas", "eua"])
def test_cli_failure_isolation(monkeypatch, failed):
    calls = []
    monkeypatch.setattr(cli, "ingest_omie", lambda *a: calls.append("prices"))
    monkeypatch.setattr(cli, "report_spot_quality", lambda: calls.append("quality") or True)

    def ingest(name, *args):
        calls.append(name)
        if name == failed:
            raise RuntimeError("fixture failure")

    monkeypatch.setattr(cli, "ingest_fuel", ingest)
    assert {"mibgas", "eua"} <= set(cli._parse_args([]).sources)
    assert cli.main(["--sources", "omie", "mibgas", "eua"]) == 1
    assert calls == ["prices", "mibgas", "eua", "quality"]
    calls.clear()
    assert cli.main(["--check"]) == 0
    assert calls == ["quality"]
