"""Anti-fuga: ningún modelo ve un dato publicado después del momento de ejecución.

Dos comprobaciones complementarias sobre el motor real (``run_backtest``):

1. Un ``Forecaster`` espía registra todo lo que recibe en ``fit`` y ``predict`` y falla si
   aparece una fila con ``published_utc > cutoff_utc`` (o una columna ``y`` de reales).
2. Filas trampa con valores absurdos publicadas 1 minuto después del corte no deben cambiar
   ni una predicción.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from pulso.backtest.engine import run_backtest
from pulso.config import MARKET_TZ
from pulso.models.baselines import Lag7Weekly, PersistenceLastDay
from tests.models.synthetic import cutoff_for, spot_frame, value

HORIZONS = range(2, 8)
TRAP = 1e6


class Spy:
    """Envuelve un modelo y comprueba cada vista que le entrega el motor."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.name = f"spy_{inner.name}"
        self.fits: list[pd.Timestamp] = []
        self.predictions: dict[date, pd.DataFrame] = {}
        self.max_published_seen: dict[date, pd.Timestamp] = {}

    def _check(self, data, cutoff_utc: pd.Timestamp) -> pd.Timestamp:
        latest = pd.Timestamp.min.tz_localize("UTC")
        for name, frame in data.items():
            assert "y" not in frame.columns, f"{name}: el modelo recibe la columna de reales"
            if frame.empty:
                continue
            published = pd.to_datetime(frame["published_utc"], utc=True)
            leaked = frame[published > cutoff_utc]
            assert leaked.empty, f"{name}: {len(leaked)} filas publicadas tras {cutoff_utc}"
            latest = max(latest, published.max())
        return latest

    def fit(self, data, cutoff_utc):
        self._check(data, cutoff_utc)
        self.fits.append(cutoff_utc)
        self.inner.fit(data, cutoff_utc)

    def predict(self, data, run_date, cutoff_utc, horizons):
        assert cutoff_utc == cutoff_for(run_date), "corte distinto de las 14:00 de Madrid"
        self.max_published_seen[run_date] = self._check(data, cutoff_utc)
        pred = self.inner.predict(data, run_date, cutoff_utc, horizons)
        self.predictions[run_date] = pred
        return pred


def _run(spies, spot, start, end):
    return run_backtest(
        spies, {"spot_hourly": spot}, start, end,
        horizons=HORIZONS, run_time_local="14:00", refit_every_days=28,
    )


def test_espia_nunca_recibe_datos_posteriores_al_corte():
    spot = spot_frame()
    spies = [Spy(Lag7Weekly()), Spy(PersistenceLastDay())]
    start, end = date(2025, 3, 15), date(2025, 4, 20)  # cruza el cambio de hora de marzo
    out = _run(spies, spot, start, end)
    n_runs = (end - start).days + 1
    for spy in spies:
        assert len(spy.predictions) == n_runs
        assert len(spy.fits) == -(-n_runs // 28)  # reentrenos: día 0, 28, ...
        # La vista no es trivial: llega hasta lo publicado justo antes del corte (D+1).
        for run_date, latest in spy.max_published_seen.items():
            assert latest == cutoff_for(run_date, "13:00")
    assert set(out["model"]) == {s.name for s in spies}


def test_fila_publicada_justo_en_el_corte_si_es_visible():
    """El contrato es ``published_utc <= cutoff_utc`` (inclusive)."""
    spot = spot_frame()
    run = date(2025, 5, 12)
    d1 = spot["start_utc"].dt.tz_convert(MARKET_TZ).dt.date == run + timedelta(days=1)
    spot.loc[d1, "published_utc"] = cutoff_for(run)
    spy = Spy(PersistenceLastDay())
    _run([spy], spot, run, run)
    assert spy.predictions[run]["yhat"].iloc[0] == value(run + timedelta(days=1), 0)


def test_trampas_publicadas_un_minuto_despues_no_afectan():
    run = date(2025, 5, 12)
    cutoff = cutoff_for(run)
    clean = spot_frame()
    local_day = clean["start_utc"].dt.tz_convert(MARKET_TZ).dt.date
    future = local_day >= run + timedelta(days=1)
    # OMIE se retrasa: D+1 llega 1 min después del corte; lo demás a su hora normal (después).
    clean.loc[local_day == run + timedelta(days=1), "published_utc"] = cutoff + pd.Timedelta(
        minutes=1
    )
    trapped = clean.copy()
    trapped.loc[future, "price_es"] = TRAP

    honest, cheat = [Spy(Lag7Weekly()), Spy(PersistenceLastDay())], [
        Spy(Lag7Weekly()), Spy(PersistenceLastDay())
    ]
    _run(honest, clean, run, run)
    out = _run(cheat, trapped, run, run)

    for a, b in zip(honest, cheat, strict=True):
        pd.testing.assert_frame_equal(a.predictions[run], b.predictions[run])
        assert (b.predictions[run]["yhat"] < TRAP / 10).all()
    # Sin D+1 visible, la persistencia cae al día D.
    persistence = cheat[1].predictions[run]
    assert persistence["yhat"].iloc[0] == value(run, 0)
    # Los reales (trampa) solo se usan para puntuar, después de predecir.
    assert (out["y"] == TRAP).all()
