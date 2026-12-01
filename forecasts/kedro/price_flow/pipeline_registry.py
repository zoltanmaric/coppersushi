"""Bind forecast functions to the historical replay catalog."""
from datetime import date
from pathlib import Path

from kedro.pipeline import Node, Pipeline
import pandera.polars as pa
from pandera.typing.polars import DataFrame
from catboost import CatBoostRegressor
from pydantic import BaseModel, ConfigDict
import pyarrow as arrow
import polars as pl

from forecasts.evaluation.contracts import Predictions
from forecasts.model.contracts import DayForecast, Reference
from forecasts.model.tables import Features
from .datasets import PublishedFit

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import prediction_table
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceHistory, PriceVersions, read_prices
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import price_revision_rows
from forecasts.inputs.sources import SmardArchive, decode_smard_prices
from forecasts.model.features import build_features, day_feature_operation, replay_issue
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


def price_reader(snapshot: DataFrame[PriceVersions]) -> InputReader:
    return InputReader({"prices": snapshot.to_arrow()})


class ReplayDates(BaseModel):
    """Berlin delivery day, first issue of its fit window, and first training day."""
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    delivery_day: date
    fit_day: date
    train_start: date

    def as_datasets(self) -> dict[str, date]:
        """Expose the named dates to downstream Kedro nodes."""
        return self.model_dump(mode="python")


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


def open_monthly_fit(fit: PublishedFit, fit_day: date,
                     config: RunConfig) -> tuple[dict[str, CatBoostRegressor], Reference, str]:
    """Admit a published fit for this window and return its native prediction inputs."""
    if fit.fit_day != fit_day or fit.config != config:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested fit day and configuration")
    return fit.models, fit.reference, fit.fit_id


def issued_predictions(rows: DataFrame[Features], forecast: DayForecast, fit_day: date,
                       config: RunConfig, fit_id: str) -> DataFrame[IssuedPredictions]:
    result = prediction_table(rows, forecast, fit_day, config)
    return IssuedPredictions.validate(result.with_columns(pl.lit(fit_id).alias("fit_id")))


def register_pipelines() -> dict[str, Pipeline]:
    snapshot = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
    ], namespace="collect_price_snapshot", inputs={"smard_archive", "archive_inventory"}, outputs="price_snapshot")
    dates = Pipeline([
        Node(RunConfig.from_dict, "run_settings", "config", name="parse_run_config"),
        Node(parse_delivery_date, "params:delivery_date", "delivery_date"),
        Node(replay_dates, ["delivery_date", "config"], "replay_window"),
        Node(ReplayDates.as_datasets, "replay_window",
             {"delivery_day": "day", "fit_day": "fit_day", "train_start": "train_start"}, name="unpack_replay_dates"),
    ], namespace="resolve_replay_dates", inputs="run_settings", parameters="delivery_date",
       outputs={"day", "config", "fit_day", "train_start"})
    inputs = snapshot + dates + Pipeline([Node(price_reader, "price_snapshot", "reader")])
    history = Pipeline([table_node(build_features, {"reader": "reader", "start": "train_start", "end": "fit_day",
                                                  "complete_from": "train_start"}, "historical_features")])
    train = history + Pipeline(monthly_training(), namespace="fit_month", inputs=monthly_training().inputs(),
                               outputs="monthly_fit")
    daily = Pipeline([Node(replay_issue, ["day", "params:require_complete"], "issue"), day_feature_operation()],
                     namespace="build_day_features", inputs={"day", "reader"}, parameters="require_complete",
                     outputs="model_inputs")
    predict = daily + Pipeline([
        Node(open_monthly_fit, ["monthly_fit", "fit_day", "config"], ["fitted_models", "fitted_reference", "fit_id"]),
        Node(predict_day, ["model_inputs", "fitted_models", "fitted_reference", "config"], "day_forecast"),
        table_node(issued_predictions, ["model_inputs", "day_forecast", "fit_day", "config", "fit_id"], "final_forecast"),
    ], namespace="forecast_delivery_day", inputs={"monthly_fit", "fit_day", "config", "model_inputs"},
       outputs="final_forecast")
    return {"__default__": inputs + train + predict, "training": inputs + train, "inference": inputs + predict}
