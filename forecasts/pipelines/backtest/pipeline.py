"""Evaluate forecast fits, predictions and scores over a configured period."""
from kedro.pipeline import Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.fit_pipeline import train_model
from forecasts.evaluation.forecast_pipeline import forecast_delivery_days
from forecasts.evaluation.score_pipeline import evaluate_forecasts
from forecasts.model.features import historical_feature_requests, build_price_features, requested_quarters
from forecasts.model.operations import table_node
from forecasts.model.price_features import RequestedQuarters


def build_backtest_quarter_grid(config: RunConfig) -> DataFrame[RequestedQuarters]:
    """List each delivery quarter from the start of history and the cutoff for its price features."""
    requests = historical_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
    return requested_quarters(requests)


def create_pipeline() -> Pipeline:
    """The executable evaluation shared by the tracked runner, local CLI and Viz."""
    prices, config = "verified_price_snapshot", "forecast_run_config"
    features = "day_ahead_price_features"
    return Pipeline([
        table_node(build_backtest_quarter_grid, config, "backtest_delivery_quarters"),
        build_price_features(prices, "backtest_delivery_quarters", features, "backtest"),
        train_model(),
        forecast_delivery_days(),
        evaluate_forecasts(),
    ])
