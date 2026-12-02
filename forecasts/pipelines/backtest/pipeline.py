"""Evaluate forecast fits, predictions and scores over a configured period."""
from kedro.pipeline import Pipeline

from forecasts.config import RunConfig
from forecasts.evaluation.fit_pipeline import train_model_versions
from forecasts.pipelines.evaluate_model_versions.pipeline import evaluate_model_versions
from forecasts.model.features import (
    DeliveryDayFeatureRequest, build_feature_requests, build_day_ahead_features, prepare_delivery_intervals,
)


def backtest_feature_requests(config: RunConfig) -> list[DeliveryDayFeatureRequest]:
    """Include warm-up days and require complete features from the start of training."""
    return build_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)


def create_pipeline() -> Pipeline:
    """The executable evaluation shared by the tracked runner, local CLI and Viz."""
    prices, config = "verified_price_snapshot", "forecast_run_config"
    features = "backtest.day_ahead_features"
    return Pipeline([
        prepare_delivery_intervals(backtest_feature_requests, config, "backtest"),
        build_day_ahead_features(prices, "backtest.delivery_intervals", features, "backtest"),
        train_model_versions(),
        evaluate_model_versions(),
    ])
