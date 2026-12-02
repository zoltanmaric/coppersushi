"""Forecast and score historical delivery days with saved model versions."""
from kedro.pipeline import Node, Pipeline

from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import FitBundle
from forecasts.evaluation.forecast_pipeline import forecast_day_ahead_prices
from forecasts.evaluation.score_pipeline import evaluate_forecasts


def pin_model_versions(versions: FitBundle, config: RunConfig) -> FitBundle:
    """Hold the verified versions for both forecasting and scoring."""
    versions.require_config(config, allow_evaluation_slice=True)
    return versions


def evaluate_model_versions() -> Pipeline:
    return Pipeline([
        Node(pin_model_versions, ["published_model_versions", "forecast_run_config"], "pinned_model_versions"),
        forecast_day_ahead_prices(),
        evaluate_forecasts(),
    ], namespace="evaluate_model_versions", prefix_datasets_with_namespace=False)


def create_pipeline() -> Pipeline:
    return Pipeline(evaluate_model_versions(), inputs={
        "published_model_versions": "stored_model_versions",
        "backtest.day_ahead_features": "stored_day_ahead_features",
    })
