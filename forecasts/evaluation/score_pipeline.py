"""Evaluate fixed day-ahead forecasts against observed price actuals."""
from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import FitBundle
from forecasts.evaluation.contracts import Predictions, ForecastsWithActuals
from forecasts.evaluation.scoring import evaluation_summary, match_price_actuals
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions
from forecasts.inputs.selection import realized_prices
from forecasts.model.operations import table_node


def _verify_forecast_fits(rows: pl.DataFrame, fits: FitBundle, config: RunConfig) -> None:
    fits.require_config(config)
    for day, fold, model_version_id in rows.select("delivery_date", "fold", "model_version_id").unique().iter_rows():
        fits.serving_fit(day, fold, model_version_id)


def join_price_actuals(forecasts: DataFrame[Predictions], prices: DataFrame[PriceVersions],
                         config: RunConfig, fits: FitBundle) -> DataFrame[ForecastsWithActuals]:
    """Attach the evaluation snapshot’s price actual to each forecast interval."""
    _verify_forecast_fits(forecasts, fits, config)
    return match_price_actuals(forecasts, realized_prices(prices), config)


def score_forecasts(forecasts_with_actuals: DataFrame[ForecastsWithActuals], fits: FitBundle, config: RunConfig) -> Report:
    """Report skill against the seasonal reference for the same scored quarters."""
    _verify_forecast_fits(forecasts_with_actuals, fits, config)
    folds = [fit.record.scoring_record() for fit in fits.fits.values()]
    return evaluation_summary(forecasts_with_actuals, folds, config)


def evaluate_forecasts() -> Pipeline:
    """Score only after forecasts and their fit records have been published."""
    forecasts, prices = "backtest.day_ahead_forecasts", "verified_price_snapshot"
    config, fits = "forecast_run_config", "published_model_versions"
    return Pipeline([
        table_node(join_price_actuals, [forecasts, prices, config, fits], "forecasts_with_actuals"),
        Node(score_forecasts, ["forecasts_with_actuals", fits, config], "evaluation_report"),
    ], namespace="evaluate_forecasts", inputs={forecasts, prices, config, fits}, outputs="evaluation_report")
