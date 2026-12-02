"""Evaluate forecast fits, predictions and scores over a configured period."""
from kedro.pipeline import Node, Pipeline

from forecasts.config import RunConfig
from forecasts.evaluation.fit_pipeline import train_model
from forecasts.evaluation.forecast_pipeline import forecast_delivery_days
from forecasts.evaluation.score_pipeline import evaluate_forecasts
from forecasts.model.features import (
    DeliveryDayFeatureRequest, build_delivery_intervals, build_price_features,
    historical_feature_requests,
)
from forecasts.model.operations import table_node


def backtest_feature_requests(config: RunConfig) -> list[DeliveryDayFeatureRequest]:
    """Include warm-up days and require complete features from the start of training."""
    return historical_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)


def create_pipeline() -> Pipeline:
    """The executable evaluation shared by the tracked runner, local CLI and Viz."""
    prices, config = "verified_price_snapshot", "forecast_run_config"
    features = "day_ahead_price_features"
    return Pipeline([
        Pipeline([
            Node(backtest_feature_requests, config, "feature_requests"),
            table_node(build_delivery_intervals, "feature_requests", "delivery_intervals"),
        ], namespace="backtest", inputs=config),
        build_price_features(prices, "backtest.delivery_intervals", features, "backtest"),
        train_model(),
        forecast_delivery_days(),
        evaluate_forecasts(),
    ])
