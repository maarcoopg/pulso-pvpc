"""Deterministic randomized parity against the production Python calculator."""
import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from app import ahorro

ROOT = Path(__file__).resolve().parents[1]


def test_random_days_match_python():
    rng = np.random.default_rng(81523)
    cases, expected = [], []
    dates = [date(2026, 3, 29), date(2026, 10, 25), date(2026, 12, 3)]
    for i in range(180):
        d = dates[i % 3]
        start = pd.Timestamp(d, tz="Europe/Madrid").tz_convert("UTC")
        end = pd.Timestamp(d + timedelta(days=1), tz="Europe/Madrid").tz_convert("UTC")
        ts = pd.date_range(start, end, freq="h", inclusive="left")
        if i % 4 == 0:
            ts = ts[np.array(rng.random(len(ts)) > 0.2)]
        n = len(ts)
        spot = rng.uniform(-150, 500, n)
        pvpc = rng.uniform(-80, 650, n)
        if i % 5 == 0:
            pvpc[:] = np.nan
        elif i % 5 == 1:
            pvpc[rng.random(n) < 0.25] = np.nan
        if i % 7 == 0:
            spot[rng.random(n) < 0.2] = np.nan
        df = pd.DataFrame({"target_date": d, "start_utc": ts,
                           "start_local": ts.tz_convert("Europe/Madrid"),
                           "yhat": spot, "yhat_p10": spot - 30, "yhat_p90": spot + 40,
                           "pvpc_eur_mwh": pvpc, "pvpc_p10": pvpc - 20, "pvpc_p90": pvpc + 35})
        if i % 9 == 0:
            df["pvpc_p10"] = np.nan
        rows = []
        for _, row in df.iterrows():
            item = {"start_utc": row.start_utc.isoformat()}
            for js, py in [("spot", "yhat"), ("spot_p10", "yhat_p10"), ("spot_p90", "yhat_p90"),
                           ("pvpc", "pvpc_eur_mwh"), ("pvpc_p10", "pvpc_p10"),
                           ("pvpc_p90", "pvpc_p90")]:
                item[js] = None if pd.isna(row[py]) else float(row[py])
            rows.append(item)
        rng.shuffle(rows)
        kwh, hours = float(rng.uniform(0.1, 200)), int(rng.integers(1, 27))
        cases.append({"day": {"date": str(d), "hours": rows}, "kwh": kwh, "hours": hours})
        expected.append(ahorro.mejor_bloque_dia(df, kwh, hours))
    script = """
const fs = require('node:fs');
const a = require('./site/assets/ahorro.js');
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(c => {
  const r = a.mejor_bloque_dia(c.day, c.kwh, c.hours);
  return r && {...r, rango: a.rango_horas(r)};
})));
"""
    proc = subprocess.run(["node", "-e", script], input=json.dumps(cases, allow_nan=False),
                          text=True, capture_output=True, cwd=ROOT, timeout=60, check=True,
                          encoding="utf-8")
    actual = json.loads(proc.stdout)
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected, strict=True):
        if want is None:
            assert got is None
            continue
        assert got is not None
        for key in ["coste_mejor", "coste_mejor_p10", "coste_mejor_p90", "coste_medio",
                    "coste_peor", "ahorro_vs_medio", "ahorro_vs_peor"]:
            value = getattr(want, key)
            if np.isnan(value):
                assert got[key] is None
            else:
                assert got[key] == pytest.approx(value, rel=0, abs=1e-9)
        assert got["pvpc"] == bool(want.pvpc)
        assert got["horas_dia"] == want.horas_dia
        assert got["dia"] == str(want.dia)
        assert pd.Timestamp(got["inicio"]) == want.inicio
        assert pd.Timestamp(got["fin"]) == want.fin
        assert got["rango"] == ahorro.rango_horas(want)


def test_calculator_ids_exist_in_generated_html():
    script = (ROOT / "site/assets/ahorro.js").read_text(encoding="utf-8")
    html = (ROOT / "site/index.html").read_text(encoding="utf-8")
    used = set(re.findall(r"(?:getElementById|querySelector)\(['\"]#?([\w-]+)['\"]\)", script))
    present = set(re.findall(r'id="([^"]+)"', html))
    assert "calc" in used
    assert len(used) == 9
    assert used <= present, f"Missing calculator ids: {used - present}"
