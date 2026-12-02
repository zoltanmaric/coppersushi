"""Run point-in-time feature preparation and fit one expanding window."""
from datetime import date
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.inputs.selection import PriceSource
from forecasts.model.features import historical_feature_requests, period_feature_operation, requested_quarters
from forecasts.model.operations import execute, table_node
from forecasts.model.price_features import RequestedQuarters
from forecasts.model.training import TrainedFit, train_archive_fit
from forecasts.model.window import TrainingWindow, required_training_window


def resolve_training_window(config: RunConfig, delivery_date: date) -> TrainingWindow:
    """Resolve the scheduled fit window for the requested delivery day."""
    return required_training_window(delivery_date, config.train_start)


def training_quarters(window: TrainingWindow) -> DataFrame[RequestedQuarters]:
    """Give each training quarter its historical forecast cutoff."""
    return requested_quarters(historical_feature_requests(window.start, window.end_exclusive, complete_from=window.start))


def create_pipeline() -> Pipeline:
    config = "forecast_run_config"
    features = "day_ahead_price_features"
    feature_preparation = Pipeline([
        Node(resolve_training_window, [config, "params:delivery_date"], "training_window"),
        table_node(training_quarters, "training_window", "delivery_quarters"),
        period_feature_operation(),
    ], namespace="prepare_training_features", inputs={"prices": "price_history", config: config},
       parameters="delivery_date", outputs={features: "historical_price_features", "training_window": "training_window"})
    training = Pipeline(train_archive_fit(), namespace="train_archive_fit",
                        inputs={"prices": "price_history", features: "historical_price_features",
                                config: config, "training_window": "training_window"},
                        outputs="published_fit")
    return feature_preparation + training


def run_training(prices: PriceSource, config: RunConfig, delivery_day: date) -> TrainedFit:
    """Run the registered training graph on a caller's verified price history."""
    return cast(TrainedFit, execute(create_pipeline(), price_history=prices, forecast_run_config=config,
                                   **{"params:delivery_date": delivery_day}))
