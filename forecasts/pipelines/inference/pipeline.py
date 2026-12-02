"""Build delivery features at issue time and forecast with the selected fit."""
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import cast

from kedro.pipeline import Node, Pipeline
from pandera.typing.polars import DataFrame

from forecasts.config import RunConfig
from forecasts.evaluation.backtest import forecast_day_ahead_prices
from forecasts.evaluation.contracts import Predictions
from forecasts.inputs.selection import PriceSource
from forecasts.market import issue_deadline, require_quarters
from forecasts.model.features import (
    DeliveryDayFeatureRequest, build_delivery_intervals, build_price_features,
    historical_feature_request, live_feature_request,
)
from forecasts.model.operations import execute, table_node
from forecasts.model.tables import Features
from forecasts.model.training import PublishedFit
from forecasts.model.window import TrainingWindow, required_training_window


def inference_feature_requests(delivery_date: date, require_complete: bool,
                               issue_time: datetime | None) -> list[DeliveryDayFeatureRequest]:
    """Select the historical or live cutoff for the requested delivery day."""
    request = (historical_feature_request(delivery_date, require_complete) if issue_time is None
               else live_feature_request(delivery_date, issue_time, require_complete))
    return [request]


def _validate_fit(fit: PublishedFit, window: TrainingWindow, config: RunConfig) -> PublishedFit:
    if fit.window != window:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested training window")
    requested = replace(config, evaluation_start=fit.config.evaluation_start, end_exclusive=fit.config.end_exclusive)
    if fit.config != requested:
        raise ValueError(f"Fit {fit.fit_id} does not match the requested configuration")
    return fit


def forecast_with_fit(rows: DataFrame[Features], fit: PublishedFit, config: RunConfig,
                      delivery_date: date, issue_time: datetime | None) -> DataFrame[Predictions]:
    """Forecast the complete delivery grid using the fit valid at that cutoff."""
    require_quarters(rows["delivery_utc"], delivery_date, delivery_date + timedelta(days=1), "Requested delivery features")
    expected_cutoff = issue_deadline(delivery_date, issue_time is not None, issue_time)
    if rows["information_cutoff_utc"].unique().to_list() != [expected_cutoff]:
        raise ValueError(f"Forecast features do not match the information cutoff for {delivery_date}")
    _validate_fit(fit, required_training_window(delivery_date, config.train_start), config)
    return forecast_day_ahead_prices(rows, fit.models, fit.reference, fit.window.end_exclusive, fit.fit_id, fit.config)


def create_pipeline() -> Pipeline:
    config, date_param, issue_time = "forecast_run_config", "params:delivery_date", "params:issue_time"
    return Pipeline([
        Pipeline([
            Node(inference_feature_requests, [date_param, "params:require_complete", issue_time], "feature_requests"),
            table_node(build_delivery_intervals, "feature_requests", "delivery_intervals"),
        ], namespace="inference", parameters=[date_param, "params:require_complete", issue_time]),
        build_price_features("price_history", "inference.delivery_intervals", "requested_price_features", "issue"),
        table_node(forecast_with_fit, ["requested_price_features", "published_fit", config, date_param, issue_time],
                   "final_forecast"),
    ])


def run_inference(prices: PriceSource, fit: PublishedFit, request: DeliveryDayFeatureRequest) -> DataFrame[Predictions]:
    """Run the registered inference graph on a verified input selection and fit."""
    return cast(DataFrame[Predictions], execute(
        create_pipeline(), price_history=prices, published_fit=fit, forecast_run_config=fit.config, **{
            "params:delivery_date": request.delivery_day,
            "params:issue_time": request.information_cutoff_utc if request.live else None,
            "params:require_complete": request.require_complete,
        },
    ))
