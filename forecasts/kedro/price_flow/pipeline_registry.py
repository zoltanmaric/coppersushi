"""Bind forecast functions to the historical replay catalog."""
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TypedDict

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
from forecasts.model.features import build_features_for_delivery_days, day_feature_operation, replay_issue
from forecasts.model.prediction import predict_day
from forecasts.model.training import monthly_training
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


class ReplayDates(TypedDict):
    """Berlin delivery day, first issue of its fit window, and first training day."""

    delivery_day: date
    fit_day: date
    train_start: date


def parse_delivery_date(value: str) -> date:
    """Read the local calendar date supplied through YAML or the CLI."""
    return date.fromisoformat(value)


def replay_dates(delivery_date: date, config: RunConfig) -> ReplayDates:
    if not config.evaluation_start <= delivery_date < config.end_exclusive:
        raise ValueError(f"{delivery_date} is outside the configured evaluation period")
    return ReplayDates(
        delivery_day=delivery_date,
        fit_day=max(config.evaluation_start, delivery_date.replace(day=1)),
        train_start=config.train_start,
    )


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


def forecast_with_fit(rows: DataFrame[Features], fit: PublishedFit, fit_day: date,
                      config: RunConfig) -> ReplayForecast:
    if fit.fit_day != fit_day or fit.config != config:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested fit day and configuration")
    forecast = predict_day(rows, fit.models, fit.reference, fit.config)
    return ReplayForecast(forecast, fit.fit_id, fit.fit_day, fit.config)


def issued_predictions(rows: DataFrame[Features], issued: ReplayForecast) -> DataFrame[IssuedPredictions]:
    result = prediction_table(rows, issued.forecast, issued.fit_day, issued.config)
    return IssuedPredictions.validate(result.with_columns(pl.lit(issued.fit_id).alias("fit_id")))


def register_pipelines() -> dict[str, Pipeline]:
    snapshot = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
    ], namespace="collect_price_snapshot", inputs={"smard_archive", "archive_inventory"}, outputs="price_snapshot")
    settings = Pipeline([Node(RunConfig.from_dict, "run_settings", "forecast_run_config", name="parse_run_config")])
    dates = Pipeline([
        Node(parse_delivery_date, "params:delivery_date", "delivery_date"),
        Node(replay_dates, ["delivery_date", "forecast_run_config"],
             {"delivery_day": "delivery_day", "fit_day": "fit_day", "train_start": "train_start"}),
    ], namespace="resolve_replay_dates", inputs="forecast_run_config", parameters="delivery_date",
       outputs={"delivery_day", "fit_day", "train_start"})
    inputs = snapshot + settings + dates
    history = Pipeline([table_node(
        build_features_for_delivery_days,
        {"reader": "price_snapshot", "start": "train_start", "end": "fit_day", "complete_from": "train_start"},
        "training_window_features",
    )])
    training = monthly_training()
    training_inputs = {name: name for name in training.inputs()}
    training_inputs["prices"] = "price_snapshot"
    train = history + Pipeline(training, namespace="fit_month", inputs=training_inputs, outputs="monthly_fit")
    daily = Pipeline([Node(replay_issue, ["delivery_day", "params:require_complete"], "issue"), day_feature_operation()],
                     namespace="build_delivery_day_features", inputs={"delivery_day": "delivery_day", "prices": "price_snapshot"}, parameters="require_complete",
                     outputs="delivery_day_features")
    predict = daily + Pipeline([
        Node(forecast_with_fit, ["delivery_day_features", "monthly_fit", "fit_day", "forecast_run_config"], "day_forecast"),
        table_node(issued_predictions, ["delivery_day_features", "day_forecast"], "final_forecast"),
    ], namespace="forecast_delivery_day", inputs={"monthly_fit", "fit_day", "forecast_run_config", "delivery_day_features"},
       outputs="final_forecast")
    return {"__default__": inputs + train + predict, "training": inputs + train, "inference": inputs + predict}
