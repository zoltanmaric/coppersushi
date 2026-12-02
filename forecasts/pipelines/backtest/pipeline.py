"""Evaluate forecast fits, predictions and scores over a configured period."""
from kedro.pipeline import Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.fit_pipeline import train_model
from forecasts.evaluation.forecast_pipeline import forecast_delivery_days
from forecasts.evaluation.score_pipeline import evaluate_forecasts
from forecasts.model.features import historical_feature_requests, period_feature_operation, requested_quarters
from forecasts.model.operations import table_node
from forecasts.model.price_features import RequestedQuarters


def schedule_delivery_quarters(config: RunConfig) -> DataFrame[RequestedQuarters]:
    """Identify every physical quarter and its forecast information cutoff."""
    requests = historical_feature_requests(config.history_start, config.end_exclusive, complete_from=config.train_start)
    return requested_quarters(requests)


def create_pipeline() -> Pipeline:
    """The executable evaluation shared by the tracked runner, local CLI and Viz."""
    prices, config = "verified_price_snapshot", "forecast_run_config"
    features = "day_ahead_price_features"
    return Pipeline([
        Pipeline([table_node(schedule_delivery_quarters, config, "delivery_quarters"), period_feature_operation()],
                 namespace="prepare_day_ahead_features", inputs={"prices": prices, config: config}, outputs=features),
        train_model(),
        forecast_delivery_days(),
        evaluate_forecasts(),
    ])
