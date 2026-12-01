"""Bind forecast functions to the historical replay catalog."""
from dataclasses import replace
from datetime import date, timedelta

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import pyarrow as arrow

from forecasts.kedro.price_flow.snapshot_pipeline import declared_snapshot_pipeline
from forecasts.evaluation.trace import quarter_inspection_pipeline
from forecasts.evaluation.workflow import backtest_pipeline
from forecasts.evaluation.contracts import Predictions
from forecasts.market import cutoff, require_quarters
from forecasts.model.price_features import RequestedQuarters
from forecasts.model.tables import Features
from forecasts.kedro.price_flow.datasets import PublishedFit

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import forecast_day_ahead_prices
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceHistory, PriceVersions, read_prices
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.inputs.snapshot import archive_key, archived_revision_evidence, price_revision_rows
from forecasts.inputs.sources import SmardArchive, decode_smard_prices
from forecasts.model.features import historical_feature_request, period_feature_operation, requested_quarters
from forecasts.model.training import model_training, training_feature_requests
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.operations import table_node


def archived_price_snapshot(prices: DataFrame[PriceHistory], archive: SmardArchive,
                           inventory: Report) -> DataFrame[PriceVersions]:
    """Bind the collector's price revisions to the original archive name."""
    checksum = archive.checksum
    original, = [entry for entry in inventory["payloads"] if entry["sha256"] == checksum]
    evidence = archived_revision_evidence(archive_key("prices", checksum, original["path"]), None)
    rows = price_revision_rows(prices, checksum, evidence)
    return read_prices(validate("prices", arrow.Table.from_pylist(rows, schema=SCHEMAS["prices"])))


def _delivery_day(day: date, config: RunConfig) -> date:
    """Require the delivery day to fall within the replay period."""
    if not config.evaluation_start <= day < config.end_exclusive:
        raise ValueError(f"{day} is outside the configured evaluation period")
    return day


def resolve_training_window(config: RunConfig, delivery_date: date) -> TrainingWindow:
    return required_training_window(_delivery_day(delivery_date, config), config.train_start)


def build_delivery_quarters(config: RunConfig, delivery_date: date, require_complete: bool) -> DataFrame[RequestedQuarters]:
    day = _delivery_day(delivery_date, config)
    return requested_quarters([historical_feature_request(day, require_complete)])


def training_quarters(window: TrainingWindow) -> DataFrame[RequestedQuarters]:
    return requested_quarters(training_feature_requests(window))


def _validate_fit(fit: PublishedFit, window: TrainingWindow, config: RunConfig) -> PublishedFit:
    if fit.window != window:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested training window")
    requested = replace(config, evaluation_start=fit.config.evaluation_start, end_exclusive=fit.config.end_exclusive)
    if fit.config != requested:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested configuration")
    return fit


def forecast_with_fit(rows: DataFrame[Features], fit: PublishedFit, config: RunConfig,
                      delivery_date: date) -> DataFrame[Predictions]:
    day = _delivery_day(delivery_date, config)
    require_quarters(rows["delivery_utc"], day, day + timedelta(days=1), "Requested delivery features")
    if rows["information_cutoff_utc"].unique().to_list() != [cutoff(day)]:
        raise ValueError(f"Forecast features do not match the information cutoff for {day}")
    _validate_fit(fit, required_training_window(day, config.train_start), config)
    return forecast_day_ahead_prices(rows, fit.models, fit.reference, fit.window.end_exclusive, fit.fit_id, fit.config)


def register_pipelines() -> dict[str, Pipeline]:
    snapshot = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
    ], namespace="prepare_price_history", inputs={"smard_archive", "archive_inventory"}, outputs="price_snapshot")
    config = "forecast_run_config"
    day = "params:delivery_date"
    complete = "params:require_complete"
    shared = "day_ahead_price_features"
    training_features = Pipeline([
        Node(resolve_training_window, [config, day], "training_window"),
        table_node(training_quarters, "training_window", "delivery_quarters"),
        period_feature_operation(),
    ], namespace="prepare_training_features", inputs={"prices": "price_snapshot", config: config}, parameters="delivery_date",
       outputs={shared: "historical_price_features", "training_window": "training_window"})
    training = Pipeline(model_training(), namespace="train_archive_fit",
                        inputs={"prices": "price_snapshot", shared: "historical_price_features",
                                config: config, "training_window": "training_window"},
                        outputs="published_fit")

    delivery_features = Pipeline([
        table_node(build_delivery_quarters, [config, day, complete], "delivery_quarters"),
        period_feature_operation(),
    ], namespace="build_day_ahead_price_features", inputs={"prices": "price_snapshot", config: config},
       parameters={"delivery_date", "require_complete"}, outputs={shared: "requested_price_features"})
    forecast = table_node(forecast_with_fit, ["requested_price_features", "published_fit", config, day], "final_forecast")
    backtest = backtest_pipeline()
    return {
        "__default__": backtest,
        "backtest_from_sources": declared_snapshot_pipeline(backtest),
        "inspect_quarter": quarter_inspection_pipeline(),
        "training": snapshot + training_features + training,
        "inference": snapshot + delivery_features + Pipeline([forecast]),
        "issue_detail": snapshot + delivery_features,
    }
