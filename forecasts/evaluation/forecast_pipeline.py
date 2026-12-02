"""Issue fixed, unscored predictions with the fits published by this backtest."""
from typing import cast

from kedro.pipeline import Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.inference.prediction import predict_delivery_day_prices
from forecasts.training.fit_records import FitBundle
from forecasts.inference.contracts import VersionedPredictions
from forecasts.model.coverage import require_static_features
from forecasts.model.operations import table_node
from forecasts.model.tables import Features


FORECAST_DAY_AHEAD_PRICES_NAMESPACE = "forecast_day_ahead_prices"


def select_evaluation_features(features: DataFrame[Features], config: RunConfig) -> DataFrame[Features]:
    """Select complete feature rows for delivery intervals in the evaluation period."""
    rows = cast(DataFrame[Features], features.filter(
        (pl.col("delivery_date") >= config.evaluation_start) & (pl.col("delivery_date") < config.end_exclusive)))
    require_static_features(rows, config.evaluation_start, config.end_exclusive)
    return rows


def predict_prices_by_delivery_day(features: DataFrame[Features], fits: FitBundle, config: RunConfig) -> DataFrame[VersionedPredictions]:
    """Apply the serving fit to each complete day and retain its date on every forecast."""
    by_day = features.partition_by("delivery_date", as_dict=True, maintain_order=True)
    predictions: list[pl.DataFrame] = []
    for fit in fits.fits.values():
        for day in fit.forecast_period.days():
            rows = cast(DataFrame[Features], by_day[(day,)])
            predictions.append(predict_delivery_day_prices(rows, fit.models, fit.reference, fit.record.first_delivery_day,
                                                       fit.record.model_version_id, config))
    return VersionedPredictions.validate(pl.concat(predictions))


def forecast_day_ahead_prices() -> Pipeline:
    return Pipeline([
        table_node(select_evaluation_features, ["backtest.day_ahead_features", "forecast_run_config"], "evaluation_features"),
        table_node(predict_prices_by_delivery_day, ["evaluation_features", "scheduled_model_versions", "forecast_run_config"],
             "backtest.day_ahead_forecasts"),
    ], namespace=FORECAST_DAY_AHEAD_PRICES_NAMESPACE,
       inputs={"backtest.day_ahead_features", "scheduled_model_versions", "forecast_run_config"},
       outputs="backtest.day_ahead_forecasts")
