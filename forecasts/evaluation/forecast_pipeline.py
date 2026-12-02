"""Issue fixed, unscored predictions with the fits published by this backtest."""
from datetime import timedelta
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import forecast_day_ahead_prices
from forecasts.evaluation.fit_dataset import FitBundle, LoadedFit
from forecasts.evaluation.contracts import Predictions
from forecasts.model.coverage import require_static_features
from forecasts.model.operations import table_node
from forecasts.model.tables import Features


def select_forecast_quarters(features: DataFrame[Features], config: RunConfig) -> DataFrame[Features]:
    """Select the complete physical quarters in the evaluation period."""
    rows = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= config.evaluation_start) & (pl.col("delivery_date") < config.end_exclusive)))
    require_static_features(rows, config.evaluation_start, config.end_exclusive)
    return rows


def select_scheduled_fits(bundle: FitBundle, config: RunConfig) -> list[LoadedFit]:
    """Require the fitted configuration and all scheduled cutoffs before issuing forecasts."""
    bundle.require_config(config)
    return list(bundle.fits.values())


def predict_delivery_days(quarters: DataFrame[Features], fits: list[LoadedFit], config: RunConfig) -> DataFrame[Predictions]:
    """Apply the serving fit to each complete day and retain its date on every forecast."""
    by_day = quarters.partition_by("delivery_date", as_dict=True, maintain_order=True)
    predictions: list[pl.DataFrame] = []
    for fit in fits:
        day = max(config.evaluation_start, fit.record.first_delivery_day)
        while day < fit.record.end_exclusive:
            rows = cast(DataFrame[Features], by_day[(day,)])
            predictions.append(forecast_day_ahead_prices(rows, fit.models, fit.reference, fit.record.first_delivery_day,
                                                       fit.record.fit_id, config))
            day += timedelta(days=1)
    return Predictions.validate(pl.concat(predictions))


def forecast_delivery_days() -> Pipeline:
    return Pipeline([
        table_node(select_forecast_quarters, ["day_ahead_price_features", "forecast_run_config"], "forecast_quarters"),
        Node(select_scheduled_fits, ["published_fits", "forecast_run_config"], "scheduled_fits"),
        table_node(predict_delivery_days, ["forecast_quarters", "scheduled_fits", "forecast_run_config"],
             "day_ahead_forecasts"),
    ], namespace="forecast_delivery_days",
       inputs={"day_ahead_price_features", "published_fits", "forecast_run_config"},
       outputs="day_ahead_forecasts")
