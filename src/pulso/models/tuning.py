"""Tuning único de hiperparámetros por bloques temporales previos al test.

Uso: ``python -m pulso.models.tuning`` (escribe ``src/pulso/models/params.json``).

Reglas (PLAN.md §16):

- 4 bloques de 8 semanas entre dic-2024 y oct-2025 (una estación cada uno). Los objetivos
  de todos los bloques terminan antes de ``TEST_START``: el periodo de test no se mira nunca
  (los datos se recortan a lo publicado antes de ``TEST_START`` antes de nada).
- En cada bloque se reentrena al inicio y cada 28 días (como el motor), solo con filas de
  fechas de ejecución anteriores y con etiquetas ya publicadas en ese corte (purga).
- Las variables de cada fila son las de su corte original (``pulso.features``).
- Se elige la configuración con menor MAE medio D+2..D+7 (media de los 4 bloques).
- Búsqueda pequeña (<= 20 configuraciones) y resultado congelado en ``params.json``.

Para ir rápido, el tuning de LightGBM entrena solo el P50 (los P10/P90 comparten
hiperparámetros) y construye una única tabla de entrenamiento para todas las fechas. Con la
configuración ganadora se mide además la cobertura del intervalo P10-P90 en los mismos
bloques, sin y con calibración conformal (informativo: no se usa para elegir).
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pulso.config import DEMAND_DIR, MARKET_TZ, PVPC_DIR, SPOT_HOURLY_DIR
from pulso.models.base import DataBundle
from pulso.models.baselines import PersistenceLastDay
from pulso.models.lasso_ar import DEFAULT_LASSO_PARAMS, LassoAR
from pulso.models.lgbm import (
    DEFAULT_HORIZONS,
    DEFAULT_LGBM_PARAMS,
    PARAMS_PATH,
    SPOT_DATASET,
    LightGBMDirect,
    TableBuilder,
    default_table_builder,
    training_run_dates,
)

#: Primer día de ejecución del periodo de test: prohibido para el tuning.
TEST_START = date(2025, 11, 25)
BLOCK_DAYS = 56
REFIT_EVERY_DAYS = 28
RUN_TIME_LOCAL = "14:00"
#: Inicio de cada bloque (lunes); una estación por bloque.
BLOCK_STARTS: tuple[date, ...] = (
    date(2024, 12, 2),  # invierno
    date(2025, 3, 3),  # primavera
    date(2025, 6, 2),  # verano
    date(2025, 9, 1),  # otoño
)
MAX_CONFIGS = 20


def lgbm_grid() -> list[dict[str, Any]]:
    """14 configuraciones, sesgadas hacia menos complejidad y más regularización.

    La ronda anterior (hojas 15/31/63 x árboles 300/600 x ventana) premió lo más simple
    (15 hojas, 300 árboles, ventana creciente; la de 730 días perdió siempre), así que se
    exploran hojas 4/7/15 x (``min_child_samples``, ``reg_lambda``) en (100, 10) y (300, 30)
    x (árboles, learning rate) en (150, 0.05) y (400, 0.03), más el ganador anterior y una
    variante de 7 hojas sin regularización extra como referencias. Ventana creciente.
    """
    base = {**DEFAULT_LGBM_PARAMS, "train_window_days": None}
    grid = [
        {**base, "num_leaves": 15, "n_estimators": 300, "learning_rate": 0.05,
         "min_child_samples": 50, "reg_lambda": 1.0},
        {**base, "num_leaves": 7, "n_estimators": 300, "learning_rate": 0.05,
         "min_child_samples": 50, "reg_lambda": 1.0},
    ]
    for num_leaves in (4, 7, 15):
        for min_child, reg_lambda in ((100, 10.0), (300, 30.0)):
            for n_estimators, learning_rate in ((150, 0.05), (400, 0.03)):
                grid.append({**base, "num_leaves": num_leaves, "n_estimators": n_estimators,
                             "learning_rate": learning_rate, "min_child_samples": min_child,
                             "reg_lambda": reg_lambda})
    return grid


def lasso_grid() -> list[dict[str, Any]]:
    """6 configuraciones: alpha x transformación asinh."""
    return [
        {**DEFAULT_LASSO_PARAMS, "alpha": alpha, "asinh_target": asinh}
        for alpha in (0.1, 0.5, 2.0)
        for asinh in (False, True)
    ]


def blocks(starts: Iterable[date] = BLOCK_STARTS, days: int = BLOCK_DAYS) -> list[dict[str, Any]]:
    """Bloques con sus fechas de reentreno; falla si algún objetivo toca el test."""
    out = []
    for start in starts:
        end = start + timedelta(days=days - 1)
        if end + timedelta(days=max(DEFAULT_HORIZONS)) >= TEST_START:
            raise ValueError(f"El bloque {start} alcanza el periodo de test ({TEST_START})")
        refits = [start + timedelta(days=k) for k in range(0, days, REFIT_EVERY_DAYS)]
        out.append({"start": start, "end": end, "refits": refits})
    return out


def cutoff(run_date: date) -> pd.Timestamp:
    return pd.Timestamp(f"{run_date} {RUN_TIME_LOCAL}").tz_localize(MARKET_TZ).tz_convert("UTC")


def truncate_before_test(data: DataBundle) -> dict[str, pd.DataFrame]:
    """Solo lo publicado antes de las 00:00 Madrid de ``TEST_START``."""
    limit = pd.Timestamp(TEST_START).tz_localize(MARKET_TZ).tz_convert("UTC")
    out = {}
    for name, frame in data.items():
        published = pd.to_datetime(frame["published_utc"], utc=True)
        out[name] = frame[published < limit].reset_index(drop=True)
    return out


def label_published(table: pd.DataFrame, spot: pd.DataFrame) -> pd.Series:
    """Instante de publicación de la etiqueta ``y`` de cada fila (el del precio spot)."""
    pub = spot[["start_utc", "published_utc"]].copy()
    pub["start_utc"] = pd.to_datetime(pub["start_utc"], utc=True)
    pub["published_utc"] = pd.to_datetime(pub["published_utc"], utc=True)
    keys = pd.DataFrame({"start_utc": pd.to_datetime(table["start_utc"], utc=True)})
    merged = keys.merge(pub.drop_duplicates("start_utc"), on="start_utc", how="left")
    return pd.Series(merged["published_utc"].to_numpy(), index=table.index)


def train_rows(
    table: pd.DataFrame, refit: date, window_days: int | None, published: pd.Series
) -> pd.DataFrame:
    """Filas visibles al reentrenar en ``refit``: ejecuciones previas y etiqueta publicada."""
    run = pd.to_datetime(table["run_date"]).dt.date
    keep = (run < refit) & (published <= cutoff(refit))
    if window_days is not None:
        keep &= run >= refit - timedelta(days=int(window_days))
    return table[keep.to_numpy()]


def evaluate(
    make_model, table: pd.DataFrame, published: pd.Series, block_list: Sequence[Mapping],
    window_days: int | None,
) -> dict[str, Any]:
    """MAE por bloque y horizonte de un modelo con ``fit_table``/``predict_table``."""
    run = pd.to_datetime(table["run_date"]).dt.date
    per_block = []
    for block in block_list:
        parts = []
        for i, refit in enumerate(block["refits"]):
            until = block["refits"][i + 1] if i + 1 < len(block["refits"]) else (
                block["end"] + timedelta(days=1)
            )
            model = make_model()
            model.fit_table(train_rows(table, refit, window_days, published))
            rows = table[((run >= refit) & (run < until)).to_numpy()]
            pred = model.predict_table(rows)
            parts.append(pred.merge(
                rows[["horizon", "start_utc", "y"]].assign(
                    start_utc=lambda f: pd.to_datetime(f["start_utc"], utc=True)
                ).drop_duplicates(["horizon", "start_utc"]),
                on=["horizon", "start_utc"], how="left",
            ))
        scored = pd.concat(parts, ignore_index=True).dropna(subset=["y"])
        by_h = (scored["y"] - scored["yhat"]).abs().groupby(scored["horizon"]).mean()
        entry = {
            "start": block["start"].isoformat(),
            "mae_by_horizon": {int(h): round(float(v), 3) for h, v in by_h.items()},
            "mae": round(float(by_h.mean()), 3),
        }
        if "yhat_p10" in scored:
            inside = (scored["y"] >= scored["yhat_p10"]) & (scored["y"] <= scored["yhat_p90"])
            entry["coverage_p10_p90"] = round(float(inside.mean()), 4)
            entry["width_p10_p90"] = round(
                float((scored["yhat_p90"] - scored["yhat_p10"]).mean()), 3
            )
        per_block.append(entry)
    out = {"mae": round(float(np.mean([b["mae"] for b in per_block])), 3),
           "blocks": per_block}
    if all("coverage_p10_p90" in b for b in per_block):
        out["coverage_p10_p90"] = round(
            float(np.mean([b["coverage_p10_p90"] for b in per_block])), 4
        )
        out["width_p10_p90"] = round(float(np.mean([b["width_p10_p90"] for b in per_block])), 3)
    return out


def persistence_mae(data: DataBundle, block_list: Sequence[Mapping]) -> dict[str, Any]:
    """MAE del tonto listo en los mismos bloques (contexto, no se usa para elegir)."""
    spot = data[SPOT_DATASET]
    published = pd.to_datetime(spot["published_utc"], utc=True)
    actual = spot.assign(start_utc=pd.to_datetime(spot["start_utc"], utc=True)).set_index(
        "start_utc"
    )["price_es"]
    model, per_block = PersistenceLastDay(), []
    for block in block_list:
        errors = []
        for day in pd.date_range(block["start"], block["end"], freq="D"):
            c = cutoff(day.date())
            view = {SPOT_DATASET: spot[published <= c]}
            pred = model.predict(view, day.date(), c, DEFAULT_HORIZONS)
            y = actual.reindex(pd.to_datetime(pred["start_utc"], utc=True)).to_numpy()
            errors.append(pd.DataFrame({"horizon": pred["horizon"],
                                        "err": np.abs(y - pred["yhat"].to_numpy())}))
        err = pd.concat(errors).dropna()
        per_block.append(round(float(err.groupby("horizon")["err"].mean().mean()), 3))
    return {"mae": round(float(np.mean(per_block)), 3), "blocks": per_block}


def run_tuning(
    data: DataBundle,
    table_builder: TableBuilder | None = None,
    starts: Iterable[date] = BLOCK_STARTS,
    lgbm_configs: Sequence[Mapping[str, Any]] | None = None,
    lasso_configs: Sequence[Mapping[str, Any]] | None = None,
    log=print,
) -> dict[str, Any]:
    """Ejecuta la búsqueda y devuelve el contenido de ``params.json``."""
    lgbm_configs = list(lgbm_configs if lgbm_configs is not None else lgbm_grid())
    lasso_configs = list(lasso_configs if lasso_configs is not None else lasso_grid())
    if len(lgbm_configs) + len(lasso_configs) > MAX_CONFIGS:
        raise ValueError(f"Búsqueda demasiado grande (> {MAX_CONFIGS} configuraciones)")
    block_list = blocks(starts)
    data = truncate_before_test(data)
    build = table_builder or default_table_builder()
    last_run = max(b["end"] for b in block_list)
    run_dates = training_run_dates(data, cutoff(last_run + timedelta(days=1)), None)
    t0 = time.perf_counter()
    table = build(data, run_dates, list(DEFAULT_HORIZONS), run_time_local=RUN_TIME_LOCAL)
    log(f"Tabla: {len(table)} filas en {time.perf_counter() - t0:.1f} s")
    published = label_published(table, data[SPOT_DATASET])
    target = pd.to_datetime(table["target_date"]).dt.date
    if (target >= TEST_START).any():
        raise AssertionError("La tabla de tuning contiene objetivos del periodo de test")

    results: dict[str, list[dict[str, Any]]] = {"lgbm": [], "lasso_ar": []}
    for section, configs, factory in (
        ("lgbm", lgbm_configs,
         lambda p: (lambda: LightGBMDirect(p, quantiles=False))),
        ("lasso_ar", lasso_configs, lambda p: (lambda: LassoAR(p))),
    ):
        for params in configs:
            t0 = time.perf_counter()
            score = evaluate(factory(params), table, published, block_list,
                             params.get("train_window_days"))
            seconds = round(time.perf_counter() - t0, 1)
            results[section].append({"params": dict(params), **score, "seconds": seconds})
            log(f"{section} {dict(params)} -> MAE {score['mae']:.3f} ({seconds} s)")

    best_lgbm = min(results["lgbm"], key=lambda c: c["mae"])["params"]
    interval: dict[str, Any] = {}
    for label, conformal in (("raw", False), ("conformal", True)):
        t0 = time.perf_counter()
        score = evaluate(
            lambda c=conformal: LightGBMDirect(best_lgbm, quantiles=True, conformal=c),
            table, published, block_list, best_lgbm.get("train_window_days"),
        )
        interval[label] = {
            "coverage_p10_p90": score["coverage_p10_p90"],
            "width_p10_p90": score["width_p10_p90"],
            "coverage_by_block": [b["coverage_p10_p90"] for b in score["blocks"]],
            "seconds": round(time.perf_counter() - t0, 1),
        }
        log(f"lgbm intervalo {label}: cobertura {score['coverage_p10_p90']:.3f}, "
            f"ancho {score['width_p10_p90']:.1f}")

    reference = persistence_mae(data, block_list)
    log(f"persistence_last_day -> MAE {reference['mae']:.3f}")
    out: dict[str, Any] = {
        "frozen_utc": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "frozen": True,
        "selection": "MAE medio D+2..D+7, media de los bloques (menor es mejor)",
        "test_start": TEST_START.isoformat(),
        "blocks": [{"start": b["start"].isoformat(), "end": b["end"].isoformat(),
                    "refits": [r.isoformat() for r in b["refits"]]} for b in block_list],
        "reference_persistence": reference,
    }
    for section, candidates in results.items():
        best = min(candidates, key=lambda c: c["mae"])
        out[section] = {
            "params": best["params"],
            "mae": best["mae"],
            "skill_vs_persistence": round(1 - best["mae"] / reference["mae"], 4),
            "blocks": best["blocks"],
            "candidates": [{"params": c["params"], "mae": c["mae"], "seconds": c["seconds"]}
                           for c in candidates],
        }
    out["lgbm"]["interval_p10_p90"] = {"nominal": 0.8, **interval}
    return out


def load_data() -> dict[str, pd.DataFrame]:
    from pulso.ingest.storage import read_dataset

    return {
        "spot_hourly": read_dataset(SPOT_HOURLY_DIR),
        "redata_demand": read_dataset(DEMAND_DIR),
        "redata_pvpc": read_dataset(PVPC_DIR),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=PARAMS_PATH)
    args = parser.parse_args(argv)
    out = run_tuning(load_data())
    args.output.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    print(f"Guardado {args.output}")


if __name__ == "__main__":
    main()
