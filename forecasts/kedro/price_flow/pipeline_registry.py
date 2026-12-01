"""Bind forecast functions to the historical replay catalog."""
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from kedro.pipeline import Node, Pipeline
import pandera.polars as pa
from pandera.typing.polars import DataFrame
import pyarrow as arrow
import polars as pl

from forecasts.evaluation.contracts import Predictions
from forecasts.model.contracts import DayForecast
from forecasts.model.tables import Features
from .datasets import PublishedFit

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import prediction_table
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceHistory, PriceVersions, read_prices
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.inputs.snapshot import price_revision_rows
from forecasts.inputs.sources import SmardArchive, decode_smard_prices
from forecasts.model.features import FeatureRequest, build_day_ahead_price_features, day_feature_operation, historical_feature_request, select_delivery_features
from forecasts.model.prediction import predict_day
from forecasts.model.training import model_training, training_feature_requests
from forecasts.model.window import TrainingWindow, required_training_window
from forecasts.model.operations import table_node


def archived_price_snapshot(prices: DataFrame[PriceHistory], archive: SmardArchive,
                           inventory: Report) -> DataFrame[PriceVersions]:
    """Bind the collector's price revisions to the original archive name."""
    checksum = archive.checksum
    original, = [entry for entry in inventory["payloads"] if entry["sha256"] == checksum]
    evidence = {"source_update_utc": None, "retrieved_at_utc": None, "timing_evidence": "assumed",
                "raw_key": f"raw/prices/{checksum}/{Path(original['path']).name}"}
    rows = price_revision_rows(prices, checksum, evidence)
    return read_prices(validate("prices", arrow.Table.from_pylist(rows, schema=SCHEMAS["prices"])))


def _delivery_day(value: str, config: RunConfig) -> date:
    """Read the local calendar date supplied through YAML or the CLI."""
    day = date.fromisoformat(value)
    if not config.evaluation_start <= day < config.end_exclusive:
        raise ValueError(f"{day} is outside the configured evaluation period")
    return day


def replay_training_window(config: RunConfig, delivery_date: str) -> TrainingWindow:
    return required_training_window(_delivery_day(delivery_date, config), config.train_start)


def delivery_feature_request(config: RunConfig, delivery_date: str, require_complete: bool) -> FeatureRequest:
    return historical_feature_request(_delivery_day(delivery_date, config), require_complete)


def historical_feature_rows(prices: DataFrame[PriceVersions], config: RunConfig, delivery_date: str) -> DataFrame[Features]:
    window = replay_training_window(config, delivery_date)
    return build_day_ahead_price_features(prices, training_feature_requests(window))


def collect_feature_rows(history: DataFrame[Features], delivery: DataFrame[Features]) -> DataFrame[Features]:
    return Features.validate(pl.concat([history, delivery]))


def select_forecast_quarters(rows: DataFrame[Features], config: RunConfig, delivery_date: str) -> DataFrame[Features]:
    return select_delivery_features(rows, historical_feature_request(_delivery_day(delivery_date, config), False))


class IssuedPredictions(Predictions):
    """Forecast quarters attributed to the loaded monthly fit."""
    fit_id: str = pa.Field(str_length={"min_value": 1})


@dataclass(frozen=True)
class ReplayForecast:
    """Daily predictions with the identity and settings of their generating fit."""
    forecast: DayForecast
    fit_id: str
    fit_day: date
    config: RunConfig


def _validate_fit(fit: PublishedFit, window: TrainingWindow, config: RunConfig) -> PublishedFit:
    if fit.window != window:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested training window")
    requested = replace(config, evaluation_start=fit.config.evaluation_start, end_exclusive=fit.config.end_exclusive)
    if fit.config != requested:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested configuration")
    return fit


def forecast_with_fit(rows: DataFrame[Features], fit: PublishedFit, config: RunConfig) -> ReplayForecast:
    day = rows["delivery_date"].unique().item()
    _validate_fit(fit, required_training_window(day, config.train_start), config)
    forecast = predict_day(rows, fit.models, fit.reference, fit.config)
    return ReplayForecast(forecast, fit.fit_id, fit.window.end_exclusive, fit.config)


def issued_predictions(rows: DataFrame[Features], issued: ReplayForecast) -> DataFrame[IssuedPredictions]:
    result = prediction_table(rows, issued.forecast, issued.fit_day, issued.config)
    return IssuedPredictions.validate(result.with_columns(pl.lit(issued.fit_id).alias("fit_id")))


def register_pipelines() -> dict[str, Pipeline]:
    snapshot = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
    ], namespace="prepare_price_history", inputs={"smard_archive", "archive_inventory"}, outputs="price_snapshot")
    config = "forecast_run_config"
    day = "params:delivery_date"
    complete = "params:require_complete"
    shared = "day_ahead_price_features"
    history = table_node(historical_feature_rows, ["price_snapshot", config, day], "historical_features")
    delivery = Pipeline([
        Node(delivery_feature_request, [config, day, complete], "request"),
        day_feature_operation(),
    ], inputs={"prices": "price_snapshot"})

    combined = Pipeline([
        history, delivery,
        table_node(collect_feature_rows, ["historical_features", "delivery_day_features"], shared),
    ], namespace="build_day_ahead_price_features", inputs={"price_snapshot", config},
       parameters={"delivery_date", "require_complete"}, outputs=shared)

    training = Pipeline([
        Node(replay_training_window, [config, day], "training_window"),
        Pipeline(model_training(), inputs={"prices": "price_snapshot"}),
    ], namespace="train_model", inputs={shared, "price_snapshot", config}, parameters="delivery_date",
       outputs="published_fit")

    forecast = Pipeline([
        table_node(select_forecast_quarters, [shared, config, day], "forecast_quarters"),
        Node(forecast_with_fit, ["forecast_quarters", "published_fit", config], "day_forecast"),
        table_node(issued_predictions, ["forecast_quarters", "day_forecast"], "final_forecast"),
    ], namespace="forecast_delivery_day", inputs={shared, "published_fit", config},
       parameters="delivery_date", outputs="final_forecast")

    training_features = Pipeline([history], namespace="build_day_ahead_price_features",
                                 inputs={"price_snapshot", config}, parameters="delivery_date",
                                 outputs={"historical_features": "historical_price_features"})
    delivery_features = Pipeline(delivery, namespace="build_day_ahead_price_features",
                                 inputs={"price_snapshot", config}, parameters={"delivery_date", "require_complete"},
                                 outputs={"delivery_day_features": "requested_price_features"})
    return {
        "__default__": snapshot + combined + training + forecast,
        "training": snapshot + training_features + Pipeline(training, inputs={shared: "historical_price_features"}),
        "inference": snapshot + delivery_features + Pipeline(forecast, inputs={shared: "requested_price_features"}),
        "issue_detail": snapshot + delivery_features,
    }
