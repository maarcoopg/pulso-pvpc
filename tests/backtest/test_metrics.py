"""Métricas con cálculos conocidos y comparación de muestras idénticas."""

import numpy as np
import pandas as pd
import pytest

from pulso.backtest.metrics import mae, metric_table, rmse, skill, summary_table


def predictions():
    base = pd.DataFrame(
        {
            "run_date": ["2024-10-25"] * 2,
            "horizon": [2, 2],
            "start_utc": pd.to_datetime(["2024-10-27 00:00Z", "2024-10-27 01:00Z"]),
            "y": [0.0, 0.0],
            "yhat": [2.0, 4.0],
            "model": "ref",
        }
    )
    other = base.assign(model="other", yhat=[1.0, 2.0])
    return pd.concat([base, other], ignore_index=True)


def test_known_metrics_and_summary():
    assert mae([0, 0], [1, 2]) == 1.5
    assert rmse([0, 0], [1, 2]) == pytest.approx(np.sqrt(2.5))
    assert skill(1.5, 3) == 0.5
    table = metric_table(predictions(), "ref", ["hour"])
    assert table["hour"].tolist() == [2, 2]
    assert table["n"].tolist() == [2, 2]
    assert table.set_index("model").loc["other", "skill"] == 0.5
    summary = summary_table(predictions(), "ref")
    assert set(summary["dimension"]) == {"global", "horizon", "hour", "month"}
    assert "2024-10" in summary["value"].tolist()


def test_perfect_reference_skill_is_undefined():
    frame = predictions()
    frame.loc[frame["model"].eq("ref"), "yhat"] = 0
    assert metric_table(frame, "ref")["skill"].isna().all()
    assert np.isnan(skill(0, 0))


def test_different_samples_rejected():
    with pytest.raises(ValueError, match="muestra distinta"):
        metric_table(predictions().iloc[:-1], "ref")


def test_incomplete_month_retains_observed_count():
    summary = summary_table(predictions(), "ref")
    monthly = summary.loc[summary["dimension"].eq("month")]
    assert monthly["value"].tolist() == ["2024-10", "2024-10"]
    assert monthly["n"].tolist() == [2, 2]


def test_pinball_and_coverage_with_point_only_reference():
    from pulso.backtest.metrics import pinball_loss

    frame = predictions()
    frame.loc[frame.model == "other", "yhat_p10"] = [-1.0, 1.0]
    frame.loc[frame.model == "other", "yhat_p90"] = [3.0, 4.0]
    table = metric_table(frame, "ref").set_index("model")
    assert table.loc["other", "pinball_p10"] == pytest.approx(0.5)
    assert table.loc["other", "pinball_p50"] == pytest.approx(0.75)
    assert table.loc["other", "pinball_p90"] == pytest.approx(0.35)
    assert table.loc["other", "coverage_p10_p90"] == 0.5
    assert np.isnan(table.loc["ref", "coverage_p10_p90"])
    assert np.isnan(table.loc["ref", "pinball_p10"])
    assert pinball_loss([0.0, 0.0], [-1.0, 1.0], 0.1) == pytest.approx(0.5)
