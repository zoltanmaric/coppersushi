"""Forecast and score historical delivery days with saved model versions."""
from kedro.pipeline import Node, Pipeline

from forecasts.evaluation.fit_dataset import select_scheduled_model_versions
from forecasts.evaluation.forecast_pipeline import forecast_day_ahead_prices
from forecasts.evaluation.score_pipeline import evaluate_forecasts


def evaluate_model_versions() -> Pipeline:
    return Pipeline([
        Node(select_scheduled_model_versions, ["published_model_versions", "forecast_run_config"], "scheduled_model_versions"),
        forecast_day_ahead_prices(),
        evaluate_forecasts(),
    ], namespace="evaluate_model_versions", prefix_datasets_with_namespace=False)


def create_pipeline() -> Pipeline:
    return Pipeline(evaluate_model_versions(), inputs={
        "published_model_versions": "stored_model_versions",
        "backtest.day_ahead_features": "stored_day_ahead_features",
    })
