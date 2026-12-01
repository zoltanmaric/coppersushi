"""Bind forecast functions to the historical replay catalog."""
from collections.abc import Callable
from datetime import date
from inspect import getsource
from pathlib import Path
from typing import get_args, get_type_hints

from kedro.pipeline import Node, Pipeline
from kedro.pipeline.preview_contract import TextPreview
import pandera.polars as pa
from pandera.typing.polars import DataFrame
from catboost import CatBoostRegressor
from pydantic import BaseModel, ConfigDict
import pyarrow as arrow
import polars as pl

from forecasts.evaluation.contracts import Predictions
from forecasts.model.contracts import DayForecast, Reference
from forecasts.model.tables import Features
from .datasets import MonthlyFit, PublishedFit

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import prediction_table
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceHistory, PriceVersions, read_prices
from forecasts.inputs.schemas import SCHEMAS, validate
from forecasts.inputs.selection import InputReader
from forecasts.inputs.snapshot import price_revision_rows
from forecasts.inputs.sources import SmardArchive, decode_smard_prices
from forecasts.market import cutoff
from forecasts.model.calendar import assemble_price_calendar
from forecasts.model.features import build_features, delivery_quarters, selected_lag_revisions
from forecasts.model.prediction import predict_day
from forecasts.model.price_features import lag_revisions, assemble_lag_features
from forecasts.model.reference import fit_reference
from forecasts.model.training import fit_models, select_training_data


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

    def as_datasets(self: "ReplayDates") -> dict[str, date]:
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
    inputs = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
        Node(price_reader, "price_snapshot", "reader"),
        Node(RunConfig.from_dict, "run_settings", "config", name="parse_run_config"),
        Node(parse_delivery_date, "params:delivery_date", "delivery_date"),
        Node(replay_dates, ["delivery_date", "config"], "replay_window"),
        Node(ReplayDates.as_datasets, "replay_window",
             {"delivery_day": "day", "fit_day": "fit_day", "train_start": "train_start"},
             name="unpack_replay_dates"),
    ])
    train = Pipeline([
        table_node(build_features, {"reader": "reader", "start": "train_start", "end": "fit_day",
                              "complete_from": "train_start"}, "historical_features"),
        table_node(select_training_data, ["reader", "historical_features", "fit_day", "train_start"],
             "training_rows"),
        Node(fit_models, ["training_rows", "config", "fit_day"], "monthly_models"),
        Node(fit_reference, ["reader", "training_rows", "fit_day", "config"],
             "seasonal_reference"),
        Node(MonthlyFit, ["monthly_models", "seasonal_reference", "fit_day", "config"], "monthly_fit", name="bundle_monthly_fit"),
    ])
    predict = Pipeline([
        Node(cutoff, "day", "deadline"),
        table_node(selected_lag_revisions, {"reader": "reader", "day": "day", "deadline": "deadline",
                           "require_complete": "params:require_complete"}, "selected_price_revisions"),
        Node(delivery_quarters, "day", "delivery_quarters"),
        table_node(lag_revisions, ["selected_price_revisions", "delivery_quarters"], "lag_revisions"),
        table_node(assemble_lag_features, ["selected_price_revisions", "delivery_quarters", "lag_revisions"], "price_features"),
        table_node(assemble_price_calendar, "price_features", "model_inputs"),
        Node(open_monthly_fit, ["monthly_fit", "fit_day", "config"], ["fitted_models", "fitted_reference", "fit_id"]),
        Node(predict_day, ["model_inputs", "fitted_models", "fitted_reference", "config"], "day_forecast"),
        table_node(issued_predictions, ["model_inputs", "day_forecast", "fit_day", "config", "fit_id"], "final_forecast"),
    ])
    return {"__default__": inputs + train + predict, "training": inputs + train, "inference": inputs + predict}


def table_node(fn: Callable[..., DataFrame], inputs: str | list[str] | dict[str, str], output: str) -> Node:
    """Bind the preview to the actual return type of the registered callable."""
    model, = get_args(get_type_hints(fn)["return"])
    return Node(fn, inputs, output, preview_fn=schema_preview(model))


def schema_preview(model: type[pa.DataFrameModel]) -> Callable[[], TextPreview]:
    """Show the declared output schema, including fields inherited from project models."""
    def preview() -> TextPreview:
        declarations = []
        for cls in model.__mro__:
            if cls is pa.DataFrameModel:
                break
            declarations.append(getsource(cls).rstrip())
        return TextPreview(content='\n\n'.join(declarations))
    return preview
