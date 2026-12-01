"""Issue fixed, unscored predictions with the fits published by this backtest."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TypedDict, cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl
from pydantic import TypeAdapter

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import BacktestArtifacts, FitRecord, prediction_table
from forecasts.evaluation.contracts import Predictions
from forecasts.model.contracts import Predictor, Reference
from forecasts.model.coverage import require_static_features
from forecasts.model.operations import table_node
from forecasts.model.prediction import predict_day
from forecasts.model.tables import Features
from forecasts.model.training import load_models
from forecasts.provenance import digest


@dataclass(frozen=True)
class ScheduledFit:
    """The verified models and reference serving a recorded range of delivery dates."""

    first_delivery_day: date
    end_exclusive: date
    models: dict[str, Predictor]
    reference: Reference


class ForecastPeriod(TypedDict):
    evaluation_predictions: DataFrame[Predictions]
    raw_crossings: dict[str, int]


def select_forecast_quarters(features: DataFrame[Features], config: RunConfig) -> DataFrame[Features]:
    """Select the complete physical quarters in the evaluation period."""
    rows = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= config.evaluation_start) & (pl.col("delivery_date") < config.end_exclusive)))
    require_static_features(rows, config.evaluation_start, config.end_exclusive)
    return rows


def load_scheduled_fits(records: list[FitRecord], config: RunConfig, artifacts: BacktestArtifacts) -> list[ScheduledFit]:
    """Reload each native fit and its calibrated reference after verifying their fingerprints."""
    fits = []
    for record in records:
        fold = date.fromisoformat(record["first_delivery_day"])
        directory = artifacts.output / "models" / fold.isoformat()
        for filename, expected in record["files_sha256"].items():
            if digest(directory / filename) != expected:
                raise ValueError(f"Fit {fold} artifact checksum mismatch: {filename}")
        models = load_models(directory, config)
        reference = TypeAdapter(Reference).validate_json((directory / "reference.json").read_bytes())
        fits.append(ScheduledFit(fold, date.fromisoformat(record["end_exclusive"]), models, reference))
    return fits


def predict_delivery_days(quarters: DataFrame[Features], fits: list[ScheduledFit], config: RunConfig) -> ForecastPeriod:
    """Apply the serving fit to each complete day and retain its date on every forecast."""
    by_day = quarters.partition_by("delivery_date", as_dict=True, maintain_order=True)
    predictions: list[pl.DataFrame] = []
    crossings: Counter[str] = Counter()
    for fit in fits:
        day = max(config.evaluation_start, fit.first_delivery_day)
        while day < fit.end_exclusive:
            rows = cast(DataFrame[Features], by_day[(day,)])
            forecast = predict_day(rows, fit.models, fit.reference, config)
            predictions.append(prediction_table(rows, forecast, fit.first_delivery_day, config))
            crossings.update(forecast.crossings)
            day += timedelta(days=1)
    issued = Predictions.validate(pl.concat(predictions))
    return ForecastPeriod(evaluation_predictions=issued, raw_crossings=dict(crossings))


def forecast_pipeline() -> Pipeline:
    return Pipeline([
        table_node(select_forecast_quarters, ["day_ahead_price_features", "forecast_run_config"], "forecast_quarters"),
        Node(load_scheduled_fits, ["fit_diagnostics", "forecast_run_config", "backtest_artifacts"], "scheduled_fits"),
        Node(predict_delivery_days, ["forecast_quarters", "scheduled_fits", "forecast_run_config"],
             {"evaluation_predictions": "evaluation_predictions", "raw_crossings": "raw_crossings"}),
    ], namespace="forecast_delivery_days",
       inputs={"day_ahead_price_features", "fit_diagnostics", "forecast_run_config", "backtest_artifacts"},
       outputs={"evaluation_predictions", "raw_crossings"})
