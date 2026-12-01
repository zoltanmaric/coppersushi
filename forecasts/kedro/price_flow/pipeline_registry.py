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
from forecasts.model.features import FeatureIssue, build_issue_features, day_feature_operation, replay_issue, select_issue_features
from forecasts.model.prediction import predict_day
from forecasts.model.training import model_training, training_issues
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


def parse_delivery_date(value: str, config: RunConfig) -> date:
    """Read the local calendar date supplied through YAML or the CLI."""
    day = date.fromisoformat(value)
    if not config.evaluation_start <= day < config.end_exclusive:
        raise ValueError(f"{day} is outside the configured evaluation period")
    return day


def training_start(config: RunConfig) -> date:
    return config.train_start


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


def validate_fit(fit: PublishedFit, window: TrainingWindow, config: RunConfig) -> PublishedFit:
    if fit.window != window:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested training window")
    requested = replace(config, evaluation_start=fit.config.evaluation_start, end_exclusive=fit.config.end_exclusive)
    if fit.config != requested:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested configuration")
    return fit


def forecast_with_fit(rows: DataFrame[Features], fit: PublishedFit) -> ReplayForecast:
    forecast = predict_day(rows, fit.models, fit.reference, fit.config)
    return ReplayForecast(forecast, fit.fit_id, fit.window.end_exclusive, fit.config)


def issued_predictions(rows: DataFrame[Features], issued: ReplayForecast) -> DataFrame[IssuedPredictions]:
    result = prediction_table(rows, issued.forecast, issued.fit_day, issued.config)
    return IssuedPredictions.validate(result.with_columns(pl.lit(issued.fit_id).alias("fit_id")))


def include_forecast_issue(history: tuple[FeatureIssue, ...], issue: FeatureIssue) -> tuple[FeatureIssue, ...]:
    return (*history, issue)


def single_issue(issue: FeatureIssue) -> tuple[FeatureIssue, ...]:
    return (issue,)


def register_pipelines() -> dict[str, Pipeline]:
    snapshot = Pipeline([
        table_node(decode_smard_prices, "smard_archive", "decoded_prices"),
        table_node(archived_price_snapshot, ["decoded_prices", "smard_archive", "archive_inventory"], "price_snapshot"),
    ], namespace="collect_price_snapshot", inputs={"smard_archive", "archive_inventory"}, outputs="price_snapshot")
    settings = Pipeline([Node(RunConfig.from_dict, "run_settings", "forecast_run_config", name="parse_run_config")])
    dates = Pipeline([
        Node(parse_delivery_date, ["params:delivery_date", "forecast_run_config"], "delivery_day"),
        Node(training_start, "forecast_run_config", "train_start"),
        Node(required_training_window, ["delivery_day", "train_start"], "training_window"),
    ], namespace="plan_replay", inputs="forecast_run_config", parameters="delivery_date",
       outputs={"delivery_day", "training_window"})
    inputs = snapshot + settings + dates
    history = Pipeline([Node(training_issues, "training_window", "training_issues")])
    requested = Pipeline([Node(replay_issue, ["delivery_day", "params:require_complete"], "forecast_issue")])
    combine = Pipeline([Node(include_forecast_issue, ["training_issues", "forecast_issue"], "requested_issues")])
    features = Pipeline([table_node(build_issue_features, ["price_snapshot", "requested_issues"], "issue_features")])
    training = model_training()
    training_inputs = {name: name for name in training.inputs()}
    training_inputs["prices"] = "price_snapshot"
    train = Pipeline(training, namespace="train_model", inputs=training_inputs, outputs="published_fit")
    select = Pipeline([table_node(select_issue_features, ["issue_features", "forecast_issue"], "delivery_day_features")])
    predict = select + Pipeline([
        Node(validate_fit, ["published_fit", "training_window", "forecast_run_config"], "selected_fit"),
        Node(forecast_with_fit, ["delivery_day_features", "selected_fit"], "day_forecast"),
        table_node(issued_predictions, ["delivery_day_features", "day_forecast"], "final_forecast"),
    ], namespace="forecast_delivery_day", inputs={"published_fit", "training_window", "forecast_run_config", "delivery_day_features"},
       outputs="final_forecast")
    training_features = Pipeline(features, inputs={"requested_issues": "training_issues"},
                                 outputs={"issue_features": "training_issue_features"})
    one = Pipeline([Node(single_issue, "forecast_issue", "requested_issues")])
    # The detail view executes the very same per-issue operation used inside build_issue_features.
    detail = Pipeline(day_feature_operation(), namespace="build_delivery_day_features",
                      inputs={"prices": "price_snapshot", "issue": "forecast_issue"}, outputs="delivery_day_features")
    return {
        "__default__": inputs + history + requested + combine + features + train + predict,
        "training": inputs + history + training_features + Pipeline(train, inputs={"issue_features": "training_issue_features"}),
        "inference": (inputs + requested + one + Pipeline(features, outputs={"issue_features": "single_issue_features"})
                      + Pipeline(predict, inputs={"issue_features": "single_issue_features"})),
        "issue_detail": inputs + requested + detail,
    }
