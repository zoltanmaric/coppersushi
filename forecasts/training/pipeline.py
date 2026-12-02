"""Run point-in-time feature preparation and fit one expanding window."""
from datetime import date
from typing import cast

from kedro.pipeline import Node, Pipeline

from forecasts.config import RunConfig
from forecasts.inputs.selection import PriceSource
from forecasts.model.features import (
    DeliveryDayFeatureRequest, build_feature_requests, build_day_ahead_features, prepare_delivery_intervals,
)
from forecasts.model.operations import execute
from forecasts.training.fit import TrainedFit, train_model_version
from forecasts.model.window import TrainingWindow, required_training_window


TRAIN_MODEL_VERSION_NAMESPACE = "train_model_version"


def resolve_training_window(config: RunConfig, delivery_date: date) -> TrainingWindow:
    """Resolve the scheduled fit window for the requested delivery day."""
    return required_training_window(delivery_date, config.train_start)


def training_feature_requests(window: TrainingWindow) -> list[DeliveryDayFeatureRequest]:
    return build_feature_requests(window.start, window.end_exclusive, complete_from=window.start)


def create_pipeline() -> Pipeline:
    config = "forecast_run_config"
    features = "day_ahead_features"
    return Pipeline([
        Node(resolve_training_window, [config, "params:delivery_date"], "training_window"),
        prepare_delivery_intervals(training_feature_requests, "training_window", "training"),
        build_day_ahead_features("price_history", "training.delivery_intervals", "training.day_ahead_features", "training"),
        Pipeline(train_model_version(), namespace=TRAIN_MODEL_VERSION_NAMESPACE,
                 inputs={"prices": "price_history", features: "training.day_ahead_features",
                         config: config, "training_window": "training_window"},
                 outputs="published_model_version"),
    ])


def run_training(prices: PriceSource, config: RunConfig, delivery_day: date) -> TrainedFit:
    """Run the registered training graph on a caller's verified price history."""
    return cast(TrainedFit, execute(create_pipeline(), price_history=prices, forecast_run_config=config,
                                   **{"params:delivery_date": delivery_day}))
