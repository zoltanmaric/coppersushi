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
import pyarrow as arrow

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
from forecasts.model.features import build_features, delivery_quarters, lag_history
from forecasts.model.prediction import predict_day
from forecasts.model.price_features import build_price_features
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


def replay_dates(delivery_date: str, config: RunConfig) -> tuple[date, date, date]:
    day = date.fromisoformat(delivery_date)
    if not config.evaluation_start <= day < config.end_exclusive:
        raise ValueError(f"{day} is outside the configured evaluation period")
    return day, max(config.evaluation_start, day.replace(day=1)), config.train_start


def register_pipelines() -> dict[str, Pipeline]:
    inputs = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
        Node(price_reader, "price_snapshot", "reader"),
        Node(RunConfig.from_dict, "run_settings", "config", name="parse_run_config"),
        Node(replay_dates, ["params:delivery_date", "config"], ["day", "fit_day", "train_start"]),
    ])
    train = Pipeline([
        table_node(build_features, {"reader": "reader", "start": "train_start", "end": "fit_day",
                              "complete_from": "train_start"}, "historical_features"),
        table_node(select_training_data, ["reader", "historical_features", "fit_day", "train_start"],
             "training_rows"),
        Node(fit_models, ["training_rows", "config", "fit_day"], "monthly_models"),
        Node(fit_reference, ["reader", "training_rows", "fit_day", "config"],
             "seasonal_reference"),
    ])
    predict = Pipeline([
        Node(cutoff, "day", "deadline"),
        table_node(lag_history, {"reader": "reader", "day": "day", "deadline": "deadline",
                           "require_complete": "params:require_complete"}, "price_history"),
        Node(delivery_quarters, "day", "delivery_quarters"),
        table_node(build_price_features, ["price_history", "delivery_quarters"], "price_features"),
        table_node(assemble_price_calendar, "price_features", "model_inputs"),
        Node(predict_day, ["model_inputs", "monthly_models", "seasonal_reference", "config"], "day_forecast"),
        table_node(prediction_table, ["model_inputs", "day_forecast", "fit_day", "config"], "final_forecast"),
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
