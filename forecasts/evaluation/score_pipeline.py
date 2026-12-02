"""Evaluate fixed day-ahead forecasts against observed price actuals."""
from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.training.fit_records import FitBundle
from forecasts.inference.contracts import VersionedPredictions
from forecasts.evaluation.contracts import ForecastsWithActuals
from forecasts.evaluation.scoring import evaluation_summary, match_price_actuals
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions
from forecasts.inputs.selection import realized_prices
from forecasts.model.operations import table_node


EVALUATE_FORECASTS_NAMESPACE = "evaluate_forecasts"


def _verify_forecast_fits(rows: pl.DataFrame, fits: FitBundle) -> None:
    for day, fold, model_version_id in rows.select("delivery_date", "fold", "model_version_id").unique().iter_rows():
        fits.serving_fit(day, fold, model_version_id)


def join_price_actuals(forecasts: DataFrame[VersionedPredictions], prices: DataFrame[PriceVersions],
                         config: RunConfig, fits: FitBundle) -> DataFrame[ForecastsWithActuals]:
    """Attach the evaluation snapshot’s price actual to each forecast interval."""
    _verify_forecast_fits(forecasts, fits)
    return match_price_actuals(forecasts, realized_prices(prices), config)


def score_forecasts(forecasts_with_actuals: DataFrame[ForecastsWithActuals], fits: FitBundle, config: RunConfig) -> Report:
    """Report skill against the seasonal reference for the same scored quarters."""
    _verify_forecast_fits(forecasts_with_actuals, fits)
    folds = []
    for version in fits.fits.values():
        record = version.record
        fold = record.scoring_record()
        if version.forecast_period.start != record.first_delivery_day:
            fold["evaluation_start"] = version.forecast_period.start.isoformat()
        fold["end_exclusive"] = version.forecast_period.end_exclusive.isoformat()
        folds.append(fold)
    return evaluation_summary(forecasts_with_actuals, folds, config)


def evaluate_forecasts() -> Pipeline:
    """Score only after forecasts and their fit records have been published."""
    forecasts, prices = "backtest.day_ahead_forecasts", "verified_price_snapshot"
    config, fits = "forecast_run_config", "scheduled_model_versions"
    return Pipeline([
        table_node(join_price_actuals, [forecasts, prices, config, fits], "forecasts_with_actuals"),
        Node(score_forecasts, ["forecasts_with_actuals", fits, config], "evaluation_report"),
    ], namespace=EVALUATE_FORECASTS_NAMESPACE, inputs={forecasts, prices, config, fits}, outputs="evaluation_report")
