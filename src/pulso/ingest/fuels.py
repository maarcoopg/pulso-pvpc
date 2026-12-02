"""Yearly MIBGAS prices and EEX primary EUA auctions, dated in Madrid.

Publication is estimated at midnight X + FUEL_PUBLICATION_LAG_DAYS;
an earlier observed download takes precedence, following ingest.meta.
"""

from __future__ import annotations

import logging
from datetime import time
from io import BytesIO, StringIO

import pandas as pd
from openpyxl import load_workbook

from pulso import config
from pulso.ingest import http, meta

log = logging.getLogger(__name__)
MIBGAS_COLUMNS = ["start_utc", "product", "price_eur_mwh", *meta.META_COLUMNS]
EUA_COLUMNS = ["start_utc", "price_eur_t", *meta.META_COLUMNS]


def _annotate(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=columns)
    frame = frame.sort_values("start_utc").reset_index(drop=True)
    rule = meta.local_day_publication(
        frame["start_utc"], config.FUEL_PUBLICATION_LAG_DAYS, time(0)
    )
    return meta.annotate(frame, rule)[columns]


def parse_mibgas(content: bytes | str) -> pd.DataFrame:
    """Parse the annual semicolon CSV, ignoring products outside PVB/ES."""
    if isinstance(content, bytes):
        content = content.decode("utf-8-sig")
    frame = pd.read_csv(StringIO(content), sep=";", skiprows=1, dtype=str)
    selected = (
        frame["Product"].isin(config.MIBGAS_PRODUCTS)
        & frame["Place of delivery"].eq("PVB")
        & frame["Area"].eq("ES")
    )
    frame = frame.loc[selected].copy()
    price = frame["MIBGAS Daily Price [EUR/MWh]"].str.strip().replace("", pd.NA)
    frame["price_eur_mwh"] = pd.to_numeric(price.str.replace(",", ".", regex=False))
    frame = frame.dropna(subset=["price_eur_mwh"])
    frame["start_utc"] = (
        pd.to_datetime(frame["Trading day"], format="%d/%m/%Y")
        .dt.tz_localize(config.MARKET_TZ).dt.tz_convert("UTC")
    )
    frame = frame.rename(columns={"Product": "product"})
    frame = frame.drop_duplicates(["start_utc", "product"], keep="last")
    return _annotate(frame, MIBGAS_COLUMNS)


def parse_eua(content: bytes) -> pd.DataFrame:
    """Find the EU ETS1 header dynamically and average successful auctions per day."""
    workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    try:
        # 2026: hoja "EU ETS1"; 2021-2025: "Primary Market Auction". Misma estructura.
        sheet = workbook["EU ETS1"] if "EU ETS1" in workbook.sheetnames else workbook.worksheets[0]
        rows = iter(sheet.values)
        for row in rows:
            header = [str(cell).strip() if cell is not None else "" for cell in row]
            if "Date" in header and "Auction Price €/tCO2" in header:
                break
        else:
            raise ValueError("EUA: Date / Auction Price €/tCO2 header not found")
        day_idx = header.index("Date")
        price_idx = header.index("Auction Price €/tCO2")
        status_idx = header.index("Status")
        # Solo EUA generales (T3PA); las subastas de aviación (EAA3) tienen otro precio.
        contract_idx = header.index("Contract") if "Contract" in header else None
        records = []
        for row in rows:
            if str(row[status_idx]).strip().lower() != "successful":
                continue
            if contract_idx is not None and str(row[contract_idx]).strip() != "T3PA":
                continue
            if row[price_idx] in (None, "") or row[day_idx] in (None, ""):
                continue
            day = pd.to_datetime(row[day_idx], dayfirst=True).normalize()
            records.append({
                "start_utc": day.tz_localize(config.MARKET_TZ).tz_convert("UTC"),
                "price_eur_t": float(str(row[price_idx]).replace(",", ".")),
            })
    finally:
        workbook.close()
    frame = pd.DataFrame(records, columns=["start_utc", "price_eur_t"])
    if not frame.empty:
        frame = frame.groupby("start_utc", as_index=False)["price_eur_t"].mean()
    return _annotate(frame, EUA_COLUMNS)


def fetch_mibgas(year: int) -> pd.DataFrame:
    """Download one annual MIBGAS CSV."""
    response = http.get(config.MIBGAS_URL.format(year=year))
    response.raise_for_status()
    return parse_mibgas(response.content)


def fetch_eua(year: int) -> pd.DataFrame:
    """Download yearly XLSX only; unavailable years (404) are skipped."""
    response = http.get(config.EEX_EUA_URL.format(year=year))
    if response.status_code == 404:
        log.info("EUA: yearly XLSX for %s unavailable (HTTP 404); skipping", year)
        return pd.DataFrame(columns=EUA_COLUMNS)
    response.raise_for_status()
    return parse_eua(response.content)
