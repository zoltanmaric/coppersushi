"""Evaluate fixed day-ahead forecasts against realised market prices."""
from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame
import polars as pl

from forecasts.config import RunConfig
from forecasts.evaluation.fit_dataset import FitBundle
from forecasts.evaluation.contracts import Predictions, ScoredPredictions
from forecasts.evaluation.scoring import evaluation_summary, match_realised_prices
from forecasts.inputs.input_types import Report
from forecasts.inputs.prices import PriceVersions
from forecasts.inputs.selection import realized_prices
from forecasts.model.operations import table_node


def _verify_forecast_fits(rows: pl.DataFrame, fits: FitBundle, config: RunConfig) -> None:
    fits.require_config(config)
    for day, fold, fit_id in rows.select("delivery_date", "fold", "fit_id").unique().iter_rows():
        fits.serving_fit(day, fold, fit_id)


def join_realised_prices(forecasts: DataFrame[Predictions], prices: DataFrame[PriceVersions],
                         config: RunConfig, fits: FitBundle) -> DataFrame[ScoredPredictions]:
    """Attach the realised price to each already-issued quarter."""
    _verify_forecast_fits(forecasts, fits, config)
    return match_realised_prices(forecasts, realized_prices(prices), config)


def compare_forecasts(scored: DataFrame[ScoredPredictions], fits: FitBundle, config: RunConfig) -> Report:
    """Report skill against the seasonal reference for the same scored quarters."""
    _verify_forecast_fits(scored, fits, config)
    folds = [fit.record.scoring_record() for fit in fits.fits.values()]
    return evaluation_summary(scored, folds, config)


def evaluate_forecasts() -> Pipeline:
    """Score only after forecasts and their fit records have been published."""
    forecasts, prices = "day_ahead_forecasts", "verified_price_snapshot"
    config, fits = "forecast_run_config", "published_fits"
    return Pipeline([
        table_node(join_realised_prices, [forecasts, prices, config, fits], "scored_predictions"),
        Node(compare_forecasts, ["scored_predictions", fits, config], "evaluation_report"),
    ], namespace="evaluate_forecasts", inputs={forecasts, prices, config, fits}, outputs="evaluation_report")
